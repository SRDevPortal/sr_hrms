from __future__ import annotations

from datetime import datetime, timedelta

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import add_days, flt, get_datetime, get_time, getdate, now_datetime, today

from sr_hrms.services.attendance.rules import (
    ensure_period_is_open,
    get_employee_company_on_date,
    require_company_hr_manager,
    validate_date_range,
)

PAYABLE_REQUEST_TYPES = {"Work From Home", "On Duty", "Field Work", "Training", "Party", "DH", "NH"}
PROTECTED_PROCESSING_STATUSES = {"Manual Override", "Locked"}


@frappe.whitelist(methods=["POST"])
def process_attendance(
    company,
    from_date,
    to_date=None,
    employee=None,
    trigger_type="Manual",
):
    require_company_hr_manager(company)
    return run_attendance_processing(
        company,
        from_date,
        to_date=to_date,
        employee=employee,
        trigger_type=trigger_type,
    )


def run_attendance_processing(
    company,
    from_date,
    to_date=None,
    employee=None,
    trigger_type="Manual",
    employees=None,
):
    """Create or recalculate one auditable Attendance record per employee and date."""
    to_date = to_date or from_date
    validate_date_range(from_date, to_date)
    start = getdate(from_date)
    end = getdate(to_date)
    if end > getdate(today()):
        frappe.throw(_("Attendance cannot be processed for a future date."))

    if employees is not None:
        if not employees or employee:
            frappe.throw('Select a nonempty employee scope or a single employee, not both.')
        attempts = []
        for name in sorted(set(employees)):
            if frappe.db.get_value('Employee', name, 'company') != company:
                frappe.throw('Selected employee is outside the company.', frappe.PermissionError)
            attempts.extend(_attendance_attempts(company, start, end, name))
    else:
        attempts = _attendance_attempts(company, start, end, employee)
    processing_log = employee_gateway.get_doc(
        {
            "doctype": "Attendance Processing Log",
            "company": company,
            "from_date": start,
            "to_date": end,
            "trigger_type": trigger_type,
            "status": "Running",
            "started_on": now_datetime(),
            "total_employees": len(attempts),
        }
    ).insert(ignore_permissions=True)

    for attempt_number, (employee_name, attendance_date) in enumerate(attempts, start=1):
        savepoint = f"attendance_attempt_{attempt_number}"
        frappe.db.savepoint(savepoint)
        try:
            outcome = process_employee_attendance(
                employee_name,
                attendance_date,
                processing_log=processing_log.name,
            )
            if outcome == "skipped":
                processing_log.skipped_count = (processing_log.skipped_count or 0) + 1
            elif outcome == "exception":
                processing_log.failed_count = (processing_log.failed_count or 0) + 1
                _append_processing_error(
                    processing_log,
                    employee_name,
                    attendance_date,
                    "Missing Punch",
                    "Attendance was created as an exception and requires review.",
                )
            else:
                processing_log.successful_count = (processing_log.successful_count or 0) + 1
        except Exception as exc:
            from rq.timeouts import JobTimeoutException
            if isinstance(exc, JobTimeoutException):
                raise
            frappe.db.rollback(save_point=savepoint)
            processing_log.failed_count = (processing_log.failed_count or 0) + 1
            _append_processing_error(
                processing_log,
                employee_name,
                attendance_date,
                _error_type(exc),
                str(exc),
            )

    processing_log.status = "Completed with Errors" if processing_log.failed_count else "Completed"
    processing_log.completed_on = now_datetime()
    processing_log.save(ignore_permissions=True)
    _mark_completed_requests(company, start, end, employees or ([employee] if employee else None))
    return processing_log.name


def process_employee_attendance(employee, attendance_date, processing_log=None):
    attendance_date = getdate(attendance_date)
    company = get_employee_company_on_date(employee, attendance_date)
    if not company:
        return "skipped"
    ensure_period_is_open(company, attendance_date, employee=employee)

    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.attendance.automation_policy import enabled
    decision_policy = policy_for(company, attendance_date, employee)
    if enabled(decision_policy) or (decision_policy and decision_policy.get('ap_enabled')):
        from sr_hrms.services.attendance.automation import financial_lock
        financial_lock(employee, attendance_date)

    existing_name = employee_gateway.get_value(
        "Attendance",
        {"employee": employee, "attendance_date": attendance_date},
        "name",
    )
    if existing_name:
        existing = employee_gateway.get_doc("Attendance", existing_name)
        if existing.processing_status in PROTECTED_PROCESSING_STATUSES or existing.source == "Manual":
            return "skipped"
    else:
        existing = frappe.new_doc("Attendance")

    schedule_assignment = _effective_assignment(
        "Work Schedule Assignment", employee, company, attendance_date
    )
    if not schedule_assignment:
        frappe.throw(_("No active Work Schedule Assignment exists."))
    schedule = employee_gateway.get_doc("Work Schedule", schedule_assignment.work_schedule)
    schedule_day = _schedule_day(schedule, schedule_assignment.from_date, attendance_date)
    from sr_hrms.services.schedule_exceptions import effective_day
    schedule_day = effective_day(employee, attendance_date, schedule_day)
    if not schedule_day:
        frappe.throw(_("Work Schedule has no row for this cycle week and day."))

    values = frappe._dict(
        employee=employee,
        attendance_date=attendance_date,
        company=company,
        work_schedule=schedule.name,
        shift_type=None,
        first_checkin=None,
        last_checkout=None,
        working_hours=0,
        late_entry=0,
        early_exit=0,
        overtime_minutes=0,
        source="Automatic",
        processing_status="Processed",
        attendance_request=None,
        regularization_request=None,
        processing_log=processing_log,
        remarks=None,
    )

    request = _approved_attendance_request(employee, attendance_date)
    leave = _approved_leave(employee, attendance_date)
    regularization = _approved_regularization(employee, attendance_date)

    if enabled(decision_policy) and (request or leave or regularization):
        # An approved correction/leave replaces the pending punch suggestion.
        # Its stale review marker must not continue blocking payroll or the UI.
        values.update(custom_sr_pending_status='', custom_sr_auto_fingerprint='',
                      custom_sr_short_leave_request=None)

    if request:
        values.attendance_status = "Half Day" if request.half_day else ("Holiday HRO" if request.request_type == "NH" else "Present" if request.request_type in {"Party", "DH"} else request.request_type)
        values.source = "Attendance Request"
        values.attendance_request = request.name
        values.remarks = f"Applied approved {request.request_type} request."
    elif leave:
        values.attendance_status = "Weekly Off" if leave.get('weekly_off') == 1 else "Half Day" if leave.half_day else "On Leave"
        values.source = "Leave"
        values.remarks = f"Applied approved leave application {leave.name}."
    else:
        off_day = ("Holiday HRO" if _is_holiday(schedule.holiday_list, attendance_date)
                   else "Weekly Off" if not schedule_day.is_working_day else None)
        shift_assignment = _effective_assignment("Shift Assignment", employee, company, attendance_date)
        values.shift_type = (
            shift_assignment.shift_type
            if shift_assignment
            else schedule_day.shift_type or schedule.default_shift_type
        )
        if schedule_day.get('policy_exception'):
            values.shift_type = schedule_day.shift_type or schedule.default_shift_type
        from sr_hrms.services.hr_policy import policy_for
        optional = policy_for(company, attendance_date, employee)
        from sr_hrms.services.holiday_benefits import work_event
        holiday_override = bool(off_day and optional and optional.get('holiday_shift_type')
                                and work_event(employee, company, attendance_date) == 'Holiday')
        if holiday_override:
            values.shift_type = optional.holiday_shift_type
        elif off_day and optional and optional.get('weekly_off_shift_type') and work_event(employee, company, attendance_date) == 'Weekly Off':
            values.shift_type = optional.weekly_off_shift_type
        if not values.shift_type and (not off_day or regularization):
            frappe.throw(_("No Shift Type is assigned for this working day."))
        if values.shift_type:
            shift = employee_gateway.get_doc("Shift Type", values.shift_type)
            if not shift.attendance_policy:
                frappe.throw(_("Assign an Attendance Policy to this employee's Shift Type before calculating attendance."))
            policy = employee_gateway.get_doc("Attendance Policy", shift.attendance_policy)
            calculation = _calculate_from_punches(
                employee, company, attendance_date, shift, policy, regularization,
                expected_working_hours=(optional.holiday_expected_hours if holiday_override else schedule_day.expected_working_hours),
                off_day=bool(off_day),
                manual_times=(dict(first=existing.manual_in_time,last=existing.manual_out_time,
                    breaks=existing.manual_break_minutes,reason=existing.remarks)
                    if existing.get('custom_sr_time_based') and existing.manual_in_time else None),
            )
            # A day off with no punches is normal, not a missing-punch exception.
            if not off_day or regularization or calculation.get("first_checkin") or calculation.get("last_checkout"):
                values.update(calculation)
        if off_day:
            values.attendance_status = off_day
            values.late_entry = values.early_exit = 0

    existing.update(values)
    if existing.get('custom_sr_time_based') and existing.get('custom_sr_presence_choice') == 'Present' and not request and not leave and not regularization:
        from sr_hrms.services.attendance.time_marking import require_complete_evidence
        require_complete_evidence(existing)
    if not enabled(decision_policy) and existing.source == 'Automatic' and existing.get('custom_sr_pending_status'):
        existing.processing_status = 'Exception'
        existing.remarks = 'A previous attendance decision still needs HR review before returning to the existing workflow.'
    if existing.is_new() and existing.processing_status == "Draft":
        # Do not create an Absent-looking row while the working day is ongoing.
        return "skipped"
    from sr_hrms.services.attendance.automation import writing
    with writing():
        if existing.is_new():
            existing.insert(ignore_permissions=True)
        else:
            existing.save(ignore_permissions=True)

    if (regularization and existing.source == "Regularization"
            and existing.processing_status == "Processed" and existing.working_hours > 0):
        if regularization.status == "Approved":
            regularization.mark_applied(existing.name)
        existing.db_set("regularization_request", regularization.name, update_modified=False)
    if existing.processing_status == "Draft":
        return "skipped"
    return "exception" if existing.processing_status == "Exception" else "processed"


def process_recent_attendance():
    """Hourly scheduler entry point; devices can also enqueue targeted ranges."""
    for company in employee_gateway.get_all("Company", filters={"disabled": 0}, pluck="name"):
        for attendance_date in (add_days(today(), -1), today()):
            frappe.enqueue(
                "sr_hrms.services.attendance.processor.run_attendance_processing",
                company=company,
                from_date=attendance_date,
                to_date=attendance_date,
                trigger_type="Scheduled",
                queue="short",
                job_id=f"scheduled-attendance::{company}::{attendance_date}",
                deduplicate=True,
            )
        # Longer opt-in sync waits can finish more than one calendar day after
        # an overnight shift. Extend only opted-in employees, never legacy flow.
        from sr_hrms.services.attendance.automation import extra_processing_dates
        from sr_hrms.services.attendance.automation_policy import enabled
        from sr_hrms.services.hr_policy import policy_for
        for day in extra_processing_dates(company):
            for person in _employees_for_company_dates(company, day, day):
                if enabled(policy_for(company, day, person)):
                    frappe.enqueue('sr_hrms.services.attendance.processor.run_attendance_processing',
                        company=company, from_date=day, to_date=day, employee=person,
                        trigger_type='Scheduled', queue='short',
                        job_id=f'scheduled-attendance::{company}::{person}::{day}', deduplicate=True)


def _attendance_attempts(company, start, end, employee=None):
    """Read employment windows in bulk, rather than twice per employee/day.

    Pending onboarding without a joining date is not employed attendance coverage.
    Historical company windows still apply to transferred/exited employees.
    """
    history = employee_gateway.get_all('Employee Company History HRO',
        filters={'from_date': ['<=', end], 'to_date': ['>=', start],
                 **({'parent': employee} if employee else {})},
        fields=['parent', 'company', 'from_date', 'to_date'], order_by='from_date desc',
        limit_page_length=0)
    names = {h.parent for h in history if h.company == company}
    if employee:
        employees = employee_gateway.get_all('Employee HRO', filters={'name': employee},
            fields=['name', 'company', 'current_company_joining_date', 'original_joining_date',
                    'last_working_date', 'status'], limit_page_length=0)
    else:
        employees = employee_gateway.get_all('Employee HRO',
            or_filters={'company': company, 'name': ['in', list(names) or ['']]},
            fields=['name', 'company', 'current_company_joining_date', 'original_joining_date',
                    'last_working_date', 'status'], limit_page_length=0)
    histories = {}
    for row in history:
        histories.setdefault(row.parent, []).append(row)
    attempts = []
    for person in employees:
        joined = person.current_company_joining_date or person.original_joining_date
        if not joined and person.status == 'Pending Onboarding':
            continue
        for day in _date_range(start, end):
            if person.last_working_date and day > getdate(person.last_working_date):
                continue
            if not joined or day >= getdate(joined):
                assigned = person.company
            else:
                assigned = next((h.company for h in histories.get(person.name, [])
                                 if getdate(h.from_date) <= day <= getdate(h.to_date)), None)
            if assigned == company:
                attempts.append((person.name, day))
    return sorted(attempts)


def _employees_for_company_dates(company, start, end, employee=None):
    if employee:
        return [employee]
    names = set(
        employee_gateway.get_all(
            "Employee HRO",
            filters={"company": company},
            pluck="name",
            limit_page_length=0,
        )
    )
    names.update(
        employee_gateway.get_all(
            "Employee Company History HRO",
            filters={
                "company": company,
                "from_date": ["<=", end],
                "to_date": [">=", start],
            },
            pluck="parent",
            limit_page_length=0,
        )
    )
    return sorted(names)


def _effective_assignment(doctype, employee, company, attendance_date):
    attendance_date = getdate(attendance_date)
    assignment_field = "work_schedule" if doctype == "Work Schedule Assignment" else "shift_type"
    rows = employee_gateway.get_all(
        doctype,
        filters={
            "employee": employee,
            "company": company,
            "status": "Active",
            "from_date": ["<=", attendance_date],
            **({"docstatus": 1} if doctype == "Shift Assignment" else {}),
        },
        fields=["name", "from_date", "to_date", assignment_field],
        order_by="from_date desc",
        limit_page_length=0,
    )
    for row in rows:
        if not row.to_date or getdate(row.to_date) >= attendance_date:
            return row
    return None


def _schedule_day(schedule, assignment_start, attendance_date):
    cycle_length = max(schedule.cycle_length_weeks or 1, 1)
    elapsed_weeks = max((attendance_date - getdate(assignment_start)).days, 0) // 7
    cycle_week = elapsed_weeks % cycle_length + 1
    day_name = attendance_date.strftime("%A")
    return next(
        (
            row
            for row in schedule.schedule_days
            if row.cycle_week_number == cycle_week and row.day_of_week == day_name
        ),
        None,
    )


def _is_holiday(holiday_list, attendance_date):
    if not holiday_list:
        return False
    return bool(
        employee_gateway.exists(
            "Holiday",
            {"parent": holiday_list, "holiday_date": attendance_date, "holiday_type": ["!=", "Optional"]},
        )
    )


def _approved_attendance_request(employee, attendance_date):
    rows = employee_gateway.get_all(
        "Attendance Request",
        filters={
            "employee": employee,
            "status": ["in", ["Approved", "Applied"]],
            "from_date": ["<=", attendance_date],
            "to_date": [">=", attendance_date],
        },
        fields=["name", "request_type", "half_day", "half_day_date"],
        limit_page_length=2,
    )
    if len(rows) > 1:
        frappe.throw(_("Multiple approved Attendance Requests overlap this date."))
    if not rows:
        return None
    row = rows[0]
    row.half_day = bool(row.half_day and getdate(row.half_day_date) == attendance_date)
    if row.request_type not in PAYABLE_REQUEST_TYPES:
        frappe.throw(_("Attendance Request type is not supported by the processor."))
    return row


def _approved_leave(employee, attendance_date):
    rows = employee_gateway.get_all(
        "Leave Application",
        filters={
            "employee": employee,
            "status": "Approved",
            "from_date": ["<=", attendance_date],
            "to_date": [">=", attendance_date],
        },
        fields=["name", "half_day", "half_day_date", "chargeable_dates", "paid_unpaid_split"],
        limit_page_length=2,
    )
    from sr_hrms.services.leave import leave_applies_on
    rows = [row for row in rows if leave_applies_on(row, attendance_date)]
    if len(rows) > 1:
        frappe.throw(_("Multiple approved Leave Applications overlap this date."))
    if not rows:
        return None
    row = rows[0]
    import json
    row.weekly_off = json.loads(row.paid_unpaid_split or '{}').get(str(getdate(attendance_date)), {}).get('weekly_off', 0)
    row.half_day = bool(row.half_day and getdate(row.half_day_date) == attendance_date)
    return row


def _approved_regularization(employee, attendance_date):
    names = employee_gateway.get_all(
        "Attendance Regularization",
        filters={
            "employee": employee,
            "attendance_date": attendance_date,
            "status": ["in", ["Approved", "Applied"]],
        },
        pluck="name", order_by="modified desc, creation desc, name desc", limit_page_length=1,
    )
    return employee_gateway.get_doc("Attendance Regularization", names[0]) if names else None


def _calculate_from_punches(employee, company, attendance_date, shift, policy, regularization, expected_working_hours=None, off_day=False, manual_times=None):
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.attendance.automation_policy import enabled
    from sr_hrms.services.attendance.automation import classify
    from sr_hrms.services.overtime_calculation import worked_intervals
    version = policy_for(company, attendance_date, employee)
    def finish(result):
        if result.pop('_permission_handled', False):
            return result
        classification_version = version
        if version and version.get('ap_enabled') and version.ap_overflow != 'Short Leave':
            classification_version = frappe._dict(version.as_dict())
            classification_version.auto_short_leave = 0
        return classify(result, employee, company, attendance_date, shift, policy, classification_version,
            first_time, last_time, working_seconds, expected_working_hours,
            worked_intervals(checkins, policy.checkin_pairing_method), off_day, regularization, checkins, manual_evidence=manual_times)
    shift_start, shift_end, window_start, window_end = _shift_window(attendance_date, shift)
    checkins = employee_gateway.get_all(
        "Employee Checkin",
        filters={
            "employee": employee,
            "company": company,
            "time": ["between", [window_start, window_end]],
        },
        fields=["name", "time", "log_type"],
        order_by="time asc",
        limit_page_length=0,
    )

    first_time, last_time, working_seconds, first_checkin, last_checkout = _pair_checkins(
        checkins, policy.checkin_pairing_method
    )
    if manual_times:
        first_time,last_time=get_datetime(manual_times['first']),get_datetime(manual_times['last'])
        working_seconds=(last_time-first_time).total_seconds()-flt(manual_times.get('breaks'))*60
        if (first_time.date()!=getdate(attendance_date) or not 0<working_seconds<=86400
                or last_time<=first_time or (last_time-first_time).total_seconds()>86400 or last_time>now_datetime()):
            frappe.throw('Enter valid completed manual work times and breaks.')
        first_checkin=last_checkout=None
        checkins=[frappe._dict(name=None,time=first_time,log_type='IN'),frappe._dict(name=None,time=last_time,log_type='OUT')]
    if any(get_datetime(row.time) > now_datetime() for row in checkins):
        return dict(attendance_status='Absent', working_hours=0, overtime_minutes=0,
            first_checkin=None, last_checkout=None, late_entry=0, early_exit=0,
            source='Automatic', processing_status='Exception',
            remarks='Future punch detected. Correct the device clock or wait until work is completed, then reprocess.')
    source = "Automatic"
    if regularization:
        if regularization.requested_in_time:
            first_time = get_datetime(regularization.requested_in_time)
            first_checkin = None
        if regularization.requested_out_time:
            last_time = get_datetime(regularization.requested_out_time)
            last_checkout = None
        if first_time and last_time:
            if (first_time.date() != getdate(attendance_date) or last_time <= first_time
                    or (last_time - first_time).total_seconds() > 86400
                    or last_time > now_datetime()):
                frappe.throw(_("Corrected and recorded punches must form a valid interval of at most 24 hours, starting on the attendance date and ending in the past."))
        if first_time and last_time and last_time > first_time:
            working_seconds = (last_time - first_time).total_seconds()
        source = "Regularization"

    missing_punch = not first_time or not last_time
    if missing_punch:
        # Wait through overnight shifts and the configured late-punch window.
        # A missing pair is different from a day with no punches at all.
        pending = now_datetime() <= window_end
        no_punches = not checkins and not regularization
        processing_status = "Draft" if pending else ("Processed" if no_punches else "Exception")
        return finish({
            "attendance_status": "Absent",
            "first_checkin": first_checkin,
            "last_checkout": last_checkout,
            "working_hours": 0,
            "late_entry": 0,
            "early_exit": 0,
            "overtime_minutes": 0,
            "source": source,
            "processing_status": processing_status,
            "remarks": ("Attendance pending: shift or late-punch window is still open." if pending else
                        "No IN or OUT punches recorded after the shift's punch window closed." if no_punches else
                        "Incomplete or invalid IN/OUT punches. HR HRO review is required."),
        })

    working_hours = flt(working_seconds / 3600, 2)
    from sr_hrms.services.policy_requests import apply_ed
    credited_seconds = apply_ed(employee, company, attendance_date, shift_end, last_time, working_seconds)
    from sr_hrms.services.short_leave import credit_seconds
    from sr_hrms.services.overtime_calculation import worked_intervals
    short_credit = credit_seconds(employee, attendance_date, first_time, last_time,
                                 worked_intervals(checkins, policy.checkin_pairing_method), by_endpoint=True,
                                 exclude_automatic=enabled(version))
    from sr_hrms.services.attendance.grace import endpoint_credits
    grace_late, grace_early = endpoint_credits(policy, shift_start, shift_end, first_time, last_time)
    from sr_hrms.services.attendance_permission import credits as permission_credits
    incomplete_pair = policy.checkin_pairing_method == 'Every Valid IN / OUT Pair' and (
        len(checkins) % 2 or (checkins and (checkins[0].log_type != 'IN' or checkins[-1].log_type != 'OUT')))
    permission = permission_credits(employee, company, attendance_date, version, policy,
        shift_start, shift_end, first_time, last_time, working_seconds, off_day or incomplete_pair,
        ready_at=((window_end if version.get('auto_finalize_at') == 'Punch window end' else shift_end)
                  + timedelta(minutes=flt(version.auto_wait_minutes))) if enabled(version) else shift_end)
    early_credit = max(credited_seconds + short_credit['early'], grace_early, permission['early'])
    late_credit = max(short_credit['late'], grace_late, permission['late'])
    credited_seconds = early_credit + late_credit + short_credit['midday']
    attendance_seconds = working_seconds + credited_seconds
    attendance_hours = attendance_seconds / 3600
    from sr_hrms.services.attendance.thresholds import classify_hours, REVIEW_REASON
    status, review = classify_hours(policy, attendance_seconds, expected_working_hours,
        legacy_hours=attendance_hours if credited_seconds else working_hours, off_day=off_day)
    if permission['handled'] and status != 'Present' and version.ap_overflow == 'Short Leave':
        permission['review'] = 'Permission only covers part of this shortage. HR must review the remaining absence.'
    if permission['review']: review = True

    late_cutoff = shift_start + timedelta(minutes=policy.late_entry_grace_minutes or 0)
    early_cutoff = shift_end - timedelta(minutes=policy.early_exit_grace_minutes or 0)
    from sr_hrms.services.overtime_calculation import overtime_minutes, worked_intervals
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.holiday_benefits import work_event
    overtime = overtime_minutes(first_time, last_time, shift_start, shift_end, working_seconds, policy,
        policy_for(company, attendance_date, employee), work_event(employee, company, attendance_date),
        intervals=None if regularization else worked_intervals(checkins, policy.checkin_pairing_method),
        break_seconds=max(0,(last_time-first_time).total_seconds()-working_seconds))
    return finish({
        "attendance_status": status,
        "_permission_handled": bool(permission['handled'] or permission['review']),
        "first_checkin": first_checkin,
        "last_checkout": last_checkout,
        "working_hours": flt(working_seconds / 3600, 6),
        "late_entry": int(first_time - timedelta(seconds=late_credit) > late_cutoff),
        "early_exit": int(last_time + timedelta(seconds=early_credit) < early_cutoff),
        "overtime_minutes": overtime,
        "source": source,
        "processing_status": "Exception" if review else "Processed",
        "remarks": (permission['review'] or (REVIEW_REASON if review else "Calculated from valid check-in pairs.")) + (f" Approved absence/grace credited {credited_seconds / 60:g} minutes for attendance only." if credited_seconds else ''),
    })


def _shift_window(attendance_date, shift):
    start_time = get_time(shift.start_time)
    end_time = get_time(shift.end_time)
    shift_start = datetime.combine(attendance_date, start_time)
    shift_end = datetime.combine(attendance_date, end_time)
    if shift.is_overnight_shift or shift_end <= shift_start:
        shift_end += timedelta(days=1)
    window_start = shift_start - timedelta(minutes=shift.begin_check_in_before_shift_start_time or 0)
    window_end = shift_end + timedelta(minutes=shift.allow_check_out_after_shift_end_time or 0)
    return shift_start, shift_end, window_start, window_end


def _pair_checkins(checkins, pairing_method):
    if pairing_method == "Every Valid IN / OUT Pair":
        first_time = last_time = first_checkin = last_checkout = None
        pending_in = None
        total_seconds = 0
        for row in checkins:
            if row.log_type == "IN":
                pending_in = row
            elif (
                row.log_type == "OUT"
                and pending_in
                and get_datetime(row.time) > get_datetime(pending_in.time)
            ):
                in_time = get_datetime(pending_in.time)
                out_time = get_datetime(row.time)
                total_seconds += (out_time - in_time).total_seconds()
                first_time = first_time or in_time
                first_checkin = first_checkin or pending_in.name
                last_time = out_time
                last_checkout = row.name
                pending_in = None
        return first_time, last_time, total_seconds, first_checkin, last_checkout

    first_in = next((row for row in checkins if row.log_type == "IN"), None)
    last_out = next((row for row in reversed(checkins) if row.log_type == "OUT"), None)
    if not first_in or not last_out:
        return None, None, 0, first_in.name if first_in else None, last_out.name if last_out else None
    first_time = get_datetime(first_in.time)
    last_time = get_datetime(last_out.time)
    if last_time <= first_time:
        return first_time, None, 0, first_in.name, last_out.name
    return (
        first_time,
        last_time,
        (last_time - first_time).total_seconds(),
        first_in.name,
        last_out.name,
    )


def _append_processing_error(log, employee, attendance_date, error_type, message):
    log.append(
        "processing_errors",
        {
            "employee": employee,
            "attendance_date": attendance_date,
            "error_type": error_type,
            "error_message": str(message)[:500],
            "resolution_status": "Open",
        },
    )


def _error_type(exc):
    message = str(exc).lower()
    if "schedule" in message:
        return "No Schedule"
    if "shift" in message:
        return "No Shift"
    if "multiple approved" in message:
        return "Conflicting Request"
    return "Validation Error" if isinstance(exc, frappe.ValidationError) else "Other"


def _mark_completed_requests(company, start, end, employees=None):
    names = employee_gateway.get_all(
        "Attendance Request",
        filters={
            "company": company,
            "status": "Approved",
            "from_date": [">=", start],
            "to_date": ["<=", end],
            **({'employee': ['in', list(employees)]} if employees is not None else {}),
        },
        pluck="name",
        limit_page_length=0,
    )
    for name in names:
        request = employee_gateway.get_doc("Attendance Request", name)
        expected = (getdate(request.to_date) - getdate(request.from_date)).days + 1
        applied = employee_gateway.count(
            "Attendance",
            {
                "employee": request.employee,
                "attendance_request": request.name,
                "attendance_date": ["between", [request.from_date, request.to_date]],
            },
        )
        if applied == expected:
            request.mark_applied()


def _date_range(start, end):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)

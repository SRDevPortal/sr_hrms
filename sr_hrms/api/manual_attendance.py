"""Company-scoped, reviewed batch attendance marking. Device punches are never edited."""
import json
import math
from datetime import datetime
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import getdate, get_datetime, today, flt, escape_html
from sr_hrms.api.daily_overview import allowed_company, display_status, effective_times, historical_day_complete
from sr_hrms.services.attendance.rules import require_company_hr_manager, ensure_period_is_open, validate_attendance_date
from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _is_holiday, _approved_leave, _approved_attendance_request, _approved_regularization


def scope(date):
    if not date:
        frappe.throw(_("Attendance date is required."))
    company = allowed_company()
    require_company_hr_manager(company)
    day = getdate(date)
    if day > getdate(today()):
        frappe.throw(_("Future attendance cannot be marked."))
    return company, day


def attendance_employment(values):
    """Respect an exit date even before a native employee enters managed lifecycle."""
    last_day = values.get('custom_sr_last_working_date') or values.get('relieving_date')
    if values.get('custom_sr_status'):
        return values.get('custom_sr_status'), last_day
    status = values.get('status')
    return ('Exited' if status == 'Left' else status), last_day


def context(employee, company, day):
    person = employee_gateway.get_doc("Employee HRO", employee)
    if person.company != company:
        frappe.throw(_("Employee HRO does not belong to your company."), frappe.PermissionError)
    employment = frappe.db.get_value('Employee', employee,
        ['status', 'custom_sr_status', 'relieving_date', 'custom_sr_last_working_date'], as_dict=True)
    status, last_day = attendance_employment(employment)
    if status not in ('Active', 'On Leave', 'Exited'):
        frappe.throw(_('Attendance cannot be marked for an inactive or suspended employee.'))
    if last_day and getdate(day) > getdate(last_day):
        frappe.throw(_("Attendance date cannot be after the employee's last working date."))
    validate_attendance_date(employee, day)
    assignment = _effective_assignment("Work Schedule Assignment", employee, company, day)
    schedule = employee_gateway.get_doc("Work Schedule", assignment.work_schedule) if assignment else None
    row = _schedule_day(schedule, assignment.from_date, day) if schedule else None
    from sr_hrms.services.schedule_exceptions import effective_day
    row = effective_day(employee, day, row)
    shift_assignment = _effective_assignment("Shift Assignment", employee, company, day)
    shift_name = (shift_assignment.shift_type if shift_assignment else None) or (row.shift_type if row else None) or (schedule.default_shift_type if schedule else None)
    if row and row.get('policy_exception'):
        shift_name = row.shift_type or (schedule.default_shift_type if schedule else None)
    from sr_hrms.services.hr_policy import policy_for
    version = policy_for(company, day, employee)
    from sr_hrms.services.holiday_benefits import work_event
    if version and version.get('holiday_shift_type') and work_event(employee, company, day) == 'Holiday':
        shift_name = version.holiday_shift_type
        if row:
            row = frappe._dict(row.as_dict() if hasattr(row, 'as_dict') else row)
            row.expected_working_hours = version.holiday_expected_hours
    elif version and version.get('weekly_off_shift_type') and work_event(employee, company, day) == 'Weekly Off':
        shift_name = version.weekly_off_shift_type
    shift = employee_gateway.get_doc("Shift Type", shift_name) if shift_name else None
    reason = None
    if _approved_leave(employee, day): reason = "Approved leave: use the leave workflow to change this day."
    elif _approved_attendance_request(employee, day): reason = "Approved work arrangement: use its request workflow."
    elif _approved_regularization(employee, day): reason = "Approved attendance correction: use its request workflow."
    elif not row: reason = "Assign a work schedule for this date first."
    return person, schedule, row, shift, reason


@frappe.whitelist()
def get_rows(date):
    company, day = scope(date)
    from sr_hrms.services.attendance.period_scope import employees as period_employees
    closed_periods = frappe.get_all('Attendance Period', filters={'company':company,
        'from_date':['<=',day], 'to_date':['>=',day], 'status':'Closed'}, pluck='name')
    closed_scopes = [period_employees(name) for name in closed_periods]
    closed = any(names is None for names in closed_scopes)
    closed_employees = set().union(*(names for names in closed_scopes if names is not None))
    # Do not require an employee login or convert native records to the managed
    # onboarding lifecycle merely to make them available to HR attendance.
    employees = frappe.get_all('Employee', filters={'company': company, 'date_of_joining': ['<=', day]},
        fields=['name', 'status', 'custom_sr_status', 'relieving_date', 'custom_sr_last_working_date'],
        order_by='employee_name asc')
    rows = []
    short_map = {r.employee:r for r in frappe.get_all('Short Leave Request', filters={
        'company':company, 'attendance_date':day, 'status':['in',['Pending Approval','Approved']]},
        fields=['name','employee','status'])}
    for employee in employees:
        status, last_day = attendance_employment(employee)
        if last_day and getdate(last_day) < day: continue
        if status not in ("Active", "On Leave", "Exited"): continue
        person, schedule, pattern, shift, blocked = context(employee.name, company, day)
        record = employee_gateway.get_value("Attendance", {"employee": employee.name, "attendance_date": day},
            ["name", "employee", "source", "regularization_request", "modified", "attendance_status", "working_hours", "processing_status", "manual_in_time", "manual_out_time", "manual_break_minutes", "custom_sr_presence_choice"], as_dict=True)
        if closed or employee.name in closed_employees: blocked = "Attendance period is closed."
        if record and record.processing_status == "Locked": blocked = "Attendance record is locked."
        punches = employee_gateway.get_all("Employee Checkin", filters={"employee": employee.name,
            "time": ["between", [str(day)+' 00:00:00', str(day)+' 23:59:59']]}, fields=["time", "log_type"], order_by="time asc")
        ins=[str(p.time) for p in punches if p.log_type=='IN']; outs=[str(p.time) for p in punches if p.log_type=='OUT']
        correction = employee_gateway.get_doc("Attendance Regularization", record.regularization_request) if record and record.regularization_request else None
        effective_in, effective_out, time_source = effective_times(record, ins[0] if ins else None, outs[-1] if outs else None, correction)
        off_day = "Holiday HRO" if schedule and _is_holiday(schedule.holiday_list, day) else "Weekly Off" if pattern and not pattern.is_working_day else None
        presence = display_status(record, ins[0] if ins else outs[-1] if outs else None, _approved_attendance_request(employee.name, day), _approved_leave(employee.name, day), off_day, bool(pattern), historical_day_complete(day, shift))
        from sr_hrms.api.attendance_decisions import controls
        decision_policy, actions = controls(company, day, employee.name)
        decision = employee_gateway.get_value('Attendance', record.name,
            ['custom_sr_pending_status', 'custom_sr_short_leave_request'], as_dict=True) if record else None
        short_name = decision.custom_sr_short_leave_request if decision else None
        short_status = frappe.db.get_value('Short Leave Request', short_name, 'status') if short_name else None
        if not short_name and employee.name in short_map:
            short_name, short_status = short_map[employee.name].name, short_map[employee.name].status
        if decision and decision.custom_sr_pending_status:
            presence = 'Needs Review'
        rows.append(dict(employee=employee.name, employee_name=person.full_name, employee_code=person.employee_code,
            time_based_marking=bool(decision_policy and decision_policy.get('attendance_time_based_marking')),
            allow_result_override=bool(decision_policy and decision_policy.get('attendance_allow_status_override')),
            hr_presence=record.get('custom_sr_presence_choice') if record else None,
            calculated_result='Needs Review' if decision and decision.custom_sr_pending_status else 'Short Leave' if short_name else presence,
            policy_actions=actions, controlled=bool(decision_policy and decision_policy.get('attendance_hr_controls')),
            suggested_status=decision.custom_sr_pending_status if decision else None,
            short_leave_request=short_name, short_leave_status=short_status,
            department=employee_gateway.get_value("Department",person.department,"department_name") if person.department else "Unassigned",
            shift=shift.shift_name if shift else "Not assigned", status=record.attendance_status if record else "Not marked",
            modified=str(record.modified) if record else None, blocked=blocked,
            display_status=presence, day_type=off_day, time_source=time_source, effective_in=effective_in, effective_out=effective_out,
            working_hours=flt(record.working_hours) if record else 0,
            punch_in=ins[0] if ins else None, punch_out=outs[-1] if outs else None,
            manual_in=str(record.manual_in_time) if record and record.manual_in_time else "",
            break_minutes=flt(record.manual_break_minutes) if record else 0,
            manual_out=str(record.manual_out_time) if record and record.manual_out_time else ""))
    return dict(date=day, rows=rows, closed=bool(closed))


def _parse_manual_time(value, label):
    """Return a complete, site-local datetime or an actionable row error."""
    try:
        if isinstance(value, str):
            if len(value) < 16 or value[10] not in (' ', 'T'):
                raise ValueError()
            value = datetime.fromisoformat(value)
        if not isinstance(value, datetime) or value.tzinfo is not None:
            raise ValueError()
        return value
    except (TypeError, ValueError, OverflowError):
        frappe.throw(_("Enter a valid {0} date and time in YYYY-MM-DD HH:MM format (24-hour time, in the site timezone).").format(label))


def _validate_manual_times(first, last, day):
    if first.date() != day:
        frappe.throw(_("IN date {0} must match the selected attendance date {1}.").format(first.date(), day))
    if last <= first:
        frappe.throw(_("OUT must be after IN. Use 20:40 for 8:40 PM; 08:40 is morning. For overnight work, select next-day checkout."))
    if (last - first).total_seconds() > 86400:
        frappe.throw(_("The IN-to-OUT interval cannot exceed 24 hours. Check the dates and next-day checkout option."))
    # HR may record the full scheduled day before checkout has occurred.
    # Attendance-date eligibility is checked separately by review_changes.


def prepare(company, day, change):
    person, schedule, pattern, shift, blocked = context(change.get('employee'), company, day)
    if blocked: frappe.throw(_(blocked))
    name = employee_gateway.get_value("Attendance", {"employee": person.name, "attendance_date": day}, "name")
    doc = employee_gateway.get_doc("Attendance", name) if name else frappe.new_doc("Attendance")
    if name and doc.processing_status == "Locked": frappe.throw(_("Attendance is locked."))
    if (str(doc.modified) if name else None) != change.get('modified'):
        frappe.throw(_("Attendance changed since you loaded the table. Reload before saving."))
    reason = (change.get('reason') or '').strip()
    if not reason: frappe.throw(_("A reason is required for manual attendance."))
    requested_status = change.get('status')
    status = requested_status
    from sr_hrms.api.attendance_decisions import controls
    decision_policy, actions = controls(company, day, person.name)
    if decision_policy and decision_policy.get('attendance_hr_controls'):
        if status not in actions: frappe.throw(_('This HR attendance action is disabled by policy.'))
        from sr_hrms.services.attendance.automation import financial_lock
        financial_lock(person.name, day)
    if status not in ('Present','Absent','Half Day','Calculate from times'):
        frappe.throw(_("Choose Present, Absent, Half Day or Calculate from times."))
    first, last = change.get('manual_in'), change.get('manual_out')
    if not first and not last and status != 'Absent':
        # Reuse saved corrections or one unambiguous recorded work interval.
        # Multiple intervals require HR review of breaks; never invent shift punches.
        if doc.manual_in_time and doc.manual_out_time:
            first, last = doc.manual_in_time, doc.manual_out_time
        else:
            punches = employee_gateway.get_all('Employee Checkin', filters={
                'employee': person.name,
                'time': ['between', [str(day)+' 00:00:00', str(day)+' 23:59:59']],
            }, fields=['time', 'log_type'], order_by='time asc')
            if len(punches) == 2 and punches[0].log_type == 'IN' and punches[1].log_type == 'OUT':
                first, last = punches[0].time, punches[1].time
    if bool(first) != bool(last): frappe.throw(_("Enter both manual in and out times, or leave both empty."))
    hours = 0
    breaks=flt(change.get('break_minutes'))
    if not math.isfinite(breaks):
        frappe.throw(_("Break minutes must be a finite number."))
    if breaks<0 or (breaks and not first): frappe.throw(_("Break minutes require manual times and cannot be negative."))
    if first:
        first, last = _parse_manual_time(first, "IN"), _parse_manual_time(last, "OUT")
        _validate_manual_times(first, last, day)
        hours = (last-first).total_seconds()/3600
        if breaks>=hours*60: frappe.throw(_("Break minutes must be less than the work interval."))
        hours-=breaks/60
    if status == 'Calculate from times':
        if not first or not shift: frappe.throw(_("Manual times and an assigned shift are required to calculate attendance."))
        policy=employee_gateway.get_doc('Attendance Policy',shift.attendance_policy)
        from sr_hrms.services.attendance.thresholds import classify_hours, REVIEW_REASON
        from sr_hrms.services.attendance.processor import _shift_window
        from sr_hrms.services.attendance.grace import endpoint_credits
        shift_start, shift_end = _shift_window(day, shift)[:2]
        grace = sum(endpoint_credits(policy, shift_start, shift_end, first, last))
        status, review = classify_hours(policy, hours*3600 + grace, pattern.expected_working_hours,
            off_day=bool(_is_holiday(schedule.holiday_list, day) or not pattern.is_working_day))
        if review:
            frappe.throw(_(REVIEW_REASON + ' Select the reviewed Present, Half Day or Absent status and record the reason.'))
    # Calculated absence retains the work evidence that produced the result.
    # Only an explicit Absent choice conflicts with supplied working times.
    if requested_status=='Absent' and first: frappe.throw(_("Remove manual work times before marking Absent, or choose a worked status."))
    off_day = 'Holiday HRO' if _is_holiday(schedule.holiday_list, day) else 'Weekly Off' if not pattern.is_working_day else None
    if off_day:
        if status != 'Absent' and not first:
            from sr_hrms.services.hr_policy import policy_for
            version = policy_for(company, day, person.name)
            if not version or not version.allow_hr_direct or not shift:
                frappe.throw(_("No complete recorded IN/OUT pair is available. Enter the actual worked times in Manual in and Manual out, then review and save. Approval alone does not provide actual times."))
            # HR HRO explicitly attests a full/half worked day. Do not invent punches.
            from sr_hrms.services.hr_policy import benefit_thresholds
            from sr_hrms.services.holiday_benefits import work_event
            full, half = benefit_thresholds(version, work_event(person.name, company, day))
            hours = full if status == 'Present' else half
            reason += _(" [HR HRO verified {0} worked hours without punches]").format(hours)
        # Keep the paid rest-day classification; hours determine the extra benefit.
        status = off_day
    old=dict(status=doc.attendance_status if name else 'Not marked', working_hours=doc.working_hours if name else 0,
             manual_in=str(doc.manual_in_time or ''), manual_out=str(doc.manual_out_time or ''), break_minutes=flt(doc.manual_break_minutes))
    values=dict(employee=person.name, company=company, attendance_date=day, attendance_status=status,
        work_schedule=schedule.name, shift_type=shift.name if shift else None, source='Manual', processing_status='Manual Override',
        manual_in_time=first, manual_out_time=last, manual_break_minutes=breaks, remarks=reason,
        working_hours=flt(hours,6) if first or off_day else (0 if status=='Absent' else flt(doc.working_hours)))
    from sr_hrms.services.hr_policy import policy_for
    version = policy_for(company, day, person.name)
    if version and version.get('ot_payroll_enabled'):
        values['overtime_minutes'] = 0
        if first and last and shift and status != 'Absent':
            from sr_hrms.services.attendance.processor import _shift_window
            shift_policy = employee_gateway.get_doc('Attendance Policy', shift.attendance_policy)
            from sr_hrms.services.overtime_calculation import overtime_minutes
            from sr_hrms.services.holiday_benefits import work_event
            shift_start, shift_end = _shift_window(day, shift)[:2]
            values['overtime_minutes'] = overtime_minutes(first, last, shift_start, shift_end,
                hours * 3600, shift_policy, version, work_event(person.name, company, day),
                break_seconds=breaks * 60)
    return doc, values, dict(employee=person.name, employee_name=person.full_name, old=old,
        new=dict(status=status,working_hours=values['working_hours'],manual_in=str(first or ''),manual_out=str(last or ''),break_minutes=breaks),reason=reason)


@frappe.whitelist(methods=["POST"])
def review_changes(date, changes, save=0, quote=None):
    company, day = scope(date)
    changes=frappe.parse_json(changes)
    if not isinstance(changes,list) or not 1<=len(changes)<=200: frappe.throw(_("Select between 1 and 200 changed employees."))
    if any(not isinstance(row, dict) or not isinstance(row.get('employee'), str)
           or not row['employee'].strip() for row in changes):
        frappe.throw(_("Each attendance change must identify an employee."))
    ids=[r.get('employee') for r in changes]
    if len(set(ids))!=len(ids): frappe.throw(_("An employee can only appear once."))
    for employee in sorted(ids): employee_gateway.get_doc('Employee HRO',employee,for_update=True)
    # Hold period rows while saving; status changes must wait for this transaction.
    frappe.db.sql('SELECT name FROM `tabAttendance Period` WHERE company=%s AND from_date<=%s AND to_date>=%s FOR UPDATE',(company,day,day))
    for employee in sorted(ids):
        ensure_period_is_open(company,day,employee=employee)
    prepared, errors = [], []
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.attendance import time_marking
    timed={r['employee'] for r in changes if time_marking.enabled(policy_for(company,day,r['employee']))}
    for change in changes:
        try: prepared.append(time_marking.prepare(company,day,change,prepare) if change['employee'] in timed else prepare(company,day,change))
        except frappe.ValidationError as exc:
            errors.append(dict(employee=change.get('employee'),message=str(exc)))
    if errors: return dict(errors=errors, saved=0)
    import hashlib
    signature=hashlib.sha256(json.dumps([p[2] for p in prepared],sort_keys=True,default=str).encode()).hexdigest()
    if not int(save): return dict(preview=[p[2] for p in prepared], errors=[],quote=signature)
    if timed and quote!=signature:frappe.throw('The preview changed. Review attendance again before saving.')
    frappe.db.savepoint('time_marking_batch')
    try:
        for change,(doc,values,preview) in zip(changes,prepared):
            if change['employee'] in timed:
                doc,values,actual=time_marking.prepare(company,day,change,prepare,preview=False)
                if actual!=preview:frappe.throw('Calculated result changed. Review the attendance again.')
            doc.update(values)
            if doc.get('custom_sr_pending_status') and change['employee'] not in timed:
                doc.custom_sr_pending_status = ''
            from sr_hrms.services.attendance.automation import writing
            with writing():doc.save(ignore_permissions=True)
            doc.add_comment('Info',escape_html('HR HRO attendance change: '+json.dumps(preview,default=str)))
    except Exception:
        frappe.db.rollback(save_point='time_marking_batch')
        raise
    return dict(saved=len(prepared), errors=[])

"""Mutually exclusive leave or extra-pay benefits for approved rest-day work."""
import calendar
import hashlib

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import flt, getdate, get_datetime, now_datetime

BENEFITS = ("Comp-off leave", "Double pay")


def has_future_work_times(attendance):
    stamps = [attendance.get(field) for field in ('in_time', 'out_time', 'manual_in_time', 'manual_out_time')]
    for field in ('first_checkin', 'last_checkout'):
        if attendance.get(field):
            stamps.append(frappe.db.get_value('Employee Checkin', attendance.get(field), 'time'))
    return any(stamp and get_datetime(stamp) > now_datetime() for stamp in stamps)


def has_work_evidence(attendance):
    """Complete recorded punches or a validated, explicitly entered interval."""
    return bool((attendance.get('first_checkin') and attendance.get('last_checkout'))
        or (attendance.get('manual_in_time') and attendance.get('manual_out_time')))


def eligible_off_day(employee, company, day, policy=None):
    """Resolve the actual assigned schedule, never assume Saturday/Sunday."""
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _is_holiday
    day = getdate(day)
    assignment = _effective_assignment("Work Schedule Assignment", employee, company, day)
    if not assignment:
        return False
    schedule = employee_gateway.get_doc("Work Schedule", assignment.work_schedule)
    row = _schedule_day(schedule, assignment.from_date, getdate(day))
    event = work_event(employee, company, day)
    holiday = event == 'Holiday'
    weekly_off = event == 'Weekly Off'
    special = policy and str(getdate(day)) in {
        value.strip() for value in (policy.special_dates or "").splitlines() if value.strip()
    }
    from sr_hrms.services.optional_work_policies import premium_day
    return bool(special or premium_day(policy, day) or (holiday and (not policy or policy.eligible_holidays))
                or (weekly_off and (not policy or policy.eligible_weekly_offs)))


def sync_attendance_benefit(attendance):
    """Policy-controlled service; one request per date, serialized by employee.

    Existing HR HRO decisions are never silently resurrected or changed on replay.
    """
    from sr_hrms.services.hr_policy import policy_for
    from frappe.utils import today
    employee_gateway.get_doc('Employee HRO', attendance.employee, for_update=True)
    # A retry may hold a stale object from before a correction committed.
    if attendance.name:
        attendance = employee_gateway.get_doc('Attendance', attendance.name, for_update=True)
    policy = policy_for(attendance.company, attendance.attendance_date, attendance.employee)
    workflow_policy = policy_for(attendance.company, today(), attendance.employee)
    benefit = benefit_for(attendance.company, attendance.attendance_status,
                          attendance.attendance_date, attendance.employee)
    mode = workflow_policy.get("attendance_benefit_workflow") if workflow_policy else None
    if benefit == 'Comp-off leave' and policy and policy.get('comp_off_credit_mode'):
        mode = {'Automatic from Attendance': 'Automatic Approval',
                'Application + HR Approval': 'Employee / HR Request',
                'Attendance + HR Approval': 'Create for HR Approval'}.get(policy.comp_off_credit_mode)
    if mode not in ("Create for HR Approval", "Automatic Approval"):
        return
    if (attendance.processing_status not in ("Processed", "Manual Override")
            or not attendance.shift_type or not eligible_off_day(attendance.employee,
                attendance.company, attendance.attendance_date, policy)):
        return
    # A privileged/manual import must not turn future work into a leave credit.
    if getdate(attendance.attendance_date) > getdate(today()):
        return
    if has_future_work_times(attendance):
        return
    if policy and not policy.allow_hr_direct and not has_work_evidence(attendance):
        return
    from sr_hrms.services.attendance.grace import benefit_hours
    hours = benefit_hours(attendance)
    if policy:
        full, half = work_benefit_thresholds(policy, attendance.employee, attendance.company, attendance.attendance_date)
        policy_evidence = policy.name
    else:
        # Enabling automation today must also handle pre-policy attendance.
        # Match the approval workflow's historical shift thresholds.
        policy_name = employee_gateway.get_value('Shift Type', attendance.shift_type, 'attendance_policy')
        if not policy_name:
            return
        attendance_policy = employee_gateway.get_doc('Attendance Policy', policy_name)
        full, half = flt(attendance_policy.minimum_hours_present), flt(attendance_policy.minimum_hours_half_day)
        policy_evidence = f'Attendance Policy {policy_name}'
    days = 1 if hours >= full > 0 else .5 if hours >= half > 0 else 0
    if not days:
        return
    if benefit == 'No benefit':
        return
    employee_gateway.get_doc("Employee HRO", attendance.employee, for_update=True)
    existing = frappe.db.sql('''SELECT name, status FROM `tabHoliday Work Request`
        WHERE employee=%s AND company=%s AND work_date=%s ORDER BY creation, name FOR UPDATE''',
        (attendance.employee, attendance.company, attendance.attendance_date), as_dict=True)
    if any(row.status != 'Draft' for row in existing):
        return
    user = frappe.session.user
    try:
        # The published admin policy authorizes this service, including scheduled jobs.
        frappe.set_user("Administrator")
        if existing:
            request = frappe.get_doc('Holiday Work Request', existing[0].name)
            request.comp_off_days = days
            request.save(ignore_permissions=True)
            request.add_comment('Info', f'Draft reconciled by attendance policy: {attendance.name}; {hours:g} hours; {policy_evidence}. Original request reason and author retained.')
        else:
            request = employee_gateway.get_doc(dict(doctype="Holiday Work Request", employee=attendance.employee,
                work_date=attendance.attendance_date, comp_off_days=days,
                reason=f"Recorded attendance {attendance.name}: {hours:g} worked hours; policy {policy_evidence}"))
            request.flags.from_recorded_attendance = True
            request.insert(ignore_permissions=True)
        request.flags.automatic_attendance_approval = mode == 'Automatic Approval'
        request.submit_for_approval()
        if mode == "Automatic Approval":
            request.approve("Automatically approved under the effective company HR HRO policy.")
        request.add_comment("Info", f"Generated from attendance by policy service; initiating user: {user}")
    finally:
        frappe.set_user(user)


@frappe.whitelist()
def leave_balance(employee):
    from sr_hrms.services.attendance.rules import can_submit_employee_request
    from sr_hrms.services.payroll import get_comp_off_summary, comp_off_credit_order
    if not can_submit_employee_request(employee):
        frappe.throw(_("You cannot view this employee's comp-off balance."), frappe.PermissionError)
    company = employee_gateway.get_value("Employee HRO", employee, "company")
    summary = get_comp_off_summary(employee, company)
    available = sorted([c for c in summary.credits if c.balance > 0], key=comp_off_credit_order)
    return dict(balance=summary.balance, used=summary.used, reserved=summary.reserved,
                expired=summary.expired, next_expiry=available[0] if available else None)


def work_event(employee, company, day):
    """A public/company holiday takes precedence over a simultaneous weekly off."""
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _is_holiday
    day = getdate(day)
    assignment = _effective_assignment('Work Schedule Assignment', employee, company, day)
    if assignment:
        schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule)
        if _is_holiday(schedule.holiday_list, getdate(day)):
            weekly = employee_gateway.get_value('Holiday',
                {'parent': schedule.holiday_list, 'holiday_date': getdate(day)}, 'weekly_off')
            return 'Weekly Off' if weekly else 'Holiday'
        row = _schedule_day(schedule, assignment.from_date, getdate(day))
        from sr_hrms.services.schedule_exceptions import effective_day
        row = effective_day(employee, day, row)
        if row and not row.is_working_day:
            return 'Weekly Off'
    return 'Additional Date'


def resolved_benefit(company, attendance_status, work_date=None, employee=None):
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.hr_policy import compensation_rule
    from frappe.utils import today
    policy = policy_for(company, work_date or today(), employee)
    event = (work_event(employee, company, work_date or today()) if employee else
             'Holiday' if attendance_status in ('Holiday', 'Holiday HRO') else 'Weekly Off')
    employment = employee_gateway.get_value('Employee HRO', employee, 'employment_type') if employee else None
    fallback = (employee_gateway.get_value('Company', company, 'off_day_work_benefit') or BENEFITS[0]) if not policy else BENEFITS[0]
    result = compensation_rule(policy, event, employment, fallback)
    from sr_hrms.services.premium_week import required, eligible
    if required(policy, work_date or today()) and not eligible(employee, company, work_date or today()):
        # Do not bypass the Sunday condition through the overlapping off-day rule.
        result.update(benefit='No benefit', event=event, employment_type=employment)
        return result
    from sr_hrms.services.optional_work_policies import premium_day
    if premium_day(policy, work_date or today()):
        # Resolve a single benefit, without changing the day's roster identity.
        calendar_eligible = ((event == 'Holiday' and policy.eligible_holidays) or
                             (event == 'Weekly Off' and policy.eligible_weekly_offs))
        take_premium = not calendar_eligible or policy.premium_overlap == 'Weekday Premium First'
        if calendar_eligible and policy.premium_overlap == 'Highest Pay Only':
            from sr_hrms.services.hr_policy import benefit_thresholds
            attendance_name = employee_gateway.get_value('Attendance', {'employee': employee,
                'attendance_date': work_date or today()}, 'name')
            from sr_hrms.services.attendance.grace import benefit_hours
            hours = benefit_hours(employee_gateway.get_doc('Attendance', attendance_name)) if attendance_name else None
            def fraction(full, half):
                return 1 if hours is None or flt(hours) >= full else .5 if flt(hours) >= half else 0
            premium_days = fraction(flt(policy.premium_full_hours), flt(policy.premium_half_hours))
            calendar_days = fraction(*benefit_thresholds(policy, event))
            take_premium = result.benefit == 'No benefit' or (result.benefit == 'Double pay' and
                premium_days * (flt(policy.premium_multiplier) - result.ordinary_pay_included) >
                calendar_days * (result.multiplier - result.ordinary_pay_included))
        if take_premium:
            result.update(benefit='Double pay', multiplier=flt(policy.premium_multiplier), premium_selected=True)
    result.update(event=event, employment_type=employment)
    return result


def work_benefit_thresholds(policy, employee, company, day, attendance_policy=None):
    rule = resolved_benefit(company, None, day, employee)
    if rule.get('premium_selected'):
        return flt(policy.premium_full_hours), flt(policy.premium_half_hours)
    from sr_hrms.services.hr_policy import benefit_thresholds
    return benefit_thresholds(policy, work_event(employee, company, day), attendance_policy)


def benefit_for(company, attendance_status, work_date=None, employee=None):
    return resolved_benefit(company, attendance_status, work_date, employee).benefit


def extra_pay(monthly_gross, work_date, days):
    date = getdate(work_date)
    return flt(flt(monthly_gross) / calendar.monthrange(date.year, date.month)[1] * flt(days), 2)


def active_slip(request_name, exclude=None):
    return frappe.db.sql("""
        SELECT s.name FROM `tabSalary Slip` s
        JOIN `tabSalary Detail` c ON c.parent=s.name AND c.parenttype='Salary Slip'
        WHERE c.holiday_work_request=%s AND s.status!='Cancelled' AND s.name!=%s
        LIMIT 1 FOR UPDATE
    """, (request_name, exclude or ""))


def add_double_pay(doc):
    preview = (getattr(doc, 'flags', None) or {}).get('readiness_preview')
    # Only writers consume the benefit and need to serialize with approval and cancellation.
    if not preview:
        employee_gateway.get_doc("Employee HRO", doc.employee, for_update=True)
    requests = employee_gateway.get_all("Holiday Work Request", filters={
        "employee": doc.employee, "company": doc.company, "status": "Approved",
        "benefit_type": "Double pay", "work_date": ["<=", doc.end_date],
    }, fields=["name", "work_date", "extra_pay_amount"], order_by="work_date asc")
    total = 0
    for request in requests:
        # A reset demo has no old slips to prove historical consumption.
        # Keep its preview confined to the explicitly selected simulation month.
        from sr_hrms.services.payroll_demo import is_demo_month
        if is_demo_month(doc.company, doc.end_date) and getdate(request.work_date) < getdate(doc.start_date):
            continue
        if active_slip(request.name, doc.flags.get('preview_existing') if preview else doc.name):
            continue
        from sr_hrms.services.premium_week import assert_payable
        assert_payable(doc.employee, doc.company, request.work_date)
        component_name = "Holiday HRO / Weekly-off Extra Pay"
        component = employee_gateway.get_value("Salary Component", {
            "company": doc.company, "component_name": component_name,
        }, "name")
        if not component and preview:
            scoped_name = f"{component_name} [{hashlib.sha256(doc.company.encode()).hexdigest()[:12]}]"
            component = employee_gateway.get_value('Salary Component', {
                'company': doc.company, 'component_name': scoped_name,
            }, 'name')
        if not component and not preview:
            # Native HRMS enforces salary_component uniqueness across companies.
            # Retain existing legacy components, but scope new system components.
            scoped_name = f"{component_name} [{hashlib.sha256(doc.company.encode()).hexdigest()[:12]}]"
            employee_gateway.get_doc('Company', doc.company, for_update=True)
            existing = frappe.db.get_values('Salary Component',
                filters={'company': doc.company, 'component_name': scoped_name},
                fieldname='name', for_update=True)
            component = existing[0][0] if existing else employee_gateway.get_doc({
                "doctype": "Salary Component", "company": doc.company,
                "component_name": scoped_name, "component_type": "Earning",
                "payroll_category": "Earning", "affects_gross": 1,
                "affects_net_pay": 1, "is_taxable": 1}).insert(ignore_permissions=True).name
        amount = flt(request.extra_pay_amount, 2)
        doc.append("earnings", {
            "salary_component": component, "component_name": component_name,
            "component_type": "Earning", "payroll_category": "Earning",
            "monthly_amount": amount, "amount": amount, "depends_on_payment_days": 0,
            "is_taxable": 1, "affects_gross": 1, "affects_net_pay": 1,
            "holiday_work_request": request.name,
            "calculation_explanation": employee_gateway.get_value('Holiday Work Request', request.name,
                'benefit_calculation') or _("One additional daily wage for {0}; normal holiday pay is included in monthly salary.").format(request.work_date),
        })
        total += amount
    return flt(total, 2)

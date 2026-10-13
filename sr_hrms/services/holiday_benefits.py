"""Mutually exclusive leave or extra-pay benefits for approved rest-day work."""
import calendar

import frappe
from frappe import _
from frappe.utils import flt, getdate

BENEFITS = ("Comp-off leave", "Double pay")


def eligible_off_day(employee, company, day, policy=None):
    """Resolve the actual assigned schedule, never assume Saturday/Sunday."""
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _is_holiday
    assignment = _effective_assignment("Work Schedule Assignment HRO", employee, company, day)
    if not assignment:
        return False
    schedule = frappe.get_doc("Work Schedule HRO", assignment.work_schedule)
    row = _schedule_day(schedule, assignment.from_date, getdate(day))
    holiday = _is_holiday(schedule.holiday_list, getdate(day))
    weekly_off = row and not row.is_working_day
    special = policy and str(getdate(day)) in (policy.special_dates or "").splitlines()
    return bool(special or (holiday and (not policy or policy.eligible_holidays))
                or (weekly_off and (not policy or policy.eligible_weekly_offs)))


def sync_attendance_benefit(attendance):
    """Policy-controlled service; one request per date, serialized by employee.

    Existing HR HRO decisions are never silently resurrected or changed on replay.
    """
    from sr_hrms.services.hr_policy import policy_for
    from frappe.utils import today
    policy = policy_for(attendance.company, attendance.attendance_date)
    workflow_policy = policy_for(attendance.company, today())
    mode = workflow_policy.get("attendance_benefit_workflow") if workflow_policy else None
    if mode not in ("Create for HR Approval", "Automatic Approval"):
        return
    if (attendance.processing_status not in ("Processed", "Manual Override")
            or not attendance.shift_type or not eligible_off_day(attendance.employee,
                attendance.company, attendance.attendance_date, policy)):
        return
    hours = flt(attendance.working_hours)
    days = 1 if hours >= policy.full_day_hours else .5 if hours >= policy.half_day_hours else 0
    if not days:
        return
    frappe.get_doc("Employee HRO", attendance.employee, for_update=True)
    if frappe.db.exists("Comp Off Request HRO", {"employee": attendance.employee,
            "company": attendance.company, "work_date": attendance.attendance_date}):
        return
    user = frappe.session.user
    try:
        # The published admin policy authorizes this service, including scheduled jobs.
        frappe.set_user("Administrator")
        request = frappe.get_doc(dict(doctype="Comp Off Request HRO", employee=attendance.employee,
            work_date=attendance.attendance_date, comp_off_days=days,
            reason=f"Recorded attendance {attendance.name}: {hours:g} worked hours; policy {policy.name}"))
        request.flags.from_recorded_attendance = True
        request.insert(ignore_permissions=True)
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
    company = frappe.db.get_value("Employee HRO", employee, "company")
    summary = get_comp_off_summary(employee, company)
    available = sorted([c for c in summary.credits if c.balance > 0], key=comp_off_credit_order)
    return dict(balance=summary.balance, used=summary.used, reserved=summary.reserved,
                expired=summary.expired, next_expiry=available[0] if available else None)


def benefit_for(company, attendance_status, work_date=None):
    from sr_hrms.services.hr_policy import policy_for
    from frappe.utils import today
    policy = policy_for(company, work_date or today())
    if policy: return policy.comp_off_benefit
    return frappe.db.get_value("Company HRO", company, "off_day_work_benefit") or BENEFITS[0]


def extra_pay(monthly_gross, work_date, days):
    date = getdate(work_date)
    return flt(flt(monthly_gross) / calendar.monthrange(date.year, date.month)[1] * flt(days), 2)


def active_slip(request_name, exclude=None):
    return frappe.db.sql("""
        SELECT s.name FROM `tabSalary Slip HRO` s
        JOIN `tabSalary Slip Component HRO` c ON c.parent=s.name AND c.parenttype='Salary Slip HRO'
        WHERE c.holiday_work_request=%s AND s.status!='Cancelled' AND s.name!=%s
        LIMIT 1 FOR UPDATE
    """, (request_name, exclude or ""))


def add_double_pay(doc):
    # Lock the same employee as approval/cancellation to prevent double consumption.
    frappe.get_doc("Employee HRO", doc.employee, for_update=True)
    requests = frappe.get_all("Comp Off Request HRO", filters={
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
        if active_slip(request.name, doc.name):
            continue
        component_name = "Holiday HRO / Weekly-off Extra Pay"
        component = frappe.db.get_value("Salary Component HRO", {
            "company": doc.company, "component_name": component_name,
        }, "name")
        if not component:
            component = frappe.get_doc({"doctype": "Salary Component HRO", "company": doc.company,
                "component_name": component_name, "component_type": "Earning",
                "payroll_category": "Earning", "affects_gross": 1,
                "affects_net_pay": 1, "is_taxable": 1}).insert(ignore_permissions=True).name
        amount = flt(request.extra_pay_amount, 2)
        doc.append("earnings", {
            "salary_component": component, "component_name": component_name,
            "component_type": "Earning", "payroll_category": "Earning",
            "monthly_amount": amount, "amount": amount, "depends_on_payment_days": 0,
            "is_taxable": 1, "affects_gross": 1, "affects_net_pay": 1,
            "holiday_work_request": request.name,
            "calculation_explanation": _("One additional daily wage for {0}; normal holiday pay is included in monthly salary.").format(request.work_date),
        })
        total += amount
    return flt(total, 2)

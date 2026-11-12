"""Native HRMS work-day benefit boundary used during backend migration.

Approval callers supply their reviewed rate; this service is not whitelisted.
No legacy employee, attendance or payroll records are read or written here.
"""
import calendar

import frappe
from frappe.utils import flt, getdate


def _attendance(name):
    attendance = frappe.get_doc("Attendance", name)
    attendance.check_permission("read")
    from sr_hrms.standard_company import validate
    validate(attendance)
    from sr_hrms.services.hr_policy import policy_for
    if policy_for(attendance.company, attendance.attendance_date, attendance.employee):
        frappe.throw('Use Holiday Work Request to apply the effective company policy and retain its approval snapshot.')
    # Serialize leave and payment approval for the same employee.
    frappe.db.sql("select name from `tabEmployee` where name=%s for update", attendance.employee)
    if frappe.db.exists('Holiday Work Request', {'employee': attendance.employee,
            'work_date': attendance.attendance_date, 'status': 'Approved'}):
        frappe.throw('An approved Holiday Work Request already covers this work date.')
    if attendance.docstatus != 1 or attendance.status not in {"Present", "Half Day", "Work From Home"}:
        frappe.throw("A submitted worked attendance record is required.")
    if flt(attendance.working_hours) <= 0:
        frappe.throw("Recorded working hours are required.")
    from hrms.hr.utils import get_holiday_dates_for_employee
    if not get_holiday_dates_for_employee(attendance.employee, attendance.attendance_date,
                                           attendance.attendance_date):
        frappe.throw("The work date must be a holiday or weekly off in the employee's calendar.")
    return attendance


def _leave_requests(attendance):
    return frappe.get_all("Compensatory Leave Request", filters={
        "employee": attendance.employee, "docstatus": 1,
        "work_from_date": ["<=", attendance.attendance_date],
        "work_end_date": [">=", attendance.attendance_date],
    }, pluck="name")


def _payments(attendance):
    return frappe.get_all("Additional Salary", filters={
        "employee": attendance.employee, "ref_doctype": "Attendance",
        "ref_docname": attendance.name, "docstatus": ["!=", 2],
    }, pluck="name")


def approve_extra_pay(attendance_name, salary_component, monthly_rate, days=1):
    """One additional daily wage; ordinary rest-day pay stays in monthly salary."""
    for permission in ("create", "submit"):
        if not frappe.has_permission("Additional Salary", permission):
            frappe.throw("Additional Salary approval permission is required.", frappe.PermissionError)
    attendance = _attendance(attendance_name)
    if _leave_requests(attendance):
        frappe.throw("Compensatory leave is already credited for this work date.")
    days = flt(days)
    if days not in (0.5, 1) or (attendance.status == "Half Day" and days > 0.5):
        frappe.throw("Credit must match a full or half worked day.")
    if flt(monthly_rate) <= 0:
        frappe.throw("A positive reviewed monthly rate is required.")
    component = frappe.get_doc("Salary Component", salary_component)
    component.check_permission("read")
    if component.type != "Earning" or component.disabled or component.depends_on_payment_days:
        frappe.throw("Choose an enabled earning component without payment-day proration.")
    work_date = getdate(attendance.attendance_date)
    amount = flt(flt(monthly_rate) / calendar.monthrange(work_date.year, work_date.month)[1] * days, 2)
    existing = _payments(attendance)
    if len(existing) > 1:
        frappe.throw("Multiple work-day payment records need review.")
    if existing:
        doc = frappe.get_doc("Additional Salary", existing[0])
        doc.check_permission("read")
        if doc.salary_component != salary_component or flt(doc.amount, 2) != amount or doc.disabled:
            frappe.throw("Existing work-day payment differs; review it before retrying.")
    else:
        doc = frappe.get_doc(dict(doctype="Additional Salary", employee=attendance.employee,
            company=attendance.company, salary_component=salary_component, amount=amount,
            payroll_date=work_date, is_recurring=0, overwrite_salary_structure_amount=0,
            ref_doctype="Attendance", ref_docname=attendance.name)).insert()
    if doc.docstatus == 0:
        doc.submit()
    return doc


def approve_compensatory_leave(attendance_name, leave_type, reason):
    for permission in ("create", "submit"):
        if not frappe.has_permission("Compensatory Leave Request", permission):
            frappe.throw("Compensatory leave approval permission is required.", frappe.PermissionError)
    attendance = _attendance(attendance_name)
    if _payments(attendance):
        frappe.throw("Extra payment is already recorded for this work date.")
    if not frappe.db.get_value("Leave Type", leave_type, "is_compensatory"):
        frappe.throw("Choose a compensatory Leave Type.")
    if not (reason or "").strip():
        frappe.throw("A reason is required.")
    existing = _leave_requests(attendance)
    if existing:
        if len(existing) != 1:
            frappe.throw("Multiple compensatory requests need review.")
        doc = frappe.get_doc("Compensatory Leave Request", existing[0])
        doc.check_permission("read")
        if doc.leave_type != leave_type:
            frappe.throw("Existing compensatory leave uses a different Leave Type.")
        return doc
    half_day = attendance.status == "Half Day"
    return frappe.get_doc(dict(doctype="Compensatory Leave Request", employee=attendance.employee,
        leave_type=leave_type, work_from_date=attendance.attendance_date,
        work_end_date=attendance.attendance_date, half_day=int(half_day),
        half_day_date=attendance.attendance_date if half_day else None,
        reason=reason.strip())).insert().submit()

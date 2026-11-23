"""HR HRO table actions reuse the existing comp-off approval and ledger workflow."""
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import getdate, today, flt
from sr_hrms.api.daily_overview import allowed_company
from sr_hrms.services.attendance.rules import require_company_hr_manager
from sr_hrms.services.holiday_benefits import benefit_for, resolved_benefit, eligible_off_day


def scope():
    company = allowed_company()
    require_company_hr_manager(company)
    return company


@frappe.whitelist()
def get_rows(date=None):
    company = scope()
    if not date:
        frappe.throw("Choose a work date.")
    day = getdate(date)
    attendance = employee_gateway.get_all("Attendance", filters={"company": company,
        "attendance_date": day, "attendance_status": ["in", ["Holiday HRO", "Weekly Off"]]},
        fields=["employee", "attendance_status", "working_hours", "processing_status"])
    requests = employee_gateway.get_all("Holiday Work Request", filters={"company": company, "work_date": day},
        fields=["name", "employee", "employee_name", "status", "comp_off_days", "reason", "expiry_date", "benefit_type", "credit_source"], order_by="creation desc")
    rows = []
    attendance_by_employee = {a.employee: a for a in attendance}
    employees = frappe.get_all("Employee", filters={"company": company,
        "date_of_joining": ["<=", day]},
        fields=["name", "employee_name as full_name", "employee_number as employee_code",
                "custom_sr_last_working_date", "relieving_date", "status", "custom_sr_status"],
        order_by="employee_name asc")
    for person in employees:
        status = person.custom_sr_status or person.status
        if status not in ("Active", "On Leave", "Exited", "Left"):
            continue
        last_working_date = person.custom_sr_last_working_date or person.relieving_date
        if last_working_date and getdate(last_working_date) < day:
            continue
        att = attendance_by_employee.get(person.name) or dict(employee=person.name,
            attendance_status="No off-day attendance", working_hours=0, processing_status="Not recorded")
        rule = resolved_benefit(company, att.get('attendance_status'), day, person.name)
        from sr_hrms.services.hr_policy import policy_for, comp_expiry
        employee_policy = policy_for(company, day, person.name)
        rows.append(dict(att, employee_name=person.full_name, employee_code=person.employee_code,
            benefit=rule.benefit, total_pay_multiplier=rule.multiplier,
            allow_hr_direct=bool(employee_policy.allow_hr_direct) if employee_policy else True,
            eligible_work_date=day <= getdate(today()) and eligible_off_day(person.name, company, day, employee_policy),
            policy_version=employee_policy.name if employee_policy else None,
            comp_off_expiry=comp_expiry(company, day, person.name),
            assigned_policy=bool(employee_policy and employee_policy.get('assignment_only')),
            has_request=any(r.employee == person.name and r.status in ("Draft", "Pending Approval", "Approved") for r in requests)))
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(company, day)
    return dict(rows=rows, requests=requests, benefit=benefit_for(company, None, day),
        expiry_mode=(policy.get('comp_off_expiry_mode') or 'Calendar Months') if policy else 'Calendar Months',
        validity_days=policy.get('comp_off_days') if policy else None,
        validity_months=policy.comp_off_months if policy else 3,
        expiry_inclusive=bool(policy.expiry_inclusive) if policy else True,
        allow_hr_direct=bool(policy.allow_hr_direct) if policy else True)


@frappe.whitelist(methods=["POST"])
def take_action(action, employee=None, date=None, days=None, reason=None, request=None):
    company = scope()
    if action not in ("mark", "approve", "reject"):
        frappe.throw("Unknown action.")
    if not (reason or "").strip():
        frappe.throw("Enter a reason or review note.")
    if action == "mark":
        if not employee or not date:
            frappe.throw("Choose an employee and work date.")
        person = employee_gateway.get_doc("Employee HRO", employee, for_update=True)
        if person.company != company:
            frappe.throw("Employee HRO is outside your company.", frappe.PermissionError)
        day = getdate(date)
        if day > getdate(today()):
            frappe.throw("Future work cannot be credited.")
        if flt(days) not in (0.5, 1):
            frappe.throw("Choose Half Day or Full Day.")
        if employee_gateway.exists("Holiday Work Request", {"employee": employee, "work_date": day,
                "status": ["in", ["Draft", "Pending Approval", "Approved"]]}):
            frappe.throw("A request already exists for this date. Review the existing request.")
        doc = employee_gateway.get_doc(dict(doctype="Holiday Work Request", employee=employee,
            work_date=day, comp_off_days=flt(days), reason=reason))
        doc.flags.hr_verified_work = True
        doc.insert(ignore_permissions=True)
        doc.submit_for_approval()
        doc.approve(review_notes="HR HRO verified direct marking: " + reason)
        doc.add_comment("Comment", "Comp-off directly marked and approved by HR HRO verification. Attendance punches were not required.")
    else:
        # Read the latest status under a lock: repeated approvals cannot credit twice.
        doc = employee_gateway.get_doc("Holiday Work Request", request, for_update=True)
        if doc.company != company:
            frappe.throw("Request is outside your company.", frappe.PermissionError)
        if action == "approve":
            doc.approve(review_notes=reason)
        else:
            doc.reject(review_notes=reason)
    return dict(name=doc.name, status=doc.status, benefit=doc.benefit_type)

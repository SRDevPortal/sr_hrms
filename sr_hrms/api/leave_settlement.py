import frappe
from frappe.utils import get_first_day, get_last_day, cint
from sr_hrms.api.daily_overview import allowed_company
from sr_hrms.services.attendance.rules import require_company_hr_manager
from sr_hrms.services.leave_settlement import close_month

@frappe.whitelist(methods=["POST"])
def review_month(month, post=0):
    company = allowed_company()
    require_company_hr_manager(company)
    start, end = get_first_day(month), get_last_day(month)
    allocations = frappe.get_all("Leave Allocation HRO", filters={"company": company, "status": "Active",
        "from_date": ["<=", end], "to_date": [">=", start]}, fields=["name", "employee"], order_by="employee asc, name asc")
    rows, errors = [], []
    frappe.db.savepoint("monthly_review")
    for allocation in allocations:
        frappe.db.savepoint("review_employee")
        try:
            name = close_month(allocation.name, month)
            row = frappe.get_doc("Leave Monthly Settlement HRO", name)
            rows.append({key: row.get(key) for key in ["name", "employee", "employee_name", "leave_type", "month", "opening", "earned", "used", "encashed_days", "amount", "carry_forward_days", "expired_days", "closing", "calculation"]})
        except frappe.ValidationError as error:
            frappe.db.rollback(save_point="review_employee")
            errors.append(dict(employee=allocation.employee, message=str(error)))
    if not cint(post) or errors: frappe.db.rollback(save_point="monthly_review")
    return dict(rows=rows, errors=errors, posted=bool(cint(post) and not errors))

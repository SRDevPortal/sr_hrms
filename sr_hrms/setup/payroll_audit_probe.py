"""Rollback-only staging probes; observations, not application fixes."""

import frappe
from frappe.utils import add_days, add_months, get_first_day, get_last_day, today

from sr_hrms.setup.attendance_simulation import _require_staging


def run():
    _require_staging()
    from sr_hrms.sr_hrms.report.payroll_readiness_hro.payroll_readiness_hro import execute
    from sr_hrms.services.payroll import (
        calculate_employee_payroll_detail, get_active_payroll_profile,
        get_active_salary_assignment, validate_monthly_payroll_dates,
    )
    from sr_hrms.tests.shared.factories import (
        create_company, create_company_masters, create_employee,
    )

    original_user = frappe.session.user
    frappe.set_user("Administrator")
    frappe.db.savepoint("payroll_audit_probe")
    try:
        company = create_company("Rollback Payroll Audit")
        employee = create_employee(company, create_company_masters(company))
        start = get_first_day(add_months(today(), -1))
        end = get_last_day(start)
        try:
            missing_assignment_detail = calculate_employee_payroll_detail(
                employee.name, frappe._dict(company=company.name, start_date=start, end_date=end)
            )
        except frappe.ValidationError as exc:
            missing_assignment_detail = str(exc)
        component = frappe.get_doc({
            "doctype": "Salary Component HRO", "company": company.name,
            "component_name": "Audit Basic " + frappe.generate_hash(length=8),
            "component_type": "Earning", "abbr": "AUDITB",
        }).insert(ignore_permissions=True)
        structure = frappe.get_doc({
            "doctype": "Salary Structure HRO", "company": company.name,
            "structure_name": "Audit " + frappe.generate_hash(length=8),
            "earnings": [{"salary_component": component.name, "component_type": "Earning", "amount": 10000}],
        }).insert(ignore_permissions=True)
        assignment = frappe.get_doc({
            "doctype": "Salary Structure Assignment HRO", "employee": employee.name,
            "salary_structure": structure.name, "base_salary": 10000,
            "from_date": start,
        }).insert(ignore_permissions=True)
        # Controlled persisted-status fixture, not testing revision approval itself.
        frappe.db.set_value(assignment.doctype, assignment.name, "status", "Approved")
        _, rows = execute({"company": company.name, "as_on_date": end, "show": "All Employees"})
        row = next(row for row in rows if row.employee == employee.name)
        try:
            missing_profile = dict(get_active_payroll_profile(employee.name, company.name, start, end))
        except frappe.ValidationError as exc:
            missing_profile = str(exc)
        dates = frappe._dict(start_date=add_days(start, 4), end_date=add_days(start, 9),
                             payment_date=end, payroll_type="Regular")
        try:
            validate_monthly_payroll_dates(dates)
            partial_period = "accepted"
        except frappe.ValidationError as exc:
            partial_period = str(exc)
        frappe.get_doc({
            "doctype": "Payroll Entry HRO", "company": company.name,
            "payroll_type": "Regular", "start_date": start, "end_date": end,
        }).insert(ignore_permissions=True)
        try:
            frappe.get_doc({
                "doctype": "Payroll Entry HRO", "company": company.name,
                "payroll_type": "Regular", "start_date": dates.start_date,
                "end_date": dates.end_date,
            }).insert(ignore_permissions=True)
            overlapping_entry = "accepted alongside full-month Draft"
        except frappe.ValidationError as exc:
            overlapping_entry = str(exc)
        return {
            "missing_assignment_detail": missing_assignment_detail,
            "approved_assignment_engine_found": bool(get_active_salary_assignment(employee.name, company.name, start, end)),
            "approved_assignment_report_found": bool(row.has_salary_structure),
            "missing_profile_report_status": row.status,
            "missing_profile_engine_result": missing_profile,
            "regular_partial_period_date_validation": partial_period,
            "overlapping_regular_entry": overlapping_entry,
            "partial_start": str(dates.start_date), "partial_end": str(dates.end_date),
            "fixtures_rolled_back": True,
        }
    finally:
        frappe.db.rollback(save_point="payroll_audit_probe")
        frappe.set_user(original_user)

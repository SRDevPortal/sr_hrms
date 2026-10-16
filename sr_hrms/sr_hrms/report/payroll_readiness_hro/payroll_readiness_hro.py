from __future__ import annotations

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.utils import getdate

from sr_hrms.access.policies import get_payroll_user_company


def execute(filters=None):
    filters = frappe._dict(filters or {})
    company = _allowed_company(filters.get("company"))
    as_on_date = getdate(filters.get("as_on_date"))
    values = {"as_on_date": as_on_date}
    company_condition = ""
    if company:
        company_condition = "and e.company = %(company)s"
        values["company"] = company

    table = 'Employee' if employee_gateway.enabled() else 'Employee HRO'
    name_field = 'employee_name' if employee_gateway.enabled() else 'full_name'
    status_field = 'custom_sr_status' if employee_gateway.enabled() else 'status'
    data = frappe.db.sql(
        f"""
		select
			e.name as employee,
			e.{name_field} as employee_name,
			e.company,
			e.department,
			e.designation,
			case when exists (
				select 1 from `tabSalary Structure Assignment` ssa
				where ssa.employee = e.name and ssa.company = e.company
				and ssa.status in ('Active', 'Approved')
				and ssa.from_date <= %(as_on_date)s
				and (ssa.to_date is null or ssa.to_date >= %(as_on_date)s)
			) then 1 else 0 end as has_salary_structure,
			case when exists (
				select 1 from `tabEmployee Payroll Profile` epp
				where epp.employee = e.name and epp.company = e.company and epp.status = 'Active'
				and epp.effective_from <= %(as_on_date)s
				and (epp.effective_to is null or epp.effective_to >= %(as_on_date)s)
			) then 1 else 0 end as has_payroll_profile
		from `tab{table}` e
		where e.{status_field} in ('Active', 'On Leave') {company_condition}
		order by e.{name_field} asc
		""",
        values=values,
        as_dict=True,
    )

    for row in data:
        missing = []
        if not row.has_salary_structure:
            missing.append(_("Salary Structure Assignment"))
        if not row.has_payroll_profile:
            missing.append(_("Payroll Profile"))
        row.status = _("Ready") if not missing else _("Not Ready")
        row.missing_setup = ", ".join(missing)

    if filters.get("show") != "All Employees":
        data = [row for row in data if row.status == _("Not Ready")]
    return get_columns(), data


def _allowed_company(requested_company):
    from sr_hrms.single_company import resolve_company
    requested_company = resolve_company(requested_company)
    if frappe.session.user == "Administrator":
        return requested_company

    allowed_roles = {"HR Manager HRO", "HR User HRO", "Accounts Manager HRO", "Accounts User HRO"}
    if not allowed_roles.intersection(effective_roles()):
        frappe.throw(_("You are not permitted to view this report."), frappe.PermissionError)

    company = get_payroll_user_company()
    if not company:
        frappe.throw(_("Assign exactly one Company User Permission before opening this report."))
    if requested_company and requested_company != company:
        frappe.throw(
            _("You can only view payroll readiness for {0}.").format(company), frappe.PermissionError
        )
    return company


def get_columns():
    return [
        {
            "label": _("Employee HRO"),
            "fieldname": "employee",
            "fieldtype": "Link",
            "options": "Employee",
            "width": 130,
        },
        {"label": _("Employee HRO Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 180},
        {
            "label": _("Company"),
            "fieldname": "company",
            "fieldtype": "Link",
            "options": "Company",
            "width": 150,
        },
        {
            "label": _("Department"),
            "fieldname": "department",
            "fieldtype": "Link",
            "options": "Department",
            "width": 130,
        },
        {
            "label": _("Designation"),
            "fieldname": "designation",
            "fieldtype": "Link",
            "options": "Designation",
            "width": 130,
        },
        {
            "label": _("Salary Structure"),
            "fieldname": "has_salary_structure",
            "fieldtype": "Check",
            "width": 115,
        },
        {
            "label": _("Payroll Profile"),
            "fieldname": "has_payroll_profile",
            "fieldtype": "Check",
            "width": 110,
        },
        {"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
        {"label": _("Missing Setup"), "fieldname": "missing_setup", "fieldtype": "Data", "width": 240},
    ]

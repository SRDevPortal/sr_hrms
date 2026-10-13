from __future__ import annotations

import frappe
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

    data = frappe.db.sql(
        f"""
		select
			e.name as employee,
			e.full_name as employee_name,
			e.company,
			e.department,
			e.designation,
			case when exists (
				select 1 from `tabSalary Structure Assignment HRO` ssa
				where ssa.employee = e.name and ssa.company = e.company
				and ssa.status in ('Active', 'Approved')
				and ssa.from_date <= %(as_on_date)s
				and (ssa.to_date is null or ssa.to_date >= %(as_on_date)s)
			) then 1 else 0 end as has_salary_structure,
			case when exists (
				select 1 from `tabEmployee Payroll Profile HRO` epp
				where epp.employee = e.name and epp.company = e.company and epp.status = 'Active'
				and epp.effective_from <= %(as_on_date)s
				and (epp.effective_to is null or epp.effective_to >= %(as_on_date)s)
			) then 1 else 0 end as has_payroll_profile
		from `tabEmployee HRO` e
		where e.status in ('Active', 'On Leave') {company_condition}
		order by e.full_name asc
		""",
        values=values,
        as_dict=True,
    )

    for row in data:
        missing = []
        if not row.has_salary_structure:
            missing.append(_("Salary Structure Assignment HRO"))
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
        frappe.throw(_("Assign exactly one Company HRO User Permission before opening this report."))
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
            "options": "Employee HRO",
            "width": 130,
        },
        {"label": _("Employee HRO Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 180},
        {
            "label": _("Company HRO"),
            "fieldname": "company",
            "fieldtype": "Link",
            "options": "Company HRO",
            "width": 150,
        },
        {
            "label": _("Department HRO"),
            "fieldname": "department",
            "fieldtype": "Link",
            "options": "Department HRO",
            "width": 130,
        },
        {
            "label": _("Designation HRO"),
            "fieldname": "designation",
            "fieldtype": "Link",
            "options": "Designation HRO",
            "width": 130,
        },
        {
            "label": _("Salary Structure HRO"),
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

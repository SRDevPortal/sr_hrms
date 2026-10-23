from __future__ import annotations

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.utils import getdate

from sr_hrms.access.policies import get_user_company


def execute(filters=None):
    filters = frappe._dict(filters or {})
    company = _allowed_company(filters.get("company"))
    as_on_date = getdate(filters.get("as_on_date"))

    query_filters = {
        "status": "Active",
        "from_date": ["<=", as_on_date],
        "to_date": [">=", as_on_date],
    }
    if company:
        query_filters["company"] = company
    if filters.get("employee"):
        query_filters["employee"] = filters.employee
    if filters.get("leave_type"):
        query_filters["leave_type"] = filters.leave_type

    data = employee_gateway.get_all(
        "Leave Allocation",
        filters=query_filters,
        fields=[
            "employee",
            "employee_name",
            "company",
            "leave_type",
            "total_allocated_leaves",
            "used_leaves",
            "expired_leaves",
            "balance_leaves",
            "from_date",
            "to_date",
        ],
        order_by="employee_name asc, leave_type asc",
    )
    titles = {row.name: row.leave_type_name for row in employee_gateway.get_all('Leave Type',
        filters={'name': ['in', list({row.leave_type for row in data})]}, fields=['name', 'leave_type_name'])} if data else {}
    for row in data:
        row.leave_type_name = titles.get(row.leave_type, row.leave_type)
    return get_columns(), data


def _allowed_company(requested_company):
    from sr_hrms.single_company import resolve_company
    requested_company = resolve_company(requested_company)
    if frappe.session.user == "Administrator":
        return requested_company

    if not {"HR Manager HRO", "HR User HRO"}.intersection(effective_roles()):
        frappe.throw(_("You are not permitted to view this report."), frappe.PermissionError)

    company = get_user_company()
    if not company:
        frappe.throw(_("Assign exactly one Company User Permission before opening this report."))
    if requested_company and requested_company != company:
        frappe.throw(_("You can only view leave balances for {0}.").format(company), frappe.PermissionError)
    return company


def get_columns():
    return [
        {
            "label": _("Employee"),
            "fieldname": "employee",
            "fieldtype": "Link",
            "options": "Employee",
            "width": 130,
        },
        {"label": _("Employee Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 180},
        {
            "label": _("Company"),
            "fieldname": "company",
            "fieldtype": "Link",
            "options": "Company",
            "width": 150,
        },
        {
            "label": _("Leave Type ID"),
            "fieldname": "leave_type",
            "fieldtype": "Link",
            "options": "Leave Type",
            "width": 150,
            "hidden": 1,
        },
        {"label": _("Leave Type"), "fieldname": "leave_type_name", "fieldtype": "Data", "width": 170},
        {
            "label": _("Allocated"),
            "fieldname": "total_allocated_leaves",
            "fieldtype": "Float",
            "precision": 2,
            "width": 95,
        },
        {"label": _("Used"), "fieldname": "used_leaves", "fieldtype": "Float", "precision": 2, "width": 80},
        {
            "label": _("Expired"),
            "fieldname": "expired_leaves",
            "fieldtype": "Float",
            "precision": 2,
            "width": 85,
        },
        {
            "label": _("Balance"),
            "fieldname": "balance_leaves",
            "fieldtype": "Float",
            "precision": 2,
            "width": 90,
        },
        {"label": _("From Date"), "fieldname": "from_date", "fieldtype": "Date", "width": 100},
        {"label": _("To Date"), "fieldname": "to_date", "fieldtype": "Date", "width": 100},
    ]

from __future__ import annotations

import frappe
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

    data = frappe.get_all(
        "Leave Allocation HRO",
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
        frappe.throw(_("Assign exactly one Company HRO User Permission before opening this report."))
    if requested_company and requested_company != company:
        frappe.throw(_("You can only view leave balances for {0}.").format(company), frappe.PermissionError)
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
            "label": _("Leave Type HRO"),
            "fieldname": "leave_type",
            "fieldtype": "Link",
            "options": "Leave Type HRO",
            "width": 150,
        },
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

from __future__ import annotations

from datetime import date

from contextvars import ContextVar

_period_processing_context = ContextVar("attendance_period_processing", default=None)

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import effective_roles
from frappe import _
from frappe.utils import getdate


def clean_label(value):
    return " ".join((value or "").split())


def set_employee_details(doc, reference_date=None):
    if not doc.employee:
        return None
    employee = employee_gateway.get_value(
        "Employee HRO",
        doc.employee,
        ["full_name", "company", "status", "current_company_joining_date", "last_working_date"],
        as_dict=True,
    )
    if not employee:
        frappe.throw(_("Employee HRO {0} does not exist.").format(doc.employee))
    company = (
        get_employee_company_on_date(doc.employee, reference_date) if reference_date else employee.company
    )
    if doc.company and doc.company != company:
        frappe.throw(_("Employee HRO must belong to company {0}.").format(doc.company))
    doc.company = company
    if doc.meta.has_field("employee_name"):
        doc.employee_name = employee.full_name
    return employee


def validate_company_link(doc, fieldname, doctype):
    value = doc.get(fieldname)
    if not value:
        return
    company = employee_gateway.get_value(doctype, value, "company")
    if not company or company != doc.company:
        frappe.throw(_("{0} must belong to company {1}.").format(doc.meta.get_label(fieldname), doc.company))


def validate_company_immutable(doc):
    old_doc = doc.get_doc_before_save()
    if old_doc and old_doc.company != doc.company:
        frappe.throw(_("Company cannot be changed after this record is created."))


def validate_employee_immutable(doc):
    old_doc = doc.get_doc_before_save()
    if old_doc and old_doc.employee != doc.employee:
        frappe.throw(_("Employee HRO cannot be changed after this record is created."))


def validate_date_range(from_date, to_date, from_label="From Date", to_label="To Date"):
    if from_date and to_date and getdate(from_date) > getdate(to_date):
        frappe.throw(_("{0} cannot be after {1}.").format(from_label, to_label))


def validate_no_assignment_overlap(doc, active_status="Active"):
    if doc.status != active_status:
        return
    proposed_start = getdate(doc.from_date)
    proposed_end = getdate(doc.to_date) if doc.to_date else date.max
    rows = employee_gateway.get_all(
        doc.doctype,
        filters={
            "employee": doc.employee,
            "status": active_status,
            "name": ["!=", doc.name or ""],
            **({"docstatus": ["!=", 2]} if doc.doctype == "Shift Assignment" else {}),
        },
        fields=["name", "from_date", "to_date"],
        limit_page_length=0,
    )
    for row in rows:
        existing_start = getdate(row.from_date)
        existing_end = getdate(row.to_date) if row.to_date else date.max
        if proposed_start <= existing_end and existing_start <= proposed_end:
            frappe.throw(
                _("This assignment overlaps with {0}.").format(
                    frappe.utils.get_link_to_form(doc.doctype, row.name)
                )
            )


def validate_attendance_date(employee, attendance_date):
    if not employee or not attendance_date:
        return
    value = employee_gateway.get_value(
        "Employee HRO",
        employee,
        ["original_joining_date", "current_company_joining_date", "last_working_date"],
        as_dict=True,
    )
    joining_date = value.original_joining_date or value.current_company_joining_date
    if joining_date and getdate(attendance_date) < getdate(joining_date):
        frappe.throw(_("Attendance date cannot be before the employee's joining date."))
    if value.last_working_date and getdate(attendance_date) > getdate(value.last_working_date):
        frappe.throw(_("Attendance date cannot be after the employee's last working date."))


def ensure_period_is_open(company, attendance_date, to_date=None, employee=None):
    if not company or not attendance_date:
        return
    periods = employee_gateway.get_all('Attendance Period', filters={
        'company': company, 'from_date': ['<=', getdate(to_date or attendance_date)],
        'to_date': ['>=', getdate(attendance_date)],
    }, fields=['name', 'status', 'close_requested'])
    for period in periods:
        from sr_hrms.services.attendance.period_scope import applies
        if not applies(period.name, employee):
            continue
        if period.status == 'Closed':
            frappe.throw(_('Attendance period {0} is closed.').format(period.name))
        if (period.status == 'Processing' and period.close_requested
                and _period_processing_context.get() != period.name):
            frappe.throw(_('Attendance period {0} is being closed. Wait for completion before making corrections.').format(period.name))


def validate_private_file(file_url, label="Supporting Document"):
    if not file_url:
        return
    if str(file_url).startswith("/private/files/"):
        return
    is_private = employee_gateway.get_value("File", {"file_url": file_url}, "is_private")
    if not is_private:
        frappe.throw(_("{0} must be uploaded as a private file.").format(label))


def require_company_hr_manager(company):
    user = frappe.session.user
    if user == "Administrator":
        return
    from sr_hrms.access.policies import get_user_company

    if "HR Manager HRO" not in effective_roles(user) or get_user_company(user) != company:
        frappe.throw(
            _("Only an HR Manager HRO for this company can perform this action."),
            frappe.PermissionError,
        )


def employee_for_user(user=None):
    user = user or frappe.session.user
    return employee_gateway.get_value("Employee HRO", {"user_id": user}, "name")


@frappe.whitelist()
def get_employee_request_defaults():
    employee = employee_for_user()
    if not employee:
        return {}
    return employee_gateway.get_value(
        "Employee HRO",
        employee,
        ["name as employee", "full_name as employee_name", "company"],
        as_dict=True,
    )


def is_employee_self_service(user=None):
    user = user or frappe.session.user
    if user == "Administrator" or not employee_for_user(user):
        return False
    roles = set(effective_roles(user))
    return "Employee HRO" in roles and not roles.intersection({"HR Manager HRO", "HR User HRO"})


def can_submit_employee_request(employee):
    user = frappe.session.user
    if user == "Administrator":
        return True
    if "HR Manager HRO" in effective_roles(user):
        from sr_hrms.access.policies import get_user_company

        return get_user_company(user) == employee_gateway.get_value("Employee HRO", employee, "company")
    return employee_for_user(user) == employee


def get_employee_company_on_date(employee, reference_date):
    """Resolve the employee's company using current assignment and immutable history."""
    if not employee or not reference_date:
        return None
    reference_date = getdate(reference_date)
    current = employee_gateway.get_value(
        "Employee HRO",
        employee,
        ["company", "current_company_joining_date", "original_joining_date", "last_working_date"],
        as_dict=True,
    )
    if not current:
        return None
    if current.last_working_date and reference_date > getdate(current.last_working_date):
        return None
    current_start = current.current_company_joining_date or current.original_joining_date
    if not current_start or reference_date >= getdate(current_start):
        return current.company
    history = employee_gateway.get_all(
        "Employee Company History HRO",
        filters={
            "parent": employee,
            "from_date": ["<=", reference_date],
            "to_date": [">=", reference_date],
        },
        fields=["company"],
        order_by="from_date desc",
        limit_page_length=1,
    )
    return history[0].company if history else None


def request_fields_changed(doc, fieldnames):
    """Compare browser JSON with stored values without weakening field locks."""
    previous = doc.get_doc_before_save()
    if not previous:
        return False
    for fieldname in fieldnames:
        old, current = previous.get(fieldname), doc.get(fieldname)
        # has_value_changed normalizes dates/datetimes, but getdate(None)
        # means today: do not let clearing a date compare equal to today.
        if old is None or current is None:
            if old != current:
                return True
        elif doc.has_value_changed(fieldname):
            return True
    return False

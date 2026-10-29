"""Permission-aware employee lookup for HR workflow dialogs."""
import frappe
from frappe.utils import cint

from sr_hrms.single_company import company


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search(doctype, txt, searchfield, start, page_len, filters=None):
    if frappe.session.user == 'Guest':
        frappe.throw('Sign in to search employees.', frappe.PermissionError)
    configured = company()
    if not configured:
        return []
    requested = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
    if requested.get('company') and requested['company'] != configured:
        frappe.throw('Employee is outside this company.', frappe.PermissionError)
    scope = {'company': configured, 'docstatus': ['<', 2]}
    if cint(requested.get('active_only')):
        scope['status'] = 'Active'
        scope['custom_sr_status'] = ['not in', ['Pending', 'Pending Onboarding', 'Inactive']]
    # get_list applies role/user permissions and the Employee company/self query.
    # Never use get_all here: this lookup is also used by employee self-service.
    rows = frappe.get_list('Employee', filters=scope,
        or_filters={field: ['like', '%' + str(txt or '') + '%']
                    for field in ('name', 'employee_name', 'employee_number')},
        fields=['name', 'employee_name', 'employee_number', 'custom_sr_status', 'status'],
        order_by='employee_name asc, name asc', start=max(0, cint(start)),
        page_length=max(1, min(50, cint(page_len) or 20)))
    return [(row.name, row.employee_name, row.employee_number or '',
             row.custom_sr_status or row.status) for row in rows]

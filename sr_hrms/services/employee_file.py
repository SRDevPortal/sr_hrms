"""Read-only HR archive, linked by employee identity rather than email or name."""
import json
from urllib.parse import quote

import frappe
from sr_hrms.single_company import company
from sr_hrms.services.assets import require_hr


# Explicit allowlist: callers cannot query arbitrary doctypes or fields.
SOURCES = (
    ('Joining', 'Joining Application', 'employee', 'joining', 'application'),
    ('Letters', 'Employee Appointment Letter', 'employee', 'appointment-letters', 'letter'),
    ('Warnings & PIP', 'Employee Performance Case', 'employee', 'warnings-pip', 'case'),
    ('Exit & clearance', 'HR Clearance Case', 'employee', 'exit-clearance', 'case'),
    ('Loans & transfers', 'HR Employee Request', 'employee', 'employee-requests', 'request'),
    ('Employment', 'Employee Transfer', 'employee', None, None),
    ('Employment', 'Employee Profile Change Request', 'employee', None, None),
    ('Payroll', 'Salary Slip', 'employee', None, None),
    ('Payroll', 'Salary Structure Assignment', 'employee', None, None),
    ('Exit & clearance', 'Employee Separation', 'employee', None, None),
)


def record_url(doctype, name, route=None, parameter=None):
    if route:
        return '/app/' + route + '?' + parameter + '=' + quote(name, safe='')
    return '/app/' + frappe.scrub(doctype).replace('_', '-') + '/' + quote(name, safe='')


def historical_assignments(details, employee):
    """Do not attach another employee's history when an asset is reassigned."""
    data = json.loads(details or '{}')
    return [row for row in data.get('assignments', []) if row.get('employee') == employee]


@frappe.whitelist()
def get_file(employee):
    require_hr()
    emp = frappe.get_doc('Employee', employee)
    if emp.company != company():
        frappe.throw('Employee access denied.', frappe.PermissionError)
    emp.check_permission('read')
    records, unavailable = [], []
    for section, dt, link, route, parameter in SOURCES:
        if not frappe.db.exists('DocType', dt):
            unavailable.append(dt)
            continue
        meta = frappe.get_meta(dt)
        if not meta.has_field(link) or not frappe.has_permission(dt, 'read'):
            unavailable.append(dt)
            continue
        fields = ['name', 'modified', 'creation', 'docstatus']
        fields += [key for key in ('status', 'title', 'kind', 'letter_kind', 'start_date', 'end_date') if meta.has_field(key)]
        filters = {link: emp.name}
        if meta.has_field('company'):
            filters['company'] = emp.company
        for row in frappe.get_list(dt, filters=filters, fields=fields, limit_page_length=0, order_by='modified desc'):
            records.append(dict(section=section, doctype=dt, name=row.name,
                title=row.get('title') or row.get('letter_kind') or row.get('kind') or dt,
                status=row.get('status') or {0: 'Draft', 1: 'Submitted', 2: 'Cancelled'}.get(row.docstatus, ''),
                modified=row.modified, creation=row.creation,
                url=record_url(dt, row.name, route, parameter)))
    # Returned equipment no longer has Employee set; its custody archive does.
    if frappe.db.exists('DocType', 'HR Asset Record') and frappe.has_permission('HR Asset Record', 'read'):
        for row in frappe.get_list('HR Asset Record', filters={'company': emp.company},
                fields=['name', 'title', 'employee', 'status', 'details', 'creation', 'modified'], limit_page_length=0):
            history = historical_assignments(row.details, emp.name)
            if row.employee == emp.name or history:
                records.append(dict(section='Assets', doctype='HR Asset Record', name=row.name,
                    title=row.title, status=row.status if row.employee == emp.name else 'Returned / historical',
                    modified=row.modified, creation=row.creation,
                    url=record_url('HR Asset Record', row.name, 'asset-management', 'asset'), historical_assignments=len(history)))
    records.sort(key=lambda row: str(row['modified']), reverse=True)
    return dict(employee=dict(name=emp.name, employee_name=emp.employee_name,
        status=emp.get('custom_sr_status') or emp.status, company=emp.company,
        date_of_joining=emp.date_of_joining, relieving_date=emp.get('relieving_date')),
        records=records, unavailable=unavailable)


def protect_employee_archive(doc, method=None):
    """Keep the stable parent of historical HR documents, including returned assets."""
    for _, dt, link, _, _ in SOURCES:
        if frappe.db.exists('DocType', dt) and frappe.get_meta(dt).has_field(link) and frappe.db.exists(dt, {link: doc.name}):
            frappe.throw('This employee has HR history. Mark the employee Exited instead of deleting the record.')
    if frappe.db.exists('DocType', 'HR Asset Record'):
        for row in frappe.get_all('HR Asset Record', filters={'company': doc.company}, fields=['employee', 'details']):
            if row.employee == doc.name or historical_assignments(row.details, doc.name):
                frappe.throw('This employee has asset custody history and cannot be deleted. Use Exited status.')

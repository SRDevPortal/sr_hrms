"""Apply issued appointment terms to the existing employee, never create one."""
import frappe
from frappe.utils import getdate, now

FIELDS = {'designation': 'designation', 'department': 'department',
          'employment_type': 'employment_type', 'work_location': 'branch',
          'joining_date': 'date_of_joining'}
MASTERS = {'designation': ('Designation', 'designation_name'),
           'department': ('Department', 'department_name'),
           'employment_type': ('Employment Type', 'employee_type_name'),
           'work_location': ('Branch', 'branch')}


def snapshot(employee):
    return {field: str(employee.get(field) or '') for field in FIELDS.values()}


def apply(doc, details):
    if details['template_snapshot'].get('letter_kind', 'Appointment Letter') != 'Appointment Letter':
        return  # An offer/letter of intent does not establish employment terms.
    employee = frappe.get_doc('Employee', doc.employee, for_update=True)
    if employee.company != doc.company:
        frappe.throw('Employee is outside this company.', frappe.PermissionError)
    baseline = details.get('employee_profile_baseline')
    if baseline is None:
        frappe.throw('Return this letter to draft, save its details and review again before issuing.')
    updates = {}
    for key, field in FIELDS.items():
        value = details['values'].get(key)
        if not value:
            continue  # Blank optional letter terms never erase profile data.
        if key == 'joining_date':
            value = str(getdate(value))
        else:
            doctype, label = MASTERS[key]
            filters = {'company': doc.company}
            if key == 'department':
                filters['is_group'] = 0
            matches = frappe.get_all(doctype, filters=filters,
                or_filters={'name': value, label: value}, pluck='name', limit_page_length=2)
            if len(matches) != 1:
                frappe.throw('Choose one configured company '+key.replace('_', ' ')+
                    ' in the draft before issuing. Missing or ambiguous masters cannot update Employee.')
            value = matches[0]
        current = str(employee.get(field) or '')
        if current == value:
            continue
        if current != baseline.get(field, ''):
            frappe.throw('Employee '+key.replace('_', ' ')+' changed after this draft. '
                'Return to draft, review and save before issuing.')
        updates[field] = value
    if updates:
        before = {field: str(employee.get(field) or '') for field in updates}
        employee.update(updates)
        employee.save(ignore_permissions=True)  # Caller is the authorized HR signatory.
        employee.add_comment('Info', 'Employment details updated from issued appointment letter '+doc.name)
        details['employee_profile_sync'] = dict(employee=employee.name, before=before,
            after=updates, by=frappe.session.user, at=now())

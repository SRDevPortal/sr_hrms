"""One-time, Bharat-only configuration requested for Sales and Doctor joining."""
import json
import frappe
from sr_hrms.single_company import company
from sr_hrms.services.joining_schema import BHARAT_REQUIRED, bharat_requirements


def install():
    if company() != 'Bharat Homeopathy Private Limited':
        return
    marker = 'sr_hrms.bharat_sales_doctor_joining_v1'
    if frappe.db.exists('Patch Log', {'patch': marker}):
        return
    from sr_hrms.services.joining import WRITE
    flag = WRITE.set(True)
    try:
        for role in ('Sales', 'Doctor'):
            title = 'Bharat - ' + role + ' Joining'
            if frappe.db.exists('Joining Checklist Template', title):
                doc = frappe.get_doc('Joining Checklist Template', title)
                # Only finish the exact disabled checklists prepared for this rollout.
                matching = json.loads(doc.requirements or '[]') == bharat_requirements(role == 'Doctor')
                if matching and doc.enabled and json.loads(doc.get('required_candidate_fields') or '[]') == list(BHARAT_REQUIRED):
                    continue
                if doc.enabled or not matching:
                    frappe.throw('Review existing ' + title + ' before applying the Bharat joining setup.')
            else:
                doc = frappe.new_doc('Joining Checklist Template')
                doc.title = title
            doc.requirements = json.dumps(bharat_requirements(role == 'Doctor'))
            doc.required_candidate_fields = json.dumps(BHARAT_REQUIRED)
            doc.enabled = 1
            doc.save(ignore_permissions=True)
        frappe.get_doc({'doctype':'Patch Log', 'patch':marker}).insert(ignore_permissions=True)
    finally:
        WRITE.reset(flag)

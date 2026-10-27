"""Upgrade document defaults once, preserving evidence and approved snapshots."""
import json
import frappe
from sr_hrms.services.joining_schema import starter_requirements


def execute():
    from sr_hrms.services import joining as j
    marker = 'sr_hrms.joining_documents_v2'
    if frappe.db.exists('Patch Log', {'patch': marker}):
        return
    additions = [r for r in starter_requirements() if r['code'] in {
        'relative_aadhaar_front', 'relative_aadhaar_back', 'doctor_internship',
        'doctor_registration', 'bams_marksheets', 'bhms_marksheets'}]
    token = j.WRITE.set(True)
    try:
        for name in frappe.get_all('Joining Checklist Template', pluck='name'):
            doc = frappe.get_doc('Joining Checklist Template', name)
            rows = [r for r in j.parse(doc.requirements, []) if r['code'] != 'physical_photos']
            codes = {r['code'] for r in rows}
            rows.extend(dict(r) for r in additions if r['code'] not in codes)
            for row in rows:
                if row['code'] == 'photo':
                    row['label'] = 'One passport-size colour photograph'
            doc.requirements = json.dumps(rows)
            doc.save(ignore_permissions=True)
        for name in frappe.get_all(j.APP, filters={'status': ['in',
                ['Draft', 'Changes Requested', 'Submitted', 'Resubmitted', 'Under Review']]}, pluck='name'):
            doc = frappe.get_doc(j.APP, name, for_update=True)
            rows = j.parse(doc.documents, [])
            codes = {r['code'] for r in rows}
            for row in additions:
                if row['applies'] == 'All' and row['code'] not in codes:
                    rows.append(dict(row, status='Missing', reason='', versions=[]))
            for row in rows:
                if row['code'] == 'photo':
                    row['label'] = 'One passport-size colour photograph'
                if row['code'] == 'physical_photos':
                    row['required'] = 0  # Preserve historical receipt data; hide from both UIs.
            doc.documents = json.dumps(rows)
            j.save(doc, 'Joining document requirements updated',
                   'Added family member Aadhaar front/back; one uploaded passport photo replaces physical photo collection.')
        frappe.get_doc({'doctype': 'Patch Log', 'patch': marker}).insert(ignore_permissions=True)
    finally:
        j.WRITE.reset(token)


def use_doctor_templates():
    from sr_hrms.services import joining as j
    marker = 'sr_hrms.doctor_documents_use_templates'
    if frappe.db.exists('Patch Log', {'patch': marker}):
        return
    codes = {'doctor_internship', 'doctor_registration', 'bams_marksheets', 'bhms_marksheets'}
    token = j.WRITE.set(True)
    try:
        for name in frappe.get_all('Joining Checklist Template', pluck='name'):
            doc = frappe.get_doc('Joining Checklist Template', name)
            rows = j.parse(doc.requirements, [])
            updated = [r for r in rows if not (r['code'] in codes and r.get('applies') in ('Doctor', 'BAMS', 'BHMS'))]
            if updated != rows:
                doc.requirements = json.dumps(updated)
                doc.save(ignore_permissions=True)
        frappe.get_doc({'doctype':'Patch Log','patch':marker}).insert(ignore_permissions=True)
    finally:
        j.WRITE.reset(token)

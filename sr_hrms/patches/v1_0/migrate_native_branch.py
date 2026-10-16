"""Consolidate work locations into ERPNext Branch, retaining existing IDs."""
import frappe


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    old, new = 'Work Location HRO', 'Branch'
    if not frappe.db.exists('DocType', old):
        return
    rows = frappe.get_all(old, fields=['*'])
    # Prototype locations were never used; fail rather than discard populated data.
    if frappe.db.exists('DocType', 'SR Work Location') and frappe.db.count('SR Work Location'):
        frappe.throw('Map the prototype Work Location records to Branch before migration.')
    for row in rows:
        if frappe.db.exists(new, row.name) or frappe.db.exists(new, {'branch':row.location_name}):
            frappe.throw('Review the existing Branch before merging: ' + row.location_name)
        if row.company != frappe.conf.sr_hrms_company:
            frappe.throw('Unmapped work location company.')
    install()
    for row in rows:
        values = {f['fieldname']:row.get('location_name' if f['fieldname']=='branch' else f['fieldname'])
                  for f in contract(new)['fields'] if f['fieldtype'] not in {'Section Break','Column Break'}}
        doc = frappe.get_doc(dict(values, doctype=new)).insert(set_name=row.name, ignore_permissions=True)
        if doc.branch != row.location_name:
            frappe.throw('Native Branch naming changed the location label.')
        frappe.db.set_value(new, doc.name, {k:row[k] for k in ('creation','modified','owner','modified_by')}, update_modified=False)
    _retarget(old,new)
    _retarget('SR Work Location',new)
    # Retire the empty prototype Employee field now that native branch is used.
    field = frappe.db.get_value('Custom Field', {'dt':'Employee','fieldname':'custom_sr_work_location'})
    if field:
        for row in frappe.get_all('Employee', filters={'custom_sr_work_location':['is','set']}, fields=['name','branch','custom_sr_work_location']):
            if row.branch and row.branch != row.custom_sr_work_location:
                frappe.throw('Conflicting Employee Branch requires review: ' + row.name)
            frappe.db.set_value('Employee',row.name,'branch',row.custom_sr_work_location,update_modified=False)
        frappe.db.delete('Property Setter',{'doc_type':'Employee','field_name':'custom_sr_work_location'})
        frappe.delete_doc('Custom Field',field,ignore_permissions=True)
    for name in (old,'SR Work Location'):
        if frappe.db.exists('DocType',name):
            frappe.db.delete('Property Setter',{'doc_type':name})
            frappe.delete_doc('DocType',name,force=True,ignore_permissions=True)
    frappe.clear_cache()

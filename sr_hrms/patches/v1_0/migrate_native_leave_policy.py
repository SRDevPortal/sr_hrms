"""Preserve entitlement policies and child-row IDs in standard HRMS models."""
import frappe


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    old,new = 'Leave Policy HRO','Leave Policy'
    old_child,child = 'Leave Policy Detail HRO','Leave Policy Detail'
    if not frappe.db.exists('DocType',old):return
    rows = frappe.get_all(old, fields=['*'])
    children = frappe.get_all(old_child, fields=['*'], order_by='idx')
    for dt,values in ((new,rows),(child,children)):
        for row in values:
            if frappe.db.exists(dt,row.name):frappe.throw('Existing native policy identity: '+row.name)
    install(doctypes=(child,new))
    before = frappe.db.count(new)
    before_children = frappe.db.count(child)
    for row in rows:
        values = {f['fieldname']:row.get(f['fieldname']) for f in contract(new)['fields']
                  if f['fieldtype'] not in {'Section Break','Column Break','Table'}}
        details=[]
        for source in children:
            if source.parent==row.name:
                details.append({k:v for k,v in source.items() if k not in {'doctype','parent','parenttype','parentfield'}})
        values['leave_policy_details']=details
        doc=frappe.get_doc(dict(values,doctype=new))
        doc.insert(set_name=row.name,ignore_permissions=True)
        frappe.db.set_value(new,doc.name,{key:row[key] for key in ('creation','modified','owner','modified_by')},update_modified=False)
    if frappe.db.count(new)!=before+len(rows) or frappe.db.count(child)!=before_children+len(children):
        frappe.throw('Policy or entitlement row count mismatch.')
    _retarget(old,new)
    _retarget(old_child,child)
    for dt in (old,old_child):
        frappe.db.delete('Property Setter',{'doc_type':dt})
        frappe.delete_doc('DocType',dt,force=True,ignore_permissions=True)
    frappe.clear_cache()

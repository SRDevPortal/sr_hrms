"""Preserve effective shift dates in native, submitted Shift Assignments."""
import frappe


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    old, new = 'Shift Assignment HRO', 'Shift Assignment'
    if not frappe.db.exists('DocType', old):
        return
    rows = frappe.get_all(old, fields=['*'], order_by='from_date')
    for row in rows:
        if frappe.db.exists(new, row.name):
            frappe.throw('Review existing native shift assignment: ' + row.name)
        if not frappe.db.exists('Employee', row.employee) or not frappe.db.exists('Shift Type', row.shift_type):
            frappe.throw('Unmapped shift assignment: ' + row.name)
    install(doctypes=(new,))
    before = frappe.db.count(new)
    for row in rows:
        values = {field['fieldname']:row.get(field['fieldname']) for field in contract(new)['fields']
                  if field['fieldtype'] not in {'Section Break','Column Break'}}
        # Historical assignments can legitimately refer to an employee who has
        # since left. Preserve history without replaying active-employee checks.
        doc = frappe.get_doc(dict(values, doctype=new, name=row.name,
            start_date=row.from_date, end_date=row.to_date, docstatus=1, custom_sr_managed=1))
        for key in ('creation','modified','owner','modified_by'):doc.set(key,row[key])
        doc.db_insert()
    if frappe.db.count(new) != before + len(rows):
        frappe.throw('Shift assignment count mismatch.')
    _retarget(old,new)
    frappe.db.delete('Property Setter',{'doc_type':old})
    frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
    frappe.clear_cache()

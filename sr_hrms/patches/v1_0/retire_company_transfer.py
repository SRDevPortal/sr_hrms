"""Retire the unused multi-company transfer schema on the single-company app."""
import frappe


def execute():
    old = 'Employee Company Transfer HRO'
    if not frappe.db.exists('DocType', old):return
    if not frappe.conf.get('sr_hrms_company'):
        frappe.throw('Configure the single company before retiring transfers.')
    if frappe.db.count(old):
        frappe.throw('Historical company transfers require an explicit record mapping before retirement.')
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    _retarget(old, 'Employee Transfer')
    frappe.db.delete('Property Setter', {'doc_type':old})
    frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
    frappe.clear_cache()

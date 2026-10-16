"""Keep distinct scheduling/payroll concepts without HRO schema names.

Work Schedule describes paid working days, hours and per-day shift overrides;
native Shift Schedule generates recurring assignments for one shift. Payroll
Cycle is the app's closable monthly batch window; native Payroll Period is the
tax/benefit period. These concepts must not overwrite their native counterparts.
"""
import frappe

RENAMES = (
    ('Work Schedule HRO', 'Work Schedule'),
    ('Work Schedule Assignment HRO', 'Work Schedule Assignment'),
    ('Payroll Period HRO', 'Payroll Cycle'),
)


def execute():
    for old,new in RENAMES:
        if frappe.db.exists('DocType',old) and (
            frappe.db.exists('DocType',new) or frappe.db.table_exists(new)
        ):
            frappe.throw('Resolve existing migration target: ' + new)
    developer, in_patch = frappe.conf.developer_mode, frappe.flags.in_patch
    frappe.conf.developer_mode, frappe.flags.in_patch = 0, True
    try:
        for old,new in RENAMES:
            if not frappe.db.exists('DocType',old):continue
            before = frappe.db.count(old)
            frappe.rename_doc('DocType',old,new,force=True,show_alert=False,rebuild_search=False)
            frappe.clear_cache()
            if frappe.db.count(new)!=before:frappe.throw('Record count changed: '+old)
    finally:
        frappe.conf.developer_mode, frappe.flags.in_patch = developer, in_patch

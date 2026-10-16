"""Retain application-specific policy configuration without HRO model names.

These models contain policy versions, per-employee statutory settings or custom
UI configuration that have no equivalent controller in the installed HRMS.
Payroll/leave transactions are deliberately not renamed as substitutes for
their native counterparts.
"""
import frappe

RENAMES = tuple((name + " HRO", name) for name in (
    "Absence Category", "Absence Settings", "HR Email Settings", "HR Policy Settings",
    "Company Payroll Settings", "Employee Payroll Profile", "Employee Profile Change Request",
    "Leave Monthly Settlement", "Payroll Rule Parameter", "Payroll Rule Slab",
    "Payroll Rule", "Salary Assignment Override",
))


def execute():
    for old, new in RENAMES:
        if frappe.db.exists("DocType", old) and (frappe.db.exists("DocType", new) or frappe.db.table_exists(new)):
            frappe.throw(f"Cannot migrate {old}: target {new} already exists. Review before merging.")
    previous_developer_mode = frappe.conf.developer_mode
    previous_in_patch = frappe.flags.in_patch
    frappe.conf.developer_mode = 0
    frappe.flags.in_patch = True
    try:
        for old, new in RENAMES:
            if not frappe.db.exists("DocType", old):
                continue
            meta = frappe.get_meta(old)
            if meta.issingle:
                before = frappe.db.get_singles_dict(old)
                children = [(f.options, frappe.db.count(f.options, {"parenttype": old, "parent": old}))
                            for f in meta.get_table_fields()]
            else:
                before = frappe.db.count(old)
                children = []
            frappe.rename_doc("DocType", old, new, force=True, show_alert=False, rebuild_search=False)
            frappe.clear_cache()
            if meta.issingle:
                # A Single document's record name is its DocType name. Frappe
                # changes parenttype during a DocType rename, not this parent ID.
                for child, count in children:
                    frappe.db.set_value(child, {"parenttype": new, "parent": old}, "parent", new, update_modified=False)
                    if frappe.db.count(child, {"parenttype": new, "parent": new}) != count:
                        frappe.throw("Child rows changed while migrating " + old)
                after = frappe.db.get_singles_dict(new)
                before.pop("name", None)
                after.pop("name", None)
                if before != after:
                    frappe.throw("Single settings changed while migrating " + old)
            elif frappe.db.count(new) != before:
                frappe.throw("Row count changed while migrating " + old)
    finally:
        frappe.conf.developer_mode = previous_developer_mode
        frappe.flags.in_patch = previous_in_patch

"""Retain application-specific records without legacy DocType names.

These are policy/audit records, not substitutes for native leave or payroll
transactions: dated comp-off consumption/expiry, monthly credit idempotency,
balance corrections, exit checklist/settlement rows, recurring people events,
recipient messages, and rotating work-schedule day rules.
"""
import frappe

NAMES = (
    "Comp Off Ledger Entry", "Exit Clearance Task", "Exit Settlement Item",
    "HR Message", "Leave Accrual", "Leave Balance Adjustment", "People Event",
    "Work Schedule Day",
)


def execute():
    for name in NAMES:
        if frappe.db.exists("DocType", name + " HRO") and (
            frappe.db.exists("DocType", name) or frappe.db.table_exists(name)
        ):
            frappe.throw("Resolve existing migration target before renaming: " + name)
    developer, in_patch = frappe.conf.developer_mode, frappe.flags.in_patch
    frappe.conf.developer_mode = 0
    frappe.flags.in_patch = True
    try:
        for name in NAMES:
            old = name + " HRO"
            if not frappe.db.exists("DocType", old):
                continue
            before = frappe.db.count(old)
            frappe.rename_doc("DocType", old, name, force=True,
                              show_alert=False, rebuild_search=False)
            frappe.clear_cache()
            if frappe.db.count(name) != before:
                frappe.throw("Migration row-count mismatch: " + name)
    finally:
        frappe.conf.developer_mode, frappe.flags.in_patch = developer, in_patch

"""Preserve attendance-period records while retiring their HRO DocType names.

Run before model sync. Stop workers and take a backup before running migrations;
MariaDB table renames commit DDL. Existing record IDs are retained.
"""
import frappe

RENAMES = (
    ("Attendance Period HRO", "Attendance Period"),
    ("Attendance Processing Log HRO", "Attendance Processing Log"),
    ("Attendance Processing Error HRO", "Attendance Processing Error"),
    ("Attendance Device HRO", "Attendance Device"),
    ("Employee Biometric Mapping HRO", "Employee Biometric Mapping"),
    ("Device Sync Log HRO", "Device Sync Log"),
    ("Device Sync Error HRO", "Device Sync Error"),
    ("Attendance Policy HRO", "Attendance Policy"),
)


def execute():
    # Never merge two independently created tables or silently lose their data.
    for old, new in RENAMES:
        if frappe.db.exists("DocType", old) and (
            frappe.db.exists("DocType", new) or frappe.db.table_exists(new)
        ):
            frappe.throw(f"Cannot migrate {old}: target {new} already exists.")
    developer_mode = frappe.conf.developer_mode
    in_patch = frappe.flags.in_patch
    frappe.flags.in_patch = True
    frappe.conf.developer_mode = 0  # Do not export other apps' schemas on rename.
    try:
        for old, new in RENAMES:
            if not frappe.db.exists("DocType", old):
                continue  # Fresh install or a completed migration.
            before = frappe.db.count(old)
            frappe.rename_doc("DocType", old, new, force=True,
                              show_alert=False, rebuild_search=False)
            frappe.clear_cache()
            if frappe.db.count(new) != before:
                frappe.throw(f"Row count mismatch after migrating {old}.")
    finally:
        frappe.conf.developer_mode = developer_mode
        frappe.flags.in_patch = in_patch

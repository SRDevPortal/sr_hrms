"""Repair metadata links missed by earlier native-master migrations."""
import frappe
from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget


def execute():
    for target in ('Company', 'Department', 'Designation', 'Employment Type', 'Employee Grade', 'Shift Type'):
        old = target + ' HRO'
        if not frappe.db.exists('DocType', old):
            _retarget(old, target)
    frappe.clear_cache()

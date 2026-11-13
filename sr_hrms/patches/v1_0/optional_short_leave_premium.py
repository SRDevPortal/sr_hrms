"""Add schema only. Existing sites keep both new business features disabled."""
import frappe


def execute():
    for name in ('hr_policy_settings', 'attendance_policy', 'short_leave_request'):
        frappe.reload_doc('sr_hrms', 'doctype', name)
    frappe.db.add_index('Short Leave Request', ['employee', 'attendance_date', 'status'], 'short_leave_employee_date')

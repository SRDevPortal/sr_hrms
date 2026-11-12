"""Preserve published workflow choices while defaulting new policies to automatic."""
import frappe

MODES = {'Automatic Approval': 'Automatic from Attendance',
         'Create for HR Approval': 'Attendance + HR Approval',
         'Employee / HR Request': 'Application + HR Approval'}


def execute():
    if not frappe.db.table_exists('HR Policy Settings'):
        return
    if frappe.db.has_column('HR Policy Settings', 'comp_off_credit_mode'):
        return
    existing = frappe.get_all('HR Policy Settings', fields=['name', 'attendance_benefit_workflow'])
    # This patch runs before model sync. Reloading the complete policy would
    # reference new child DocTypes before those schemas exist on older sites.
    from frappe.database.schema import add_column
    add_column('HR Policy Settings', 'comp_off_credit_mode', 'Data')
    for row in existing:
        frappe.db.set_value('HR Policy Settings', row.name, 'comp_off_credit_mode',
            MODES.get(row.attendance_benefit_workflow, 'Application + HR Approval'), update_modified=False)

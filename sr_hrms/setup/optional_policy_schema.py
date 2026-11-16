"""Add optional workflow fields without changing any site's existing defaults."""
import frappe


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    fields = [dict(fieldname=name, label=label, fieldtype=kind, options=options, read_only=1,
                   no_copy=1, hidden=0, insert_after='reason') for name, label, kind, options in [
        ('custom_sr_policy_approver', 'Assigned Leave Approver', 'Link', 'User'),
        ('custom_sr_policy_fallback', 'Backup Leave Approver', 'Link', 'User'),
        ('custom_sr_approval_policy', 'Approval Policy', 'Link', 'HR Policy Settings'),
        ('custom_sr_policy_self_approval', 'Self Approval Allowed', 'Check', None)]]
    create_custom_fields({'Leave Application': fields}, update=True)
    # The app's query and document hooks enforce own/assigned/company access.
    # Native Employee User Permissions otherwise hide a subordinate's request
    # even when the frozen approval route explicitly names this manager.
    from sr_hrms.setup.native_master_schema import make_property_setter
    make_property_setter('Leave Application', 'employee', 'ignore_user_permissions', 1, 'Check')
    frappe.clear_cache(doctype='Leave Application')
    frappe.db.add_index('HR Policy Member', ['employee', 'parent'], 'policy_member_employee')
    frappe.db.add_index('HR Policy Assignment', ['company', 'status', 'from_date'], 'policy_assignment_dates')
    frappe.db.add_index('Attendance Permission Request', ['employee', 'attendance_date', 'status'], 'permission_employee_date')
    frappe.db.add_index('Early Departure Request', ['employee', 'attendance_date', 'status'], 'ed_employee_date')
    frappe.db.add_index('Short Leave Request', ['employee', 'attendance_date', 'status'], 'short_leave_employee_date')
    frappe.db.add_index('Overtime Approval', ['employee', 'attendance_date', 'status'], 'ot_employee_date')
    frappe.db.add_index('Work Schedule Exception', ['employee', 'attendance_date', 'status'], 'roster_employee_date')

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def install():
    create_custom_fields({'Company': [
        dict(fieldname='custom_sr_attendance_audit_section', label='Attendance History Access', fieldtype='Section Break', insert_after='off_day_work_benefit'),
        dict(fieldname='custom_sr_attendance_audit_viewers', label='HR Users Allowed to View Attendance History',
             fieldtype='Table', options='Attendance Audit Viewer', insert_after='custom_sr_attendance_audit_section',
             description='Admins always have access. Only the enabled HR users listed here may view who created or changed attendance. An empty list means Admin only. Recording continues regardless of viewer access.')
    ]}, update=True)
    # Keep per-attendance change capture and date-filtered history bounded as
    # the immutable audit table grows on production sites.
    frappe.db.add_index('Attendance Audit Entry', ['attendance', 'creation'],
                        index_name='attendance_audit_record')
    frappe.db.add_index('Attendance Audit Entry', ['company', 'attendance_date', 'creation'],
                        index_name='attendance_audit_company_date')

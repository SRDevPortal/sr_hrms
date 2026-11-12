"""Review-friendly attendance list, applied idempotently on install/migrate."""
import frappe


def install():
    from sr_hrms.setup.native_master_schema import make_property_setter
    meta = frappe.get_meta('Attendance')
    visible = {'employee_name', 'attendance_date', 'attendance_status',
               'processing_status', 'working_hours', 'overtime_minutes'}
    for field in meta.fields:
        if field.in_list_view or field.fieldname in visible:
            make_property_setter('Attendance', field.fieldname, 'in_list_view',
                                 int(field.fieldname in visible), 'Check')
    frappe.clear_cache(doctype='Attendance')

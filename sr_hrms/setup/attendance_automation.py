"""Schema only. Never activate a site's policy or alter existing records."""
import frappe


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    fields = []
    for name, label, kind, options in [
        ('custom_sr_presence_choice', 'HR Presence', 'Select', '\nPresent\nAbsent'),
        ('custom_sr_time_based', 'Calculated From Attendance Times', 'Check', None),
        ('custom_sr_pending_status', 'Suggested Attendance', 'Data', None),
        ('custom_sr_auto_fingerprint', 'Automatic Evidence Fingerprint', 'Data', None),
        ('custom_sr_short_leave_request', 'Short Leave Request', 'Link', 'Short Leave Request'),
    ]:
        fields.append(dict(fieldname=name, label=label, fieldtype=kind, options=options,
                           read_only=1, no_copy=1, allow_on_submit=1, insert_after='remarks',
                           hidden=int(name == 'custom_sr_auto_fingerprint')))
    create_custom_fields({'Attendance': fields}, update=True)


def migrate():
    for name in ('hr_policy_settings', 'short_leave_request'):
        frappe.reload_doc('sr_hrms', 'doctype', name)
    install()

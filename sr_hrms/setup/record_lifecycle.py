import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from sr_hrms.services.record_lifecycle import TYPES


def install():
    fields = {dt: [dict(fieldname='custom_sr_archived', fieldtype='Check', label='Archived',
                       default='0', read_only=1, no_copy=1)] for dt in TYPES if frappe.db.exists('DocType', dt)}
    fields['Company'] = [
        dict(fieldname='custom_sr_record_retention_section', fieldtype='Section Break', label='Record Management'),
        dict(fieldname='custom_sr_allow_hr_draft_delete', fieldtype='Check', default='0', label='Allow Selected HR Users to Delete Drafts', insert_after='custom_sr_record_retention_section'),
        dict(fieldname='custom_sr_draft_delete_users', fieldtype='Table', options='Draft Delete User',
             label='HR Users Allowed to Delete Drafts', insert_after='custom_sr_allow_hr_draft_delete',
             depends_on='custom_sr_allow_hr_draft_delete',
             description='Only unused drafts can be deleted. Issued, approved and historical records remain protected.')]
    create_custom_fields(fields, update=True)

"""Allow HRMS admins to inspect the queue; reserve SMTP configuration for site admins."""
import frappe
from frappe.permissions import update_permission_property
from sr_hrms.setup.native_master_schema import _permission


def install():
    if not frappe.db.exists('Role', 'Admin HRO'):
        return
    # SMTP administration is site-wide, not an HRMS operational capability.
    _install('Email Account')
    _install('Email Queue', read=1, select=1)


def _install(doctype, **grants):
    if not frappe.db.exists('Custom DocPerm', {'parent': doctype}):
        for row in frappe.get_all('DocPerm', filters={'parent': doctype}, fields=['*']):
            _permission(doctype, row)
    permissions = dict.fromkeys(('read', 'write', 'create', 'select', 'delete',
        'submit', 'cancel', 'amend', 'report', 'export', 'import', 'share', 'print', 'email'), 0)
    permissions.update(grants)
    _permission(doctype, dict(permissions, role='Admin HRO'))
    for action, value in permissions.items():
        update_permission_property(doctype, 'Admin HRO', 0, action, value, validate=False)
    frappe.clear_cache(doctype=doctype)

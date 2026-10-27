"""Grant HR staff access to native User profiles without site-manager powers."""
import frappe
from frappe.permissions import update_permission_property
from sr_hrms.setup.native_master_schema import _permission


def install():
    if not frappe.db.exists('Custom DocPerm', {'parent': 'User'}):
        for row in frappe.get_all('DocPerm', filters={'parent': 'User'}, fields=['*']):
            _permission('User', row)
    for role in ('Admin HRO', 'HR HRO'):
        if not frappe.db.exists('Role', role):
            continue
        permissions = dict(read=1, select=1, write=int(role == 'Admin HRO'), delete=0, create=int(role == 'Admin HRO'))
        _permission('User', dict(permissions, role=role, permlevel=0))
        for action, value in permissions.items():
            update_permission_property('User', role, 0, action, value, validate=False)
    frappe.clear_cache(doctype='User')
    users = frappe.get_all('Has Role', filters={'parenttype': 'User',
        'role': ['in', ['Admin HRO', 'HR HRO']]}, pluck='parent')
    for user in set(users):
        frappe.clear_cache(user=user)

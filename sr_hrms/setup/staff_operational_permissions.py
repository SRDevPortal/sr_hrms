"""Operational HR/Admin parity; administration and immutable evidence are explicit."""
import frappe
from sr_hrms.setup.native_master_schema import _permission

ADMINISTRATION = {'Company', 'Joining Settings', 'HR Email Settings'}
EVIDENCE = {'Joining Review Event', 'Attendance Processing Log', 'Device Sync Log',
            'Leave Accrual', 'Leave Ledger Entry', 'Comp Off Ledger Entry', 'HR Message'}
ACTIONS = ('read', 'select', 'write', 'create', 'delete', 'submit', 'cancel', 'amend',
           'report', 'export', 'import', 'share', 'print', 'email')


def managed_types():
    from sr_hrms.setup.native_master_schema import MASTERS, EXTRA_NATIVE_TYPES
    from sr_hrms.services.native_transactions import CONFIG
    return sorted(set(frappe.get_all('DocType', filters={'module': 'SR HRMS'}, pluck='name'))
                  | set(MASTERS) | set(EXTRA_NATIVE_TYPES) | set(CONFIG) | {'Employee'})


def install():
    from frappe.permissions import update_permission_property
    for dt in managed_types():
        meta = frappe.get_meta(dt)
        if meta.istable:
            continue
        if dt in ADMINISTRATION:
            # HR may select company references, but cannot administer these settings.
            for action in ACTIONS:
                if action not in ("read", "select"):
                    update_permission_property(dt, "HR HRO", 0, action, 0, validate=False)
            frappe.clear_cache(doctype=dt)
            continue
        # Workflow-only documents deliberately expose mutations through audited services.
        admin = [p for p in meta.permissions if p.role == 'Admin HRO' and not p.permlevel]
        if not admin:
            continue
        values = {a: int(any(p.get(a) for p in admin)) for a in ACTIONS}
        if dt in EVIDENCE:
            values = {a: int(a in ('read', 'select', 'report', 'print')) for a in ACTIONS}
        if dt == 'Joining Review Event':
            # Evidence is exposed only through its company's authorized application.
            values = dict.fromkeys(ACTIONS, 0)
        values['if_owner'] = 0
        if not frappe.db.exists('Custom DocPerm', {'parent': dt}):
            for row in frappe.get_all('DocPerm', filters={'parent': dt}, fields=['*']):
                _permission(dt, row)
        for role in ('Admin HRO', 'HR HRO'):
            _permission(dt, dict(values, role=role, permlevel=0))
            for action, value in values.items():
                update_permission_property(dt, role, 0, action, value, validate=False)
        frappe.clear_cache(doctype=dt)
    frappe.clear_cache()

"""HR/Admin operational and HR-settings parity; preserve immutable evidence."""
import frappe
from sr_hrms.setup.native_master_schema import _permission

EVIDENCE = {'Joining Review Event', 'Attendance Processing Log', 'Device Sync Log',
            'Leave Accrual', 'Leave Ledger Entry', 'Comp Off Ledger Entry', 'HR Message'}
ACTIONS = ('read', 'select', 'write', 'create', 'delete', 'submit', 'cancel', 'amend',
           'report', 'export', 'import', 'share', 'print', 'email')


def managed_types():
    from sr_hrms.setup.native_master_schema import MASTERS, EXTRA_NATIVE_TYPES
    from sr_hrms.services.native_transactions import CONFIG
    return sorted(set(frappe.get_all('DocType', filters={'module': 'SR HRMS'}, pluck='name'))
                  | set(MASTERS) | set(EXTRA_NATIVE_TYPES) | set(CONFIG) | {'Employee', 'Company', 'Email Account'})


def install():
    from frappe.permissions import update_permission_property
    for dt in managed_types():
        meta = frappe.get_meta(dt)
        if meta.istable:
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
        if dt in {'Leave Policy Assignment', 'Leave Allocation'}:
            # Managed Active records are inserted with docstatus=1. Create/write
            # alone advertises a usable form but fails Frappe's submit check.
            values['submit'] = int(bool(values.get('create') and values.get('write')))
        if not frappe.db.exists('Custom DocPerm', {'parent': dt}):
            for row in frappe.get_all('DocPerm', filters={'parent': dt}, fields=['*']):
                _permission(dt, row)
        for role in ('Admin HRO', 'HR HRO'):
            _permission(dt, dict(values, role=role, permlevel=0))
            for action, value in values.items():
                update_permission_property(dt, role, 0, action, value, validate=False)
        frappe.clear_cache(doctype=dt)
    frappe.clear_cache()

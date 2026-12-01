"""HR/Admin operational and HR-settings parity; preserve immutable evidence."""
import frappe
from sr_hrms.setup.native_master_schema import _permission

EVIDENCE = {'Joining Review Event', 'Attendance Processing Log', 'Device Sync Log',
            'Leave Accrual', 'Leave Ledger Entry', 'Comp Off Ledger Entry', 'HR Message'}
ACTIONS = ('read', 'select', 'write', 'create', 'delete', 'submit', 'cancel', 'amend',
           'report', 'export', 'import', 'share', 'print', 'email')
ADMINISTRATION = {'Company', 'User', 'Role', 'Role Profile', 'DocType', 'Custom DocPerm',
                  'User Permission', 'System Settings', 'Email Account', 'Notification Settings'}


def managed_types():
    from sr_hrms.setup.native_master_schema import MASTERS, EXTRA_NATIVE_TYPES
    from sr_hrms.services.native_transactions import CONFIG
    return sorted(set(frappe.get_all('DocType', filters={'module': 'SR HRMS'}, pluck='name'))
                  | set(MASTERS) | set(EXTRA_NATIVE_TYPES) | set(CONFIG) | {'Employee', 'Company', 'Email Account'})


def install():
    from frappe.permissions import update_permission_property
    for dt in managed_types():
        meta = frappe.get_meta(dt)
        if meta.istable or dt in ADMINISTRATION:
            continue
        # Workflow-only documents deliberately expose mutations through audited services.
        # Frappe deliberately ignores Custom DocPerm in metadata during install
        # and patches. Read persisted effective permissions so fresh installs
        # receive the same grants as a later runtime reconciliation.
        permissions = effective_permissions(dt)
        admin = [p for p in permissions if p.role == 'Admin HRO' and not p.permlevel]
        if not admin:
            continue
        values = {a: int(any(p.get(a) for p in admin)) for a in ACTIONS}
        if dt in EVIDENCE:
            values = {a: int(a in ('read', 'select', 'report', 'print')) for a in ACTIONS}
        if dt == 'Joining Review Event':
            # Evidence is exposed only through its company's authorized application.
            values = dict.fromkeys(ACTIONS, 0)
        values['if_owner'] = 0
        if dt in {'Leave Policy Assignment', 'Leave Allocation', 'Shift Assignment', 'Attendance'}:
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
        # Field-level access (e.g. salary/profile fields) must also survive migrations.
        for row in admin_field_permissions(frappe._dict(permissions=permissions)):
            _permission(dt, dict(row, role='HR HRO'))
            for action in ACTIONS + ('if_owner',):
                update_permission_property(dt, 'HR HRO', row['permlevel'], action,
                                           row.get(action, 0), validate=False)
    reconcile_attendance_permissions()
    restrict_company_administration()
    reconcile_navigation()
    frappe.clear_cache()


def effective_permissions(doctype):
    custom = frappe.get_all('Custom DocPerm', filters={'parent': doctype}, fields=['*'])
    return custom or frappe.get_all('DocPerm', filters={'parent': doctype}, fields=['*'])


def reconcile_attendance_permissions():
    """Native form grants must match HR operations without granting admin roles."""
    from frappe.permissions import update_permission_property
    for dt in ('Employee Checkin', 'Attendance'):
        meta = frappe.get_meta(dt)
        if not frappe.db.exists('Custom DocPerm', {'parent': dt}):
            for row in effective_permissions(dt):
                _permission(dt, dict(row))
        for role in ('HR HRO', 'Admin HRO'):
            if dt == 'Employee Checkin':
                level = meta.get_field('time').permlevel
                _permission(dt, dict(role=role, permlevel=level, read=1, write=1))
                for action in ('read', 'write'):
                    update_permission_property(dt, role, level, action, 1, validate=False)
            elif any(p.role == role and not p.permlevel and p.write and p.create for p in effective_permissions(dt)):
                update_permission_property(dt, role, 0, 'submit', 1, validate=False)
        frappe.clear_cache(doctype=dt)


def admin_field_permissions(meta):
    levels = sorted({p.permlevel for p in meta.permissions if p.role == 'Admin HRO' and p.permlevel})
    for level in levels:
        rows = [p for p in meta.permissions if p.role == 'Admin HRO' and p.permlevel == level]
        yield dict(permlevel=level, **{a: int(any(p.get(a) for p in rows)) for a in ACTIONS},
                   if_owner=int(all(p.if_owner for p in rows)))


def restrict_company_administration():
    from frappe.permissions import update_permission_property
    # Keep company Link lookups available, but its administration belongs to Admin.
    meta = frappe.get_meta('Company')
    if not frappe.db.exists('Custom DocPerm', {'parent': 'Company'}):
        for row in meta.permissions:
            _permission('Company', row.as_dict())
    for row in effective_permissions('Company'):
        if row.role == 'HR HRO':
            for action in ('write', 'create', 'delete', 'submit', 'cancel', 'amend', 'import', 'share'):
                update_permission_property('Company', 'HR HRO', row.permlevel, action, 0, validate=False)


def reconcile_navigation():
    for dt in ('Page', 'Workspace'):
        for name in frappe.get_all(dt, filters={'module': 'SR HRMS'}, pluck='name'):
            if name == 'manage-users-hro':
                continue
            doc = frappe.get_doc(dt, name)
            roles = {r.role for r in doc.roles}
            if 'Admin HRO' in roles and 'HR HRO' not in roles:
                doc.append('roles', {'role': 'HR HRO'})
                if dt == 'Page':
                    doc.flags.do_not_update_json = True
                doc.save(ignore_permissions=True)

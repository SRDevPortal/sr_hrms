"""Scoped record retention. Archiving changes visibility, never business status."""
import json
from contextvars import ContextVar
import frappe
from frappe.utils import cint, now_datetime
from sr_hrms.single_company import company, is_admin

MASTER_TYPES = ('Department', 'Designation', 'Branch', 'Employment Type', 'Employee Grade',
    'Attendance Policy', 'Work Schedule', 'Shift Type', 'Holiday List', 'Leave Type', 'Leave Policy',
    'Leave Period', 'Salary Component', 'Salary Structure', 'Salary Structure Assignment',
    'Employee Payroll Profile', 'Company Payroll Settings', 'Payroll Rule', 'Payroll Cycle',
    'Attendance Device', 'Employee Biometric Mapping', 'Shift Assignment', 'Work Schedule Assignment')
TYPES = ('Joining Application', 'Employee Performance Case', 'Employee Appointment Letter',
    'Employee', 'Attendance', 'Employee Checkin', 'Attendance Request', 'Attendance Regularization',
    'Employee Profile Change Request', 'Leave Application', 'Leave Allocation', 'Leave Policy Assignment',
    'Additional Salary', 'Payroll Entry', 'Salary Slip', 'HR Policy Settings', 'HR Policy Assignment',
    'Holiday Work Request', 'Early Departure Request', 'Short Leave Request', 'Overtime Approval',
    'HR Asset Record', 'HR Clearance Case', 'HR Employee Request', 'Employee Separation') + MASTER_TYPES
SELF_DRAFTS = {'Leave Application', 'Attendance Request', 'Attendance Regularization',
               'Employee Profile Change Request', 'Early Departure Request', 'Short Leave Request', 'Overtime Approval'}
LABELS = {'Joining Application':'Joining applications', 'Employee Performance Case':'Warnings & PIP',
          'Employee Appointment Letter':'Appointment letters', 'HR Asset Record':'Assets',
          'HR Clearance Case':'Exit & clearance', 'HR Employee Request':'Loans & transfers'}
TERMINAL = {'Cancelled', 'Rejected', 'Withdrawn', 'Closed', 'Completed', 'Not Met', 'Declined', 'Exited', 'Inactive', 'Converted', 'Retired'}
_deleting = ContextVar('record_lifecycle_delete', default=None)
_auditing = ContextVar('record_lifecycle_audit', default=False)


def managed(doc):
    if doc.doctype not in TYPES or not company() or doc.get('company') != company(): return False
    if doc.doctype == 'Employee': return bool(doc.get('custom_sr_status'))
    from sr_hrms.services.native_transactions import CONFIG
    return doc.doctype not in CONFIG or bool(doc.get('custom_sr_managed'))


def deleting(doc):
    return _deleting.get() == (doc.doctype, doc.name)


def status(doc):
    if doc.doctype == 'Employee': return doc.get('custom_sr_status')
    return doc.get('status') or doc.get('processing_status') or ('Inactive' if doc.get('disabled') else None)


def draft(doc):
    if cint(doc.docstatus) != 0: return False
    if doc.get('submitted_on') or doc.get('approved_on'): return False
    if doc.doctype == 'Employee':
        return status(doc) == 'Pending Onboarding' and doc.get('custom_sr_hrms_access') in (None, '', 'Employee')
    if doc.doctype == 'Employee Checkin': return False  # a punch is already recorded evidence
    if doc.doctype == 'Salary Slip' and doc.get('payroll_entry'): return False  # withdraw from its payroll
    if doc.doctype in MASTER_TYPES and not doc.get('status'):
        return bool(doc.get('disabled'))  # only explicitly disabled, unlinked masters
    if status(doc) != 'Draft': return False
    if doc.doctype == 'Joining Application':
        # Draft can already have an invitation or candidate-uploaded evidence.
        if doc.get('invitation_email_queue') or doc.get('last_invited_on') or doc.get('delivery_status') not in (None, '', 'Not Sent'):
            return False
        for row in json.loads(doc.get('documents') or '[]'):
            if row.get('versions'): return False
    if doc.doctype == 'Employee Performance Case':
        history = json.loads(doc.get('details') or '{}').get('history', [])
        if any(r.get('action') in ('Issue', 'Approve', 'Submit') for r in history): return False
    if doc.doctype == 'Employee Appointment Letter':
        details = json.loads(doc.get('details') or '{}')
        if (details.get('issued_at') or details.get('company_signature') or details.get('last_email')
                or details.get('email_history') or any(r.get('action') in ('Submit','Approve')
                    for r in details.get('history', []))): return False
    return True


def staff():
    return is_admin() or 'HR HRO' in frappe.get_roles()


def archivable(doc):
    if status(doc) not in TERMINAL: return False
    if doc.doctype == 'HR Clearance Case' and doc.get('separation'):
        return frappe.db.get_value('Employee Separation',doc.separation,'status') in ('Completed','Cancelled')
    if doc.doctype == 'HR Employee Request':
        details = json.loads(doc.get('details') or '{}')
        if details.get('security_cheque') and not (details.get('cheque_return') and details.get('cheque_acknowledgement')): return False
    if doc.doctype == 'HR Asset Record' and doc.get('employee'): return False
    if doc.doctype == 'Joining Application' and status(doc) == 'Converted':
        return bool(doc.get('employee') and frappe.db.get_value('Employee',doc.employee,'custom_sr_status')
                    in ('Active','On Leave','Exited'))
    return True


def delete_allowed(doc):
    if is_admin(): return True
    if doc.doctype in MASTER_TYPES: return False
    if 'HR HRO' in frappe.get_roles():
        cfg = frappe.get_doc('Company', company())
        return bool(cfg.get('custom_sr_allow_hr_draft_delete') and
            frappe.db.get_value('User',frappe.session.user,'enabled') and
            frappe.db.exists('Employee',{'company':company(),'user_id':frappe.session.user}) and
            any(r.user == frappe.session.user for r in cfg.get('custom_sr_draft_delete_users') or []))
    if doc.doctype not in SELF_DRAFTS or doc.owner != frappe.session.user: return False
    return bool(doc.get('employee') and frappe.db.exists('Employee',
        {'name': doc.employee, 'company': company(), 'user_id': frappe.session.user}))


def deletable(doc):
    """Admin may remove history, but never bypass submission or link checks."""
    if not delete_allowed(doc): return False
    if not is_admin(): return draft(doc) and not doc.get('custom_sr_archived')
    if cint(doc.docstatus) == 1: return False
    # Removing an HR/Admin profile must not silently remove or orphan app access.
    if doc.doctype == 'Employee' and doc.get('custom_sr_hrms_access') not in (None, '', 'Employee'):
        return False
    return True


def cleanup_employee_self_permissions(doc, reason):
    """Delete only this employee's own restriction, never shared User records.

    Permission origin is not guessed: the Admin's explicit employee deletion
    authorizes removal of its exact self-scope, including legacy grants. Grants
    belonging to other users remain normal blocking links.
    """
    if doc.doctype != 'Employee' or not is_admin(): return
    # Do not rely on Frappe's cached dynamic-link map: native User Permission
    # grants may have been created since that map was built in this worker.
    grants = frappe.db.sql('''SELECT name, user FROM `tabUser Permission`
        WHERE allow='Employee' AND for_value=%s FOR UPDATE''', doc.name, as_dict=True)
    if any(row.user != doc.get('user_id') for row in grants):
        frappe.throw('Another user has an Employee permission linked to this record. Review that grant before deleting.', frappe.LinkExistsError)
    if not doc.get('user_id'): return
    for name in frappe.get_all('User Permission', filters={
            'user': doc.user_id, 'allow': 'Employee', 'for_value': doc.name}, pluck='name'):
        permission = frappe.get_doc('User Permission', name, for_update=True)
        if (permission.user, permission.allow, permission.for_value) != (doc.user_id, 'Employee', doc.name):
            frappe.throw('Employee permissions changed. Reload before deleting.')
        frappe.delete_doc('User Permission', name, ignore_permissions=True)
        event(permission, 'Delete', f'Employee {doc.name} self-permission cleanup. {reason}')


def load(doctype, name, modified=None):
    if doctype not in TYPES or frappe.session.user == 'Guest':
        frappe.throw('Record management access denied.', frappe.PermissionError)
    # Same company lock order as employee/account workflows. Policy revocation
    # cannot race a destructive action that has already read the company grant.
    if not company(): frappe.throw('Configure the HRMS company first.')
    frappe.get_doc('Company', company(), for_update=True)
    doc = frappe.get_doc(doctype, name, for_update=True)
    if not managed(doc) or doc.get('company') != company():
        frappe.throw('Record is outside this HRMS company.', frappe.PermissionError)
    doc.check_permission('read')
    if modified is not None and str(doc.modified) != str(modified):
        frappe.throw('This record changed. Refresh before continuing.')
    return doc


def event(doc, action, reason):
    token = _auditing.set(True)
    try:
        frappe.get_doc(dict(doctype='Record Lifecycle Event', company=company(),
            record_type=doc.doctype, record_name=doc.name, actor=frappe.session.user,
            action=action, reason=reason, record_status=status(doc), changed_at=now_datetime()
        )).insert(ignore_permissions=True)
    finally: _auditing.reset(token)


def protect_event(doc, method=None):
    if not (_auditing.get() and method in ('before_insert', 'validate') and doc.is_new()):
        frappe.throw('Record management audit is immutable.', frappe.PermissionError)


def protect_delete(doc, method=None):
    if managed(doc) and not deleting(doc):
        frappe.throw('Use Record Management to delete a record with a reason and audit history.', frappe.PermissionError)


def protect_archive(doc, method=None):
    if not managed(doc): return
    old = doc.get_doc_before_save()
    if cint(doc.get('custom_sr_archived')) != cint(old.get('custom_sr_archived') if old else 0):
        frappe.throw('Use Record Management to archive or restore records.', frappe.PermissionError)
    if old and old.get('custom_sr_archived'):
        frappe.throw('Restore this archived record before making changes.')


def visible_filters(doctype, filters=None, show_archived=False):
    result = dict(filters or {})
    if not cint(show_archived) and frappe.get_meta(doctype).has_field('custom_sr_archived'):
        result['custom_sr_archived'] = 0
    return result


@frappe.whitelist(methods=['POST'])
def act(doctype, name, modified, action, reason):
    reason = str(reason or '').strip()
    if not reason or len(reason) > 2000: frappe.throw('Enter a reason (maximum 2000 characters).')
    if not modified: frappe.throw('Reload the record before continuing.')
    if action not in ('Delete', 'Archive', 'Restore'): frappe.throw('Unsupported record action.')
    doc = load(doctype, name, modified)
    if action == 'Delete':
        if not delete_allowed(doc): frappe.throw('Deletion is not enabled for you.', frappe.PermissionError)
        if not deletable(doc):
            if is_admin() and cint(doc.docstatus) == 1:
                frappe.throw('Cancel or reverse this submitted record through its workflow before deleting it.')
            if is_admin() and doc.doctype == 'Employee':
                frappe.throw('Reassign HR/Admin access and pending approvals before deleting this employee.')
            frappe.throw('Only unused, unsubmitted drafts can be deleted by delegated HR or employees.')
        if frappe.db.exists('File', {'attached_to_doctype': doctype, 'attached_to_name': name}):
            frappe.throw('This record has attachments. Preserve it using the cancellation/archive workflow.')
        frappe.db.savepoint('record_lifecycle')
        token = _deleting.set((doctype, name))
        try:
            cleanup_employee_self_permissions(doc, reason)
            # Audit stores an immutable identifier, not a blocking parent Link.
            # All operational incoming links remain checked by Frappe.
            frappe.delete_doc(doctype, name, ignore_permissions=True)
            event(doc, action, reason)
        except Exception:
            frappe.db.rollback(save_point='record_lifecycle')
            raise
        finally: _deleting.reset(token)
    else:
        if not staff(): frappe.throw('Only HR or Admin can archive/restore records.', frappe.PermissionError)
        archived = cint(doc.get('custom_sr_archived'))
        if action == 'Archive' and (archived or not archivable(doc)):
            frappe.throw('Only closed/inactive records with no outstanding joining, settlement or asset/cheque work can be archived.')
        if action == 'Restore' and not archived: frappe.throw('This record is not archived.')
        frappe.db.savepoint('record_lifecycle')
        try:
            doc.db_set('custom_sr_archived', int(action == 'Archive'))
            event(doc, action, reason)
        except Exception:
            frappe.db.rollback(save_point='record_lifecycle')
            raise
    return {'action': action, 'name': name}


@frappe.whitelist()
def overview(doctype=None, archived=0, start=0, search=None):
    if frappe.session.user == 'Guest' or not company(): frappe.throw('Sign in to your HRMS.', frappe.PermissionError)
    types = [dt for dt in (TYPES if staff() else sorted(SELF_DRAFTS)) if frappe.db.exists('DocType', dt)]
    doctype = doctype or types[0]
    if doctype not in types: frappe.throw('Record type access denied.', frappe.PermissionError)
    filters = {'company': company(), 'custom_sr_archived': cint(archived)}
    from sr_hrms.services.native_transactions import CONFIG
    if doctype in CONFIG: filters['custom_sr_managed'] = 1
    if doctype == 'Employee': filters['custom_sr_status'] = ['is', 'set']
    if not staff():
        employee = frappe.db.get_value('Employee', {'company': company(), 'user_id': frappe.session.user}, 'name')
        if not employee: return {'types': types, 'rows': [], 'is_admin': False}
        filters.update(owner=frappe.session.user, employee=employee)
    start = max(0, cint(start))
    options = {}
    if search:
        meta = frappe.get_meta(doctype)
        options['or_filters'] = {f: ['like', '%'+str(search).strip()[:128]+'%']
            for f in ('name','employee','employee_name','candidate_name','title') if f == 'name' or meta.has_field(f)}
    names = frappe.get_list(doctype, filters=filters, pluck='name', order_by='modified desc', limit_start=start, limit_page_length=25, **options)
    rows = []
    for name in names:
        doc = frappe.get_doc(doctype, name)
        if not managed(doc): continue
        actions = []
        if deletable(doc): actions.append('Delete')
        if staff() and (cint(archived) or archivable(doc)): actions.append('Restore' if cint(archived) else 'Archive')
        label = doc.get('candidate_name') or doc.get('employee_name') or doc.get('title') or doc.get('employee') or name
        rows.append(dict(name=name, label=label, status=status(doc), modified=str(doc.modified), actions=actions))
    return dict(types=types, type_labels=LABELS, rows=rows, is_admin=is_admin(), company=company(), start=start)


def validate_company(doc, method=None):
    old = doc.get_doc_before_save()
    def values(d): return (cint(d.get('custom_sr_allow_hr_draft_delete')), sorted(r.user for r in d.get('custom_sr_draft_delete_users') or [])) if d else (0, [])
    if values(doc) == values(old): return
    if not is_admin(): frappe.throw('Only Admin can grant draft deletion.', frappe.PermissionError)
    # Revocation must work even after a delegate was disabled or lost their role.
    if not cint(doc.get('custom_sr_allow_hr_draft_delete')): return
    users = values(doc)[1]
    if len(users) != len(set(users)): frappe.throw('Select each HR user once.')
    for user in users:
        if not frappe.db.get_value('User', user, 'enabled') or 'HR HRO' not in frappe.get_roles(user):
            frappe.throw('Choose enabled HR users only.')
        if not frappe.db.exists('Employee', {'company': doc.name, 'user_id': user}):
            frappe.throw('Choose an HR user linked to this company.')


def delete_payroll_draft(slip, reason):
    """Called only by authorized Withdraw for Recalculation, not a public API."""
    from sr_hrms.services.payroll import require_company_payroll_manager
    require_company_payroll_manager(slip.company)
    if slip.status != 'Draft' or not slip.flags.payroll_withdrawal:
        frappe.throw('Only draft slips can be removed during payroll recalculation.')
    token = _deleting.set((slip.doctype, slip.name))
    try:
        slip.delete(ignore_permissions=True)
        if company(): event(slip, 'Payroll recalculation', reason)
    finally: _deleting.reset(token)


def audit_permission(doc, user=None, permission_type=None, ptype=None, **kwargs):
    return bool(is_admin(user) and doc.company == company() and (permission_type or ptype) in ('read', 'report', 'select'))


def audit_query(user=None):
    return 'company=' + frappe.db.escape(company()) if company() and is_admin(user) else '1=0'


def protect_evidence(doc, method=None):
    if not company() or doc.get('company') != company(): return
    from sr_hrms.services.native_transactions import CONFIG
    if doc.doctype in CONFIG and not doc.get('custom_sr_managed'): return
    frappe.throw('Historical evidence cannot be deleted. Use the appropriate reversal workflow.', frappe.PermissionError)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def hr_user_query(doctype, txt, searchfield, start, page_len, filters=None):
    if not is_admin() or not company(): frappe.throw('Only Admin can select deletion delegates.', frappe.PermissionError)
    return frappe.db.sql('''SELECT DISTINCT u.name, u.full_name FROM `tabUser` u
        JOIN `tabHas Role` r ON r.parent=u.name AND r.parenttype='User' AND r.role='HR HRO'
        JOIN `tabEmployee` e ON e.user_id=u.name AND e.company=%s
        WHERE u.enabled=1 AND u.user_type='System User' AND (u.name LIKE %s OR u.full_name LIKE %s)
        ORDER BY u.name LIMIT %s OFFSET %s''',
        (company(), '%'+str(txt or '')+'%', '%'+str(txt or '')+'%', min(50,max(1,cint(page_len))), max(0,cint(start))))

"""Company-configurable, snapshotted TL -> HR approvals for time and roster requests."""
import json
from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.utils import now_datetime
from sr_hrms.services.attendance.rules import require_company_hr_manager, can_submit_employee_request

ACTION = ContextVar('attendance_request_approval_action', default=None)
FIELDS = ['custom_sr_' + k for k in ('approval_mode','approval_stage','approval_tl','approval_tl_by','approval_hr_by','approval_history')]


@contextmanager
def action(doc):
    token = ACTION.set(doc)
    try: yield
    finally: ACTION.reset(token)


def active(doc): return ACTION.get() is doc


def mode(company, doctype):
    key = 'regularization' if doctype == 'Attendance Regularization' else 'roster'
    return frappe.get_cached_doc('Company',company).get(f'custom_sr_{key}_approval') or 'HR only'


def staged(doc): return doc.get('custom_sr_approval_mode') == 'TL then HR'


def guard(doc):
    old = doc.get_doc_before_save()
    if active(doc): return
    for field in FIELDS: doc.set(field, old.get(field) if old else None)
    if old and staged(old) and old.status == 'Pending Approval' and doc.status != old.status:
        frappe.throw('Use the configured approval actions.', frappe.PermissionError)


def history(doc, event, note=None):
    rows = json.loads(doc.get('custom_sr_approval_history') or '[]')
    rows.append(dict(event=event, stage=doc.get('custom_sr_approval_stage'),
                     actor=frappe.session.user, at=str(now_datetime()), note=note or ''))
    doc.custom_sr_approval_history = json.dumps(rows)


def submit(doc):
    if not can_submit_employee_request(doc.employee):
        frappe.throw('You cannot submit for this employee.', frappe.PermissionError)
    selected = mode(doc.company,doc.doctype)
    if selected not in ('HR only','TL then HR'): frappe.throw('Invalid company approval configuration.')
    tl = None
    if selected == 'TL then HR':
        person = frappe.get_doc('Employee',doc.employee)
        manager = person.get('custom_sr_manager') or person.reports_to
        leader = frappe.get_doc('Employee',manager) if manager else None
        tl = leader.user_id if leader else None
        if (not leader or leader.company != doc.company or leader.status != 'Active' or
                leader.name == person.name or not tl or tl == person.user_id or
                not frappe.db.exists('User',{'name':tl,'enabled':1,'user_type':'System User'})):
            frappe.throw('Configure an active reporting manager with an enabled login in this company.')
    doc.custom_sr_approval_mode = selected
    doc.custom_sr_approval_stage = 'TL' if tl else 'HR'
    doc.custom_sr_approval_tl = tl
    doc.custom_sr_approval_tl_by = doc.custom_sr_approval_hr_by = None
    history(doc,'Submitted')


def authorize(doc, expected_stage):
    if not staged(doc):
        require_company_hr_manager(doc.company)
        return
    stage = doc.custom_sr_approval_stage
    if not expected_stage or expected_stage != stage:
        frappe.throw('Approval stage changed. Refresh before reviewing.')
    user = frappe.session.user
    if frappe.db.get_value('Employee',doc.employee,'user_id') == user:
        frappe.throw('You cannot review your own request.',frappe.PermissionError)
    if stage == 'TL':
        if user != doc.custom_sr_approval_tl or not frappe.db.get_value('User',user,'enabled'):
            frappe.throw('Only the snapshotted Team Leader can review this stage.',frappe.PermissionError)
        if not frappe.db.exists('Employee',{'user_id':user,'company':doc.company,'status':'Active'}):
            frappe.throw('The Team Leader must still be active in this company.',frappe.PermissionError)
    elif stage == 'HR':
        require_company_hr_manager(doc.company)
        if user == doc.custom_sr_approval_tl_by:
            frappe.throw('Final HR review must be independent of the TL decision.',frappe.PermissionError)
    else:
        frappe.throw('No pending approval stage.')


def review(doc, expected_stage=None, notes=None, reject=False):
    authorize(doc,expected_stage)
    if staged(doc) and not (notes or '').strip(): frappe.throw('Enter review evidence.')
    history(doc, 'Rejected' if reject else 'Approved',notes)
    if doc.custom_sr_approval_stage == 'TL': doc.custom_sr_approval_tl_by = frappe.session.user
    else: doc.custom_sr_approval_hr_by = frappe.session.user
    final = reject or not staged(doc) or doc.custom_sr_approval_stage == 'HR'
    doc.custom_sr_approval_stage = 'Rejected' if reject else ('Complete' if final else 'HR')
    return final


def tl_read(doc,user):
    return bool(staged(doc) and doc.get('custom_sr_approval_tl') == user and
        frappe.db.exists('Employee',{'user_id':user,'company':doc.company,'status':'Active'}))


def query(user=None, doctype=None):
    from sr_hrms.access.policies import _attendance_employee_query
    user = user or frappe.session.user
    base = _attendance_employee_query(doctype,user)
    if not base: return ''
    # A snapshotted TL can see only the requests assigned to them.
    clause = (f"`tab{doctype}`.custom_sr_approval_mode='TL then HR' AND "
        f"`tab{doctype}`.custom_sr_approval_tl={frappe.db.escape(user)} AND "
        f"EXISTS (SELECT 1 FROM tabEmployee leader WHERE leader.user_id={frappe.db.escape(user)} "
        f"AND leader.company=`tab{doctype}`.company AND leader.status='Active')")
    return f'(({base}) OR ({clause}))'


def regularization_query(user=None,doctype=None): return query(user,'Attendance Regularization')
def roster_query(user=None,doctype=None): return query(user,'Work Schedule Exception')


def permission(doc,user=None,ptype=None,**kwargs):
    from sr_hrms.access.policies import _attendance_employee_has_permission
    user = user or frappe.session.user
    if ptype in ('read','select') and tl_read(doc,user): return True
    if doc.doctype == 'Work Schedule Exception':
        from sr_hrms.access.policies import _is_hr, get_user_company
        if user == 'Administrator' or (_is_hr(user) and get_user_company(user)==doc.company): return True
        if not doc.company or not doc.employee: return False
        own = frappe.db.get_value('Employee',doc.employee,'user_id')==user
        if own and ptype in ('read','select'):
            return staged(doc) or mode(doc.company,doc.doctype)=='TL then HR'
        return bool(own and ptype in ('create','write') and doc.status in (None,'','Draft') and
            mode(doc.company,doc.doctype)=='TL then HR')
    return _attendance_employee_has_permission(doc,user,ptype)

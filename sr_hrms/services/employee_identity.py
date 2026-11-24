"""Employee-scoped login linking; never a general User editing endpoint."""
from contextvars import ContextVar
from html import escape

import frappe

_linking = ContextVar('employee_identity_linking', default=None)


def linking(doc):
    return _linking.get() is getattr(doc, 'native', doc)


def eligible_user(email, employee):
    from sr_hrms.services.employee_access import system_admin, BRIDGE_ROLES
    if email.lower() in {'administrator', 'guest'}:
        frappe.throw('Administrator and Guest cannot be employee logins.', frappe.PermissionError)
    user = frappe.get_doc('User', email, for_update=True)
    if not user.enabled or user.user_type != 'System User':
        frappe.throw('Choose an enabled System User. Login activation requires separate User account permissions.')
    roles = set(frappe.get_roles(email))
    if 'System Manager' in roles and not system_admin():
        frappe.throw('Only System Admin can link a System Manager account.', frappe.PermissionError)
    if frappe.db.exists('Employee', {'user_id': email, 'name': ['!=', employee.name or '']}):
        frappe.throw('This login already belongs to another employee.')
    if roles & (BRIDGE_ROLES - {'Employee HRO'}) and not system_admin():
        frappe.throw('System Admin must review this privileged HRMS login before linking.', frappe.PermissionError)
    return user


@frappe.whitelist(methods=['POST'])
def link_login(employee, email, modified, reason):
    from sr_hrms.services.employee_access import enabled, FIELD, sync_user
    from sr_hrms.services.employee_activation import authorized_employee
    if not enabled():
        frappe.throw('Employee-owned HRMS access must be enabled for this action.')
    reason = str(reason or '').strip()
    if not reason:
        frappe.throw('Enter a reason for changing the employee login.')
    # Company then Employee locks match ordinary employee saves. User lock and
    # duplicate validation serialize mapping against onboarding/bulk sync.
    doc = authorized_employee(employee, lock=True)
    if str(doc.modified) != str(modified):
        frappe.throw('Employee changed. Reload before changing the login.')
    email = str(email or '').strip().lower()
    eligible_user(email, doc)
    old = doc.user_id
    if old == email:
        return {'employee': doc.name, 'user': email, 'modified': str(doc.modified)}
    from sr_hrms.services.employee_access import pending_approvals
    if pending_approvals(old):
        frappe.throw('Reassign pending approvals before changing this employee login.')
    frappe.db.savepoint('employee_login_link')
    token = _linking.set(doc)
    try:
        doc.user_id = email
        doc.custom_sr_login_email = email
        doc.set(FIELD, 'Employee')
        # Invitations belong to a specific identity, not subsequent replacements.
        for field in ('custom_sr_login_invited_on', 'custom_sr_login_invited_by', 'custom_sr_login_invite_queue'):
            doc.set(field, None)
        doc.save()
        if old:
            sync_user(old, '')
        doc.add_comment('Info', 'Login link changed from {0} to {1} by {2}. Reason: {3}. HRMS access reset to Employee; shared User settings unchanged.'.format(
            escape(old or '(none)'), escape(email), escape(frappe.session.user), escape(reason)))
    except Exception:
        frappe.db.rollback(save_point='employee_login_link')
        for identity in (old, email):
            if identity:
                frappe.clear_cache(user=identity)
        raise
    finally:
        _linking.reset(token)
    return {'employee': doc.name, 'user': email, 'modified': str(doc.modified)}

"""Automatic activation and transactional employee login invitations."""
from html import escape
from urllib.parse import urlsplit, urlunsplit

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime, today, validate_email_address
from sr_hrms.single_company import company, is_admin


def independent_status():
    """Separate employment from shared login lifecycle, including legacy sites."""
    return bool(frappe.conf.get('employee_status_independent', 1))


def authorized_employee(name, lock=False):
    from sr_hrms.services.employee_access import system_admin
    if not (is_admin() or 'HR HRO' in frappe.get_roles() or system_admin()):
        frappe.throw('Only HR or Admin may activate employee access.', frappe.PermissionError)
    if not company():
        frappe.throw('Configure the HRMS company first.')
    if lock:
        frappe.get_doc('Company', company(), for_update=True)
    doc = frappe.get_doc('Employee', name, for_update=lock)
    if doc.company != company() or not doc.has_permission('write'):
        frappe.throw('Employee access denied.', frappe.PermissionError)
    return doc


def delivery(doc):
    rows = frappe.get_all('Email Queue', filters={'reference_doctype':'Employee',
        'reference_name':doc.name, 'name':doc.get('custom_sr_login_invite_queue') or ''},
        fields=['status'], limit=1)
    status = rows[0].status if rows else ('Queue missing' if doc.get('custom_sr_login_invited_on') else 'Not Sent')
    if rows:
        status = {'Not Sent':'Queued', 'Error':'Failed'}.get(status, status)
    return dict(email=doc.user_id or doc.get('custom_sr_login_email') or doc.personal_email or doc.company_email,
        invited_on=doc.get('custom_sr_login_invited_on'), delivery=status,
        last_login=frappe.db.get_value('User', doc.user_id, 'last_login') if doc.user_id else None,
        status=doc.custom_sr_status)


@frappe.whitelist()
def status(name):
    return delivery(authorized_employee(name))


def check_user(email, employee):
    if email in ('administrator','guest'):
        frappe.throw('System accounts cannot be invited.')
    if employee.user_id and employee.user_id != email:
        frappe.throw('The linked login cannot be reassigned.')
    if frappe.db.exists('Employee', {'user_id':email,'name':['!=',employee.name]}):
        frappe.throw('This login is linked to another employee.')
    if not frappe.db.exists('User', email):
        return
    user = frappe.get_doc('User', email, for_update=True)
    roles = {row.role for row in user.roles} - {'All','Guest','Desk User'}
    if not user.enabled:
        frappe.throw('This account is disabled. An administrator must review it before activation.')
    if independent_status():
        from sr_hrms.services.employee_identity import eligible_user
        eligible_user(email, employee)
        return
    if user.hro_role != 'Employee HRO' or roles != {'Employee HRO'} or user.user_type != 'System User':
        frappe.throw('Only an Employee HRO account can be reused. Privileged/shared accounts require administrator review.')


@frappe.whitelist(methods=['POST'])
def activate(name, email, modified, resend=0):
    from sr_hrms.services.employee_access import enabled, system_admin
    if (enabled() or independent_status()) and not system_admin():
        frappe.throw('Only System Admin can send login invitations. Employee status can be updated independently.', frappe.PermissionError)
    doc = authorized_employee(name, lock=True)
    if independent_status() and (doc.custom_sr_status not in ('Active', 'On Leave') or not doc.user_id):
        frappe.throw('Save this employee as Active and link an enabled login before sending an invitation.')
    email = str(email or '').strip().lower()
    if any(c in email for c in ',<>') or validate_email_address(email, throw=True) != email:
        frappe.throw('Enter one valid employee login email.')
    if doc.custom_sr_status not in ('Pending Onboarding','Active','On Leave'):
        frappe.throw('Only pending or active employees can receive a login invitation.')
    check_user(email, doc)
    if doc.get('custom_sr_login_invited_on') and not cint(resend):
        if doc.user_id != email:
            frappe.throw('The linked login cannot be reassigned.')
        return delivery(doc)  # Repeated clicks do not create users or rotate tokens.
    if str(doc.modified) != str(modified):
        frappe.throw('Employee changed. Refresh the form before activating access.')
    if doc.get('custom_sr_login_invited_on') and (now_datetime()-get_datetime(doc.custom_sr_login_invited_on)).total_seconds() < 60:
        frappe.throw('Please wait one minute before resending the login invitation.')
    if not frappe.db.exists('Email Account', {'enable_outgoing':1,'default_outgoing':1}):
        frappe.throw('Configure a default outgoing Email Account first.')
    if not doc.date_of_joining or getdate(doc.date_of_joining) > getdate(today()):
        frappe.throw('Login access can be activated on or after the joining date. Confirm the employee joining date first.')
    # All Employee validations and the joining document activation gate run on save.
    # The savepoint also protects direct callers that catch an exception.
    frappe.db.savepoint('employee_activation')
    try:
        doc.custom_sr_login_email = email
        if doc.custom_sr_status == 'Pending Onboarding':
            doc.custom_sr_status = 'Active'
        from sr_hrms.services.joining import employee_activation_guard
        employee_activation_guard(doc)
        doc.flags.skip_activation_invitation = True
        try:
            doc.save()
        finally:
            doc.flags.skip_activation_invitation = False
        doc.reload()
        if doc.user_id != email:
            frappe.throw('Employee login could not be linked. No invitation was sent.')
        queue_invitation(doc, email)
        return delivery(doc)
    except Exception:
        frappe.db.rollback(save_point='employee_activation')
        frappe.clear_cache(user=email)
        raise


def queue_invitation(doc, email):
    """Queue one combined welcome/password email in the caller's transaction."""
    user = frappe.get_doc('User', email)
    from sr_hrms.services.public_links import public_url
    base = public_url()
    generated = urlsplit(user.reset_password(send_email=False))
    public = urlsplit(base)
    link = urlunsplit((public.scheme, public.netloc, generated.path, generated.query, ''))
    instruction = 'Your employee access is ready. Set or reset your password using the secure link below, then sign in. This link expires and can be used only once. If it expires, contact HR for a new invitation.'
    label = 'Set / reset password'
    from sr_hrms.services.company_branding import display_name
    company_label = display_name(doc.company)
    message = f'''<div style="font-family:Arial,sans-serif;line-height:1.6;color:#243746;max-width:600px">
    <h2>Welcome to {escape(company_label)}</h2><p>Dear {escape(doc.employee_name)},</p>
    <p>{instruction}</p><p><strong>Login email:</strong> {escape(email)}</p>
    <p><a href="{escape(link, quote=True)}" style="background:#147d73;color:white;padding:12px 20px;display:inline-block;text-decoration:none">{label}</a></p>
    <p>Do not forward this personal invitation. HR will never ask you to share your password.</p>
    <p>Regards,<br>HR Team</p></div>'''
    previous = frappe.flags.employee_login_invitation
    try:
        frappe.flags.employee_login_invitation = doc.name
        queue = frappe.sendmail(recipients=[email], subject=f'{company_label} | Employee portal access',
            message=message, now=False, reference_doctype='Employee', reference_name=doc.name)
    finally:
        frappe.flags.employee_login_invitation = previous
    queue_name = getattr(queue, 'name', None)
    if not isinstance(queue_name, str):
        queue_name = None
    if not queue_name or not frappe.db.exists('Email Queue', {'name': queue_name,
            'reference_doctype': 'Employee', 'reference_name': doc.name}):
        frappe.throw('Login invitation was not queued. Check outgoing email delivery and retry. No invitation has been recorded.')
    doc.db_set({'custom_sr_login_invited_on':now_datetime(),
        'custom_sr_login_invited_by':frappe.session.user,'custom_sr_login_invite_queue':queue_name})
    doc.add_comment('Info', 'Employee login invitation queued by ' + frappe.session.user)


def invite_on_activation(doc, login_enabled=False):
    """Invite on a real Active transition; never backfill invitations on ordinary saves."""
    from sr_hrms.services.employee_access import enabled
    if enabled() or independent_status():
        return  # Employee status is independent of account activation/mail.
    if (doc.flags.skip_activation_invitation or frappe.flags.in_migrate
            or frappe.flags.in_install or frappe.flags.in_patch):
        return
    old = doc.get_doc_before_save()
    if doc.get('custom_sr_status') != 'Active' or (not login_enabled and old and old.get('custom_sr_status') == 'Active'):
        return
    # NativeEmployee holds the company lock before writing. Read persisted state
    # as well as the form so stale/concurrent saves cannot send a second invite.
    if doc.get('custom_sr_login_invited_on') or frappe.db.get_value('Employee', doc.name, 'custom_sr_login_invited_on'):
        return
    email = doc.user_id
    if not email:
        frappe.throw('Link an enabled employee login before activating this Employee.')
    # HR/admin accounts have their own access lifecycle, not employee invitations.
    if frappe.db.get_value('User', email, 'hro_role') != 'Employee HRO':
        return
    check_user(email, doc)
    if not frappe.db.exists('Email Account', {'enable_outgoing':1, 'default_outgoing':1}):
        frappe.throw('Configure a default outgoing Email Account first.')
    if not doc.date_of_joining or getdate(doc.date_of_joining) > getdate(today()):
        frappe.throw('Login access can be activated on or after the joining date.')
    queue_invitation(doc, email)


def invite_on_login_enabled(user, method=None):
    """An enabled login completes activation only for an already Active employee."""
    if independent_status():
        return  # Enabling a shared login is not consent to send an invitation.
    old = user.get_doc_before_save()
    if not old or old.enabled or not user.enabled or user.get('hro_role') != 'Employee HRO':
        return
    if not company():
        return
    frappe.get_doc('Company', company(), for_update=True)
    name = frappe.db.get_value('Employee', {'user_id': user.name, 'company': company(),
        'custom_sr_status': 'Active'}, 'name')
    if name:
        invite_on_activation(frappe.get_doc('Employee', name, for_update=True), login_enabled=True)

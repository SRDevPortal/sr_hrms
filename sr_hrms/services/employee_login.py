"""Create an Employee HRO-only login as part of a successful employee save."""
from dataclasses import dataclass

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.utils import validate_email_address
from sr_hrms.single_company import company, is_admin, require_admin, _employee_onboarding_user, _employee_sync_user


@dataclass
class CreatedLogin:
    email: str


def provision_user_employee(user, method=None):
    """Create an incomplete staff profile for a new Employee HRO-role account.

    Employee HRO-first onboarding already owns its profile. Never recurse into it,
    invent employment details, or turn administrative accounts into staff.
    User and Employee HRO are saved in the same transaction.
    """
    from sr_hrms.services.employee_access import enabled
    if enabled():
        return
    from sr_hrms.single_company import _native_employee_login
    if _native_employee_login.get() == user.name:
        return  # The native controller is linking this account in this transaction.
    configured = company()
    if (not configured or user.name in {'Administrator', 'Guest'}
            or user.get('hro_role') != 'Employee HRO' or not user.enabled
            or _employee_onboarding_user.get() is user):
        return
    hr_sync = _employee_sync_user.get() is user and 'HR HRO' in frappe.get_roles()
    if "System Manager" not in frappe.get_roles() and not hr_sync:
        require_admin()
    frappe.db.sql('SELECT name FROM `tabUser` WHERE name=%s FOR UPDATE', user.name)
    existing = employee_gateway.get_value('Employee HRO', {'user_id': user.name}, ['name', 'company'], as_dict=True)
    if existing:
        if existing.company != configured:
            frappe.throw(_('This User is already linked to an Employee HRO in another company.'))
        return existing.name
    candidates = employee_gateway.get_all('Employee HRO', filters={'login_email': user.name},
                                 fields=['name', 'company', 'user_id'])
    if candidates:
        if len(candidates) != 1 or candidates[0].company != configured or candidates[0].user_id:
            frappe.throw(_('Review the existing Employee HRO login mapping before creating this User.'))
        employee = employee_gateway.get_doc('Employee HRO', candidates[0].name)
        employee.user_id = user.name
        employee.save(ignore_permissions=True)
        return employee.name
    from sr_hrms.services.employee_codes import code_for_new_profile
    employee = employee_gateway.get_doc({
        'doctype': 'Employee HRO', 'company': configured,
        'employee_code': code_for_new_profile(configured, 'AUTO-EMP-'),
        'status': 'Pending Onboarding', 'first_name': user.first_name,
        'last_name': user.last_name or '', 'login_email': user.name,
        'user_id': user.name,
    }).insert(ignore_permissions=True)
    return employee.name


def validate_employee_login(employee):
    from sr_hrms.services.joining import CONVERTING
    if CONVERTING.get() and employee.status == 'Pending Onboarding' and not employee.user_id and not employee.get('login_email'):
        return
    if not company():
        return
    previous = employee.get_doc_before_save()
    old_user = (previous.user_id or None) if previous else None
    employee.user_id = employee.user_id or None
    from sr_hrms.services.employee_access import enabled
    from sr_hrms.services.employee_identity import linking, eligible_user
    from sr_hrms.services.employee_activation import independent_status
    if (enabled() or independent_status()) and employee.user_id != old_user:
        if linking(employee):
            return  # The locked, company-authorized endpoint validated identity.
        if old_user:
            frappe.throw('Use Change Linked Login to reassign an employee login.')
        from sr_hrms.services.attendance.rules import require_company_hr_manager
        require_company_hr_manager(employee.company)
        eligible_user(employee.user_id, employee) if employee.user_id else None
        employee.login_email = employee.user_id or employee.get('login_email')
        return
    if employee.user_id != old_user:
        sync_user = _employee_sync_user.get()
        hr_sync = (sync_user is not None and employee.user_id == sync_user.name
                   and not old_user and 'HR HRO' in frappe.get_roles())
        if not hr_sync:
            require_admin()
        if old_user:
            frappe.throw(_('An employee login cannot be reassigned from the Employee HRO form.'))
    if employee.user_id:
        email = (employee.get('login_email') or employee.user_id).strip().lower()
        if email != employee.user_id:
            frappe.throw(_('Login Email cannot be changed after the login is linked. Contact Admin HRO.'))
        employee.login_email = email
        return
    email = (employee.get('login_email') or '').strip().lower()
    if not email:
        if employee.is_new():
            frappe.throw(_('Enter Login Email. Saving this employee creates their login automatically.'))
        return  # Existing records without a login may be completed later.
    if any(character in email for character in ',<>') or validate_email_address(email, throw=True) != email:
        frappe.throw(_('Enter one valid Login Email address.'))
    employee.login_email = email
    _check_existing_login(employee)


def _check_existing_login(employee):
    email = employee.login_email
    if email in {'administrator', 'guest'}:
        frappe.throw(_('System accounts cannot be linked to employees.'), frappe.PermissionError)
    if employee_gateway.exists('Employee HRO', {'user_id':email, 'name':['!=',employee.name or '']}):
        frappe.throw(_('This login email is already linked to another employee.'))
    if not employee_gateway.exists('User', email):
        return None
    user = employee_gateway.get_doc('User', email)
    if not user.enabled:
        frappe.throw(_('This login is disabled. Ask Admin HRO to review it before linking.'))
    from sr_hrms.services.employee_access import enabled
    if enabled():
        from sr_hrms.services.employee_identity import eligible_user
        return eligible_user(email, employee)
    from sr_hrms.services.employee_activation import independent_status
    if independent_status():
        from sr_hrms.services.employee_identity import eligible_user
        return eligible_user(email, employee)
    allowed = {'Employee HRO', 'HR HRO', 'Admin HRO'} if is_admin() else {'Employee HRO'}
    if user.get('hro_role') not in allowed or ({row.role for row in user.roles} & {'Employee HRO', 'HR HRO', 'Admin HRO'}) != {user.hro_role}:
        frappe.throw(_('HR HRO can link Employee HRO accounts only. Ask Admin HRO about this login.'), frappe.PermissionError)
    return user


def provision_employee_login(employee):
    if not company() or employee.user_id or not employee.get('login_email'):
        return
    from sr_hrms.services.attendance.rules import require_company_hr_manager
    require_company_hr_manager(employee.company)
    # Serialize attachment to a pre-existing account. User and employee unique
    # keys also protect simultaneous requests that try to create the same email.
    frappe.db.sql('SELECT name FROM `tabUser` WHERE name=%s FOR UPDATE', employee.login_email)
    user = _check_existing_login(employee)
    if not user:
        from sr_hrms.services.employee_activation import independent_status
        from sr_hrms.services.employee_access import enabled
        user = employee_gateway.get_doc({'doctype':'User', 'email':employee.login_email,
            'first_name':employee.first_name, 'last_name':employee.last_name or '',
            'enabled':0 if enabled() or independent_status() else int(employee.status in {'Active','On Leave'}),
            'hro_role':'Employee HRO', 'roles':[{'role':'Employee HRO'}],
            'user_type':'System User', 'send_welcome_email':0})
        token = _employee_onboarding_user.set(user)
        try:
            user.insert(ignore_permissions=True)
        finally:
            _employee_onboarding_user.reset(token)
        employee.flags.created_employee_login = CreatedLogin(user.name)
    employee.db_set('user_id', user.name, update_modified=False)
    frappe.clear_cache(user=user.name)


def load_created_login(employee):
    # This typed value exists only on the save request's in-memory document.
    # It is never stored on Employee HRO, Version or any audit record.
    result = employee.flags.pop('created_employee_login', None)
    if isinstance(result, CreatedLogin):
        employee.set_onload('created_employee_login', {
            'email':result.email})

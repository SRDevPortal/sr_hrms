"""Admin HRO-reviewed backfill of existing employee accounts."""
import frappe
from sr_hrms.services import employee_gateway
from frappe import _

from sr_hrms.services.employee_login import provision_user_employee
from sr_hrms.single_company import company, _employee_sync_user


def eligible_user(user):
    from sr_hrms.services.employee_access import enabled
    if enabled():
        return user.name not in {'Administrator', 'Guest'} and user.enabled and user.user_type == 'System User'
    return (user.name not in {'Administrator', 'Guest'} and user.enabled
            and user.user_type == 'System User'
            and user.get('hro_role') in (None, '', 'Employee HRO')
            and not ({'HR HRO', 'Admin HRO'} & {r.role for r in user.roles}))


def candidate_users():
    """Use the same employee eligibility for interactive and bulk previews."""
    from sr_hrms.services.employee_access import enabled
    if enabled():
        return frappe.get_all('User', filters={'user_type': 'System User', 'enabled': 1,
            'name': ['not in', ['Administrator', 'Guest']]}, pluck='name', order_by='name')
    return frappe.db.sql("""SELECT name FROM `tabUser`
        WHERE enabled=1 AND user_type='System User'
        AND name NOT IN ('Administrator', 'Guest')
        AND COALESCE(hro_role, '') IN ('', 'Employee HRO')
        AND NOT EXISTS (SELECT 1 FROM `tabHas Role` r WHERE r.parent=`tabUser`.name
            AND r.parenttype='User' AND r.role IN ('HR HRO', 'Admin HRO'))
        ORDER BY name""", pluck=True)


def require_sync_admin():
    from sr_hrms.services.employee_access import enabled, system_admin
    if enabled():
        if not system_admin() and 'Admin HRO' not in frappe.get_roles():
            frappe.throw(_('Only System Admin or HRMS Admin can sync users to employees.'), frappe.PermissionError)
    elif frappe.session.user != 'Administrator' and not ({'HR HRO', 'Admin HRO'} & set(frappe.get_roles())):
        frappe.throw(_('Only HR HRO or Admin HRO can sync employees.'), frappe.PermissionError)
    if not company():
        frappe.throw(_('Configure the SR HRMS company before syncing users.'))


@frappe.whitelist(methods=['GET'])
def preview():
    require_sync_admin()
    candidates = candidate_users()
    users = employee_gateway.get_all('User', filters={'name': ['in', candidates]},
                           fields=['name', 'full_name'], order_by='name')
    linked = set(employee_gateway.get_all('Employee HRO', filters={'user_id': ['is', 'set']}, pluck='user_id'))
    return {'users': [user for user in users if user.name not in linked],
            'already_linked': sum(user.name in linked for user in users)}


@frappe.whitelist(methods=['POST'])
def sync(users):
    require_sync_admin()
    if isinstance(users, str):
        users = frappe.parse_json(users)
    if not isinstance(users, list) or not users or len(users) > 100 or any(not isinstance(u, str) for u in users):
        frappe.throw(_('Select between 1 and 100 users to sync.'))
    results = []
    frappe.get_doc('Company', company(), for_update=True)
    for email in sorted(set(users)):
        frappe.db.savepoint('user_employee_sync')
        token = None
        try:
            # Recheck eligibility under the same lock used by automatic onboarding.
            frappe.db.sql('SELECT name FROM `tabUser` WHERE name=%s FOR UPDATE', email)
            if not employee_gateway.exists('User', email):
                results.append({'user': email, 'status': 'skipped', 'reason': _('User no longer exists.')})
                continue
            user = employee_gateway.get_doc('User', email)
            if not eligible_user(user):
                results.append({'user': email, 'status': 'skipped', 'reason': _('User is no longer eligible.')})
                continue
            from sr_hrms.services.employee_access import enabled
            if enabled():
                results.append(sync_shared_user(user))
                continue
            token = _employee_sync_user.set(user)
            if not user.hro_role:
                user.hro_role = 'Employee HRO'
                user.save(ignore_permissions=True)
            if employee_gateway.exists('Employee HRO', {'user_id': email}):
                results.append({'user': email, 'status': 'skipped', 'reason': _('Already linked.')})
                continue
            existing = employee_gateway.exists('Employee HRO', {'login_email': email})
            employee = provision_user_employee(user)
            result = {'user': email, 'status': 'linked' if existing else 'created', 'employee': employee}
            if user.flags.get('hro_missing_photo'):
                result['reason'] = _('Synced without a profile photo because the source file is missing. Re-upload the photo when available.')
            results.append(result)
        except Exception:
            frappe.db.rollback(save_point='user_employee_sync')
            frappe.log_error(title='User to Employee HRO sync failed')
            results.append({'user': email, 'status': 'failed',
                            'reason': _('Could not sync this user. Ask Admin HRO to review the Error Log and existing Employee HRO mapping.')})
        finally:
            if token is not None:
                _employee_sync_user.reset(token)
    return {'results': results,
            'counts': {status: sum(row['status'] == status for row in results)
                       for status in ('created', 'linked', 'skipped', 'failed')}}


def sync_shared_user(user):
    """Attach an identity without saving User or adding cross-app restrictions.

    Caller holds the User lock and a per-row savepoint. Existing employment and
    access are authoritative; repeated sync never updates them from User.
    """
    from sr_hrms.services.employee_codes import code_for_new_profile
    from sr_hrms.services.employee_access import FIELD, system_admin
    matches = frappe.get_all('Employee', filters={'user_id': user.name}, fields=['name', 'company'])
    if matches:
        if len(matches) != 1 or matches[0].company != company():
            frappe.throw(_('This login is linked to an employee outside this HRMS company or has duplicate mappings.'))
        return {'user': user.name, 'status': 'skipped', 'employee': matches[0].name,
                'reason': _('Already linked. Employee details and HRMS access preserved.')}
    roles = {row.role for row in user.roles}
    if 'System Manager' in roles and not system_admin():
        return {'user': user.name, 'status': 'skipped',
                'reason': _('A System Admin must link this system administrator account.')}
    if roles & {'HR HRO', 'Admin HRO'} and not system_admin():
        return {'user': user.name, 'status': 'skipped',
                'reason': _('A System Admin must review this privileged HRMS login.')}
    level = 'Employee'  # New identity links never inherit HRMS administrator access.
    candidates = frappe.get_all('Employee', filters={'custom_sr_login_email': user.name},
                                fields=['name', 'company', 'user_id'])
    if candidates:
        if len(candidates) != 1 or candidates[0].company != company() or candidates[0].user_id:
            frappe.throw(_('Review the existing Employee login mapping before syncing this user.'))
        employee = frappe.get_doc('Employee', candidates[0].name, for_update=True)
        employee.user_id = user.name
        employee.set(FIELD, 'Employee')
        employee.save(ignore_permissions=True)
        status = 'linked'
    else:
        employee = frappe.get_doc(dict(doctype='Employee', company=company(),
            first_name=user.first_name or user.full_name or user.name,
            last_name=user.last_name or '', employee_number=code_for_new_profile(company()),
            user_id=user.name, custom_sr_login_email=user.name, create_user_permission=0,
            custom_sr_status='Pending Onboarding', status='Inactive', **{FIELD: level}))
        employee.insert(ignore_permissions=True)
        status = 'created'
    return {'user': user.name, 'status': status, 'employee': employee.name}

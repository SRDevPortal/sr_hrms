"""Frozen, company-scoped request routing; legacy HR approval is the default."""
import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.services.attendance.rules import require_company_hr_manager


def valid_user(user, company):
    if not user or not frappe.db.exists('User', {'name': user, 'enabled': 1, 'user_type': 'System User'}):
        return False
    if user == 'Administrator':
        return True
    from sr_hrms.access.policies import get_user_company, get_payroll_user_company
    return (get_user_company(user) == company or get_payroll_user_company(user) == company or bool(employee_gateway.exists('Employee HRO',
        {'company': company, 'user_id': user, 'status': ['in', ['Active', 'On Leave']]})))


def routing(employee, company, mode, named=None, fallback=None, allow_self=False, staff=None):
    person = employee_gateway.get_doc('Employee HRO', employee)
    if person.company != company:
        frappe.throw('Employee must belong to this company.')
    if mode in ('Existing HR Approval', 'HR'):
        return dict(mode='HR', primary=None, fallback=None, allow_self=bool(allow_self))
    roles = set(frappe.get_roles(person.user_id)) if person.user_id else set()
    primary = staff if staff and roles.intersection({'HR HRO', 'HR Manager HRO', 'Admin HRO'}) else named
    if not primary and mode == 'Reporting Manager':
        manager = person.get('reports_to') or person.get('reporting_manager')
        primary = employee_gateway.get_value('Employee HRO', manager, 'user_id') if manager else None
    candidates = [u for u in (primary, fallback) if valid_user(u, company)
                  and (allow_self or u != person.user_id)]
    if not candidates:
        frappe.throw('No eligible approver is configured. Set an enabled manager or fallback; self approval is disabled.')
    return dict(mode='Named', primary=candidates[0], fallback=next((u for u in candidates[1:] if u != candidates[0]), None), allow_self=bool(allow_self))


def freeze_leave_routing(doc):
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(doc.company, doc.from_date, doc.employee)
    if not policy or policy.get('leave_approval_mode') in (None, '', 'Existing HR Approval'):
        return
    values = routing(doc.employee, doc.company, policy.leave_approval_mode, policy.leave_named_approver,
                     policy.leave_fallback_approver, policy.leave_allow_self_approval, policy.staff_leave_approver)
    doc.custom_sr_policy_approver = values['primary']
    doc.custom_sr_policy_fallback = values['fallback']
    doc.custom_sr_policy_self_approval = values['allow_self']
    doc.custom_sr_approval_policy = policy.name


def is_routed_reviewer(doc, user=None):
    user = user or frappe.session.user
    return bool(doc.get('custom_sr_approval_policy') and user in
        (doc.get('custom_sr_policy_approver'), doc.get('custom_sr_policy_fallback'))
        and valid_user(user, doc.company)
        and (doc.get('custom_sr_policy_self_approval') or
             employee_gateway.get_value('Employee HRO', doc.employee, 'user_id') != user))


def require_leave_reviewer(doc):
    if not doc.get('custom_sr_approval_policy'):
        return require_company_hr_manager(doc.company)
    if not is_routed_reviewer(doc):
        frappe.throw('Only the assigned approver or backup can review this request.', frappe.PermissionError)


def request_changed(doc, method=None):
    from sr_hrms.services.people_notifications import request_changed as existing
    old = doc.get_doc_before_save()
    if (doc.doctype != 'Leave Application' or not doc.get('custom_sr_approval_policy')
            or doc.status != 'Pending Approval' or not old or old.status == doc.status):
        return existing(doc, method)
    from sr_hrms.services.request_notifications import notify
    notify(doc, f'{doc.doctype}:{doc.name}:{doc.status}',
           [doc.custom_sr_policy_approver, doc.custom_sr_policy_fallback],
           'Leave Application awaiting approval',
           f'{doc.employee_name or doc.employee}: {doc.from_date} to {doc.to_date}.')


def reminder_recipients(doctype, name, default):
    if doctype != 'Leave Application':
        return default
    row = frappe.db.get_value('Leave Application', name,
        ['custom_sr_approval_policy', 'custom_sr_policy_approver', 'custom_sr_policy_fallback'], as_dict=True)
    if not row or not row.custom_sr_approval_policy:
        return default
    return list(filter(None, (row.custom_sr_policy_approver, row.custom_sr_policy_fallback)))


@frappe.whitelist()
def can_review_leave(name):
    doc = frappe.get_doc('Leave Application', name)
    doc.check_permission('read')
    if doc.get('custom_sr_approval_policy'):
        return is_routed_reviewer(doc)
    from sr_hrms.access.policies import get_user_company
    return frappe.session.user == 'Administrator' or get_user_company() == doc.company

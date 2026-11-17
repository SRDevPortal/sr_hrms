"""Opt-in, site-local request notification routing; never changes approval rights."""
import json
import frappe
from frappe.utils import cint

REQUEST_TYPES = {'Leave Application', 'Holiday Work Request', 'Attendance Request',
                 'Short Leave Request', 'Attendance Permission Request', 'Early Departure Request', 'Overtime Approval',
                 'Attendance Regularization', 'Employee Profile Change Request'}


def settings():
    return frappe.get_cached_doc('HR Email Settings')


def relevant(settings_doc):
    return settings_doc.get('request_notification_mode') == 'Relevant reviewers'


def recipients(doc, legacy):
    cfg = settings()
    if not relevant(cfg):
        return list(dict.fromkeys(filter(None, legacy)))
    from sr_hrms.services.policy_approvals import valid_user
    from sr_hrms.services import employee_gateway as gateway
    rules = json.loads(doc.get('rules_snapshot') or '{}')
    named_leave = bool(doc.get('custom_sr_approval_policy'))
    named = named_leave or rules.get('mode') == 'Named'
    primary = doc.get('custom_sr_policy_approver') if named_leave else doc.get('approver')
    backup = doc.get('custom_sr_policy_fallback') if named_leave else doc.get('fallback_approver')
    allow_self = doc.get('custom_sr_policy_self_approval') if named_leave else rules.get('allow_self', False)
    own = gateway.get_value('Employee HRO', doc.employee, 'user_id')
    eligible = lambda u: bool(u and valid_user(u, doc.company) and (allow_self or u != own))
    if named:
        # A disabled primary hands off to its frozen fallback, never unrelated HR.
        users = [primary] if eligible(primary) else [backup]
        if cint(cfg.get('request_notify_backup')):
            users.append(backup)
    else:
        configured = (cfg.get('request_hr_recipients') or '').splitlines()
        users = [u.strip() for u in configured if u.strip()] or gateway.get_all(
            'User', filters={'enabled': 1, 'hro_role': 'HR HRO'}, pluck='name')
        users = [u for u in users if u == 'Administrator' or set(frappe.get_roles(u)) & {'HR HRO', 'Admin HRO', 'HR Manager HRO'}]
    return list(dict.fromkeys(u for u in users if eligible(u)))


def email_enabled(doc, reminder=False):
    cfg = settings()
    if not relevant(cfg):
        return True
    field = 'request_reminder_email' if reminder else (
        'request_pending_email' if doc.status == 'Pending Approval' else 'request_outcome_email')
    return bool(cint(cfg.get(field)))


def notify(doc, key, users, subject, message, reminder=False):
    from sr_hrms.services.people_notifications import send_once
    if doc.status == 'Pending Approval':
        users = recipients(doc, users)
    for user in set(filter(None, users)):
        send_once(key, user, subject, message, doc, send_email=email_enabled(doc, reminder))

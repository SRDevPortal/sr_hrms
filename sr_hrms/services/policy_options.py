"""Validation for opt-in rules. Disabled controls do not alter calculations."""
import frappe
from sr_hrms.services.policy_math import number

OPTION_FIELDS = ('assignment_only probation_credit_enabled probation_leave_type probation_monthly_credit '
    'confirmed_monthly_credit probation_transition probation_service_months probation_partial_month '
    'probation_transition_month probation_credit_timing monthly_lapse_scope ed_enabled ed_monthly_count '
    'ed_monthly_minutes ed_max_minutes ed_attendance_treatment ed_approval_mode ed_approver ed_fallback_approver '
    'ed_allow_self_approval ot_payroll_enabled ot_approval_mode ot_min_minutes ot_max_minutes ot_round_minutes '
    'ot_rounding ot_allow_off_days ot_allow_with_benefit leave_approval_mode leave_named_approver '
    'leave_fallback_approver leave_allow_self_approval staff_leave_approver holiday_shift_type '
    'holiday_expected_hours off_quota_enabled off_quota_count').split()


def effective_options(doc):
    """Ignore dormant defaults when comparing a pre-upgrade policy version."""
    values = {}
    from sr_hrms.services.attendance_permission import FIELDS
    if doc.get('ap_enabled'):
        values.update({k: doc.get(k) for k in FIELDS})
    for toggle, prefix in [('probation_credit_enabled', 'probation_'), ('ed_enabled', 'ed_'),
                           ('ot_payroll_enabled', 'ot_'), ('off_quota_enabled', 'off_quota_')]:
        if doc.get(toggle):
            values.update({k: doc.get(k) for k in OPTION_FIELDS if k.startswith(prefix)})
            if prefix == 'probation_':
                values['confirmed_monthly_credit'] = doc.get('confirmed_monthly_credit')
    if doc.get('leave_approval_mode') not in (None, '', 'Existing HR Approval'):
        values.update({k: doc.get(k) for k in OPTION_FIELDS if k.startswith('leave_') or k == 'staff_leave_approver'})
    if doc.get('holiday_shift_type'):
        values.update(holiday_shift_type=doc.holiday_shift_type, holiday_expected_hours=doc.holiday_expected_hours)
    if doc.get('unused_leave_policy') == 'Monthly Lapse':
        values['monthly_lapse_scope'] = doc.get('monthly_lapse_scope') or 'All Remaining Balance'
    for event in ('holiday', 'weekly_off'):
        for size in ('full', 'half'):
            field = event + '_' + size + '_benefit_hours'
            if doc.get(field): values[field] = doc.get(field)
    from sr_hrms.services.overtime_policy import FIELDS
    values.update({k:doc.get(k) for k in FIELDS if not k.startswith('ot_monthly_') or doc.get('ot_monthly_enabled')})
    values['ot_approval_stages'] = [(r.stage_label,r.approver_mode,r.named_user,r.fallback_user)
                                   for r in doc.get('ot_approval_stages') or []]
    from sr_hrms.services.optional_work_policies import FIELDS
    from sr_hrms.services.attendance.automation_policy import options
    values.update(options(doc))
    from sr_hrms.services.rotational_off import FIELDS as ROTATION_FIELDS
    if doc.get('rotation_enabled'):
        values.update({k:doc.get(k) for k in ROTATION_FIELDS})
    for toggle, prefix in [('short_leave_enabled', 'sl_'), ('weekday_premium_enabled', 'premium_')]:
        if doc.get(toggle):
            values[toggle] = 1
            values.update({k: doc.get(k) for k in FIELDS if k.startswith(prefix)})
    return values


def bounded(doc, name, low, high, integer=False):
    try:
        value = number(doc.get(name) or 0)
        if not low <= value <= high or (integer and value != int(value)):
            raise ValueError()
    except (ValueError, ArithmeticError):
        frappe.throw(f'{doc.meta.get_label(name)} must be between {low} and {high}' + (' (whole number).' if integer else '.'))


def validate_options(doc):
    from sr_hrms.services.attendance_permission import validate_policy
    validate_policy(doc)
    from sr_hrms.services.rotational_off import validate_policy
    validate_policy(doc)
    from sr_hrms.services.attendance.automation_policy import validate as validate_attendance_mode
    validate_attendance_mode(doc)
    from sr_hrms.services.optional_work_policies import validate
    validate(doc)
    from sr_hrms.services.overtime_policy import validate as validate_overtime
    validate_overtime(doc)
    if doc.get('comp_off_credit_mode') not in (None, '', 'Automatic from Attendance', 'Application + HR Approval', 'Attendance + HR Approval'):
        frappe.throw('Choose a valid Comp-off Credit Mode.')
    from sr_hrms.services.hr_policy import benefit_thresholds
    for prefix, event in [('holiday', 'Holiday'), ('weekly_off', 'Weekly Off')]:
        for size in ('full', 'half'):
            bounded(doc, prefix + '_' + size + '_benefit_hours', 0, 24)
        full, half = benefit_thresholds(doc, event)
        if not 0 < half <= full:
            frappe.throw(f'{event} benefit hours must satisfy 0 < half-day hours <= full-day hours, including inherited values.')
    if doc.get('probation_credit_enabled'):
        # Entitlements live on the linked Leave Policy, not on this form.
        policy = frappe.get_doc('Leave Policy', doc.leave_policy)
        if not any(r.leave_type == doc.probation_leave_type for r in policy.leave_policy_details):
            frappe.throw('Choose a probation leave type included in the linked Leave Policy.')
        if not policy.enable_monthly_accrual:
            frappe.throw('Enable monthly accrual on the linked Leave Policy first.')
        bounded(doc, 'probation_monthly_credit', 0, 31)
        bounded(doc, 'confirmed_monthly_credit', 0, 31)
        bounded(doc, 'probation_service_months', 1, 120, True)
    if doc.get('ed_enabled'):
        bounded(doc, 'ed_monthly_count', 1, 31, True)
        bounded(doc, 'ed_monthly_minutes', 1, 44640)
        bounded(doc, 'ed_max_minutes', 1, 1439)
        if doc.ed_max_minutes > doc.ed_monthly_minutes:
            frappe.throw('Per-request ED limit cannot exceed the monthly allowance.')
        if doc.ed_approval_mode == 'Named User' and not doc.ed_approver:
            frappe.throw('Select a named ED approver.')
    if doc.get('ot_payroll_enabled'):
        for name in ('ot_min_minutes', 'ot_max_minutes'):
            bounded(doc, name, 0, 1440)
        bounded(doc, 'ot_round_minutes', 1, 1440, True)
        if doc.ot_max_minutes and doc.ot_max_minutes < doc.ot_min_minutes:
            frappe.throw('OT cap cannot be less than minimum OT.')
    if doc.get('leave_approval_mode') == 'Named User' and not doc.leave_named_approver:
        frappe.throw('Select a named leave approver.')
    if doc.get('holiday_shift_type'):
        if frappe.db.get_value('Shift Type', doc.holiday_shift_type, 'company') != doc.company:
            frappe.throw('Holiday shift must belong to this company.')
        bounded(doc, 'holiday_expected_hours', .01, 24)
    if doc.get('off_quota_enabled'):
        bounded(doc, 'off_quota_count', 0, 31, True)
    for field in ('leave_named_approver', 'leave_fallback_approver', 'staff_leave_approver', 'ed_approver', 'ed_fallback_approver'):
        if doc.get(field):
            from sr_hrms.services.policy_approvals import valid_user
            if not valid_user(doc.get(field), doc.company):
                frappe.throw('Approvers must be enabled system users belonging to this company.')

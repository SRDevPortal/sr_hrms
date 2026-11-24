"""Opt-in policy decisions; never infer a company's business rules by its name."""
import math
import frappe
from frappe.utils import flt, getdate

WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
FIELDS = ('short_leave_enabled sl_allow_midday sl_leave_type sl_free_count sl_threshold_minutes sl_free_threshold_minutes sl_max_minutes '
          'sl_short_days sl_long_days sl_long_counts sl_insufficient_balance sl_approval_mode '
          'sl_approver sl_fallback_approver sl_allow_self_approval weekday_premium_enabled '
          'premium_weekdays premium_multiplier premium_overlap premium_full_hours premium_half_hours premium_requires_full_week').split()


def premium_day(policy, day):
    return bool(policy and policy.get('weekday_premium_enabled') and
                WEEKDAYS[getdate(day).weekday()] in (policy.get('premium_weekdays') or '').split())


def validate(policy):
    def bounded(key, low, high, whole=False):
        value = flt(policy.get(key))
        if not math.isfinite(value) or not low <= value <= high or (whole and value != int(value)):
            frappe.throw(f'{key} must be between {low} and {high}.')
    if policy.get('short_leave_enabled'):
        bounded('sl_free_count', 0, 31, True)
        bounded('sl_threshold_minutes', 1, 1440)
        bounded('sl_free_threshold_minutes', 0, flt(policy.sl_threshold_minutes))
        bounded('sl_max_minutes', flt(policy.sl_threshold_minutes), 1440)
        bounded('sl_short_days', 0, 1)
        bounded('sl_long_days', flt(policy.sl_short_days), 1)
        if policy.sl_long_counts not in ('Yes', 'No'):
            frappe.throw('Choose whether long short-leave requests consume the monthly allowance.')
        if policy.sl_insufficient_balance not in ('Unpaid', 'Reject'):
            frappe.throw('Choose Unpaid or Reject for insufficient short-leave balance.')
        if not any(r.leave_type == policy.sl_leave_type for r in frappe.get_doc('Leave Policy', policy.leave_policy).leave_policy_details):
            frappe.throw('Short-leave deduction type must be included in the linked Leave Policy.')
        if policy.sl_approval_mode not in ('HR', 'Reporting Manager', 'Named User'):
            frappe.throw('Choose a short-leave approval mode.')
        if policy.sl_approval_mode == 'Named User' and not policy.sl_approver:
            frappe.throw('Select a short-leave approver.')
        from sr_hrms.services.policy_approvals import valid_user
        for name in ('sl_approver', 'sl_fallback_approver'):
            if policy.get(name) and not valid_user(policy.get(name), policy.company):
                frappe.throw('Short-leave approvers must be enabled users in this company.')
    if policy.get('weekday_premium_enabled'):
        days = (policy.get('premium_weekdays') or '').split()
        if policy.get('premium_requires_full_week') and days != ['Sunday']:
            frappe.throw('Full-week eligibility requires Sunday as the only recurring premium weekday.')
        if not days or len(days) != len(set(days)) or any(d not in WEEKDAYS for d in days):
            frappe.throw('Choose unique English weekday names for the recurring premium.')
        bounded('premium_multiplier', 1, 100)
        bounded('premium_full_hours', .01, 24)
        bounded('premium_half_hours', .01, flt(policy.premium_full_hours))
        if policy.premium_overlap not in ('Highest Pay Only', 'Calendar Benefit First', 'Weekday Premium First'):
            frappe.throw('Choose a weekday premium overlap rule.')
        if policy.premium_overlap == 'Highest Pay Only':
            values = [policy.get(k) or policy.comp_off_benefit for k in ('holiday_benefit', 'weekly_off_benefit')]
            values += [r.get(k) for r in policy.get('employment_benefits') or [] for k in ('holiday_benefit', 'weekly_off_benefit')]
            if 'Comp-off leave' in values:
                frappe.throw('Highest Pay Only cannot compare cash with comp-off. Choose explicit calendar or weekday priority.')


def short_leave_charge(minutes, occupied, rules):
    """Submission order reserves slots; later approvals never reprice earlier requests."""
    if not math.isfinite(minutes) or not 0 < minutes <= rules['max_minutes']:
        frappe.throw('Short leave exceeds the configured maximum duration.')
    long = minutes > rules['threshold']
    free_threshold = rules.get('free_threshold') or rules['threshold']
    within_free = minutes <= free_threshold
    slot = occupied < rules['free_count'] and (within_free or (long and rules['long_counts']))
    days = rules['long_days'] if long else 0 if slot and within_free else rules['short_days']
    return int(slot), days

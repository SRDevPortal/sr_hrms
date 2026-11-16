"""Configuration validation and salary-basis rates for effective HR policies."""
import calendar
import frappe
from frappe.utils import getdate, flt
from sr_hrms.services.policy_math import number

FIELDS = ('ot_eligibility_mode ot_normal_hours ot_weekly_off_hours ot_holiday_hours '
          'ot_break_treatment ot_break_allocation ot_late_treatment ot_salary_basis ot_divisor_mode '
          'ot_fixed_days ot_hour_divisor ot_multiplier ot_weekly_off_multiplier ot_holiday_multiplier '
          'ot_allow_self_approval weekly_off_shift_type ot_monthly_enabled ot_monthly_hours '
          'ot_monthly_condition ot_monthly_payment').split()


def validate(doc):
    choices = dict(ot_eligibility_mode=('After Shift End','After Worked Hours','After Shift End and Worked Hours'),
        ot_break_treatment=('Exclude Breaks','Count Toward Threshold'),
        ot_break_allocation=('Reduce Overtime First','Before Overtime'),
        ot_late_treatment=('Allow','Disallow When Late'),
        ot_salary_basis=('Basic','Monthly Gross','Monthly TCTC'),
        ot_divisor_mode=('Calendar Days','Fixed Days'),
        ot_approval_mode=('HR Approval Required','Recorded Attendance','Approval Chain'))
    for key, values in choices.items():
        if doc.get(key) and doc.get(key) not in values:
            frappe.throw('Invalid ' + doc.meta.get_label(key))
    from sr_hrms.services.policy_options import bounded
    if doc.get('ot_monthly_enabled'):
        bounded(doc, 'ot_monthly_hours', 0, 744)
        if doc.get('ot_monthly_condition') not in ('More Than','At Least') or doc.get('ot_monthly_payment') not in ('All Approved Hours','Excess Hours Only'):
            frappe.throw('Choose a valid monthly OT threshold condition and payment mode.')
    for key in ('ot_normal_hours','ot_weekly_off_hours','ot_holiday_hours'):
        bounded(doc,key,0,24)
    # Nullable new fields on an unmigrated policy inherit legacy defaults.
    for key, low, high in [('ot_fixed_days',1,366),('ot_hour_divisor',.01,24),
                         ('ot_multiplier',.01,100),('ot_weekly_off_multiplier',0,100),('ot_holiday_multiplier',0,100)]:
        if doc.get(key) is not None:
            bounded(doc,key,low,high)
    if doc.get('weekly_off_shift_type') and frappe.db.get_value('Shift Type',doc.weekly_off_shift_type,'company') != doc.company:
        frappe.throw('Weekly-off shift must belong to this company.')
    if doc.ot_approval_mode == 'Approval Chain':
        rows = doc.get('ot_approval_stages') or []
        if not rows:
            frappe.throw('Add at least one OT approval stage.')
        labels=set()
        from sr_hrms.services.policy_approvals import valid_user
        for row in rows:
            label=(row.stage_label or '').strip()
            if not label or label in labels or row.approver_mode not in ('Named User','Reporting Manager','HR'):
                frappe.throw('OT stages need unique names and valid approver types.')
            labels.add(label)
            if row.approver_mode == 'Named User' and not row.named_user:
                frappe.throw('Select a named user for ' + label)
            if row.approver_mode == 'HR' and (row.named_user or row.fallback_user):
                frappe.throw('HR stages use company HR managers. Use Named User to configure a specific HR reviewer or fallback.')
            for user in (row.named_user,row.fallback_user):
                if user and not valid_user(user,doc.company):
                    frappe.throw('OT approvers must be enabled system users in this company.')


def hourly_rate(policy, context, day, event):
    if not policy or not policy.get('ot_payroll_enabled'):
        frappe.throw('Policy Rate requires an active OT policy on the work date.')
    basis=policy.get('ot_salary_basis') or 'Monthly Gross'
    monthly=number(context.get({'Basic':'basic','Monthly Gross':'monthly_gross','Monthly TCTC':'annual_ctc'}[basis]) or 0)
    if basis == 'Monthly TCTC': monthly /= 12
    divisor=number(policy.get('ot_fixed_days') or 30) if policy.get('ot_divisor_mode') == 'Fixed Days' else number(calendar.monthrange(getdate(day).year,getdate(day).month)[1])
    hours=number(policy.get('ot_hour_divisor') or 8)
    multiplier=number(policy.get({'Weekly Off':'ot_weekly_off_multiplier','Holiday':'ot_holiday_multiplier'}.get(event,'ot_multiplier')) or policy.get('ot_multiplier') or 1)
    if monthly <= 0 or divisor <= 0 or hours <= 0 or multiplier <= 0:
        frappe.throw('OT rate requires positive salary, divisors and multiplier.')
    return float(monthly/divisor/hours*multiplier), dict(policy=policy.name, salary_basis=basis,
        monthly_salary=float(monthly),month_divisor=float(divisor),hour_divisor=float(hours),multiplier=float(multiplier))

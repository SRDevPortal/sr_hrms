"""Effective-dated rules. No active version means existing company rules apply."""
from contextlib import contextmanager
from contextvars import ContextVar
import calendar
import json
import frappe
from frappe.utils import getdate, flt, add_months, add_days, today


_empty_policy_company = ContextVar('empty_policy_company', default=None)


@contextmanager
def preview_policy_scope(company):
    """Avoid per-day policy lookups only for an empty company in this read-only preview."""
    if (frappe.db.exists('HR Policy Assignment', dict(company=company, status='Active'))
            or frappe.db.exists('HR Policy Settings', dict(company=company, status='Active'))):
        yield
        return
    token = _empty_policy_company.set(company)
    try:
        yield
    finally:
        _empty_policy_company.reset(token)


def policy_for(company, day, employee=None):
    if company and _empty_policy_company.get() == company:
        return None
    if employee:
        from sr_hrms.services.policy_assignment import assigned_policy
        assigned = assigned_policy(company, employee, getdate(day))
        if assigned:
            return assigned
    names = frappe.get_all("HR Policy Settings", filters={"company": company, "status": "Active",
        "assignment_only": 0,
        "effective_from": ["<=", getdate(day)]}, order_by="effective_from desc", pluck="name", limit_page_length=1)
    return frappe.get_doc("HR Policy Settings", names[0]) if names else None


def leave_rule(company, day, leave_type, fallback=None, leave_policy=None, employee=None):
    policy = policy_for(company, day, employee)
    if policy and (not leave_policy or policy.leave_policy == leave_policy):
        for row in json.loads(policy.snapshot or "[]"):
            if row["leave_type"] == leave_type:
                return frappe._dict(row)
    return fallback


def daily_rate(assignment, day, policy):
    basis = policy.daily_salary_basis if policy else "Monthly Gross"
    monthly = flt(assignment.get("monthly_basic_pay")) if basis == "Basic" else flt(assignment.monthly_gross or assignment.base_salary)
    if basis == 'Monthly TCTC':
        monthly = flt(assignment.get('annual_ctc')) / 12
    divisor = flt(policy.fixed_days) if policy and policy.daily_divisor == "Fixed Days" else calendar.monthrange(getdate(day).year, getdate(day).month)[1]
    if divisor <= 0 or monthly <= 0:
        frappe.throw("Daily pay requires a positive salary and divisor.")
    return monthly / divisor, f"{basis} {monthly} / {divisor} days"


def benefit_thresholds(policy, event, attendance_policy=None):
    """Day-type overrides inherit the shared values when blank/zero."""
    if not policy:
        return flt(attendance_policy.minimum_hours_present), flt(attendance_policy.minimum_hours_half_day)
    prefix = {'Holiday': 'holiday', 'Weekly Off': 'weekly_off'}.get(event)
    full, half = flt(policy.full_day_hours), flt(policy.half_day_hours)
    if prefix:
        full = flt(policy.get(prefix + '_full_benefit_hours')) or full
        half = flt(policy.get(prefix + '_half_benefit_hours')) or half
    return full, half


def comp_expiry(company, work_date, employee=None):
    policy = policy_for(company, work_date, employee)
    mode = policy.get('comp_off_expiry_mode') if policy else None
    if mode == 'No Expiry':
        return None
    expiry = (add_days(work_date, policy.comp_off_days) if mode == 'Days'
              else add_months(work_date, policy.comp_off_months if policy else 3))
    return expiry if not policy or policy.expiry_inclusive else add_days(expiry, -1)


def compensation_rule(policy, event, employment_type=None, fallback='Comp-off leave'):
    """One deterministic decision. Blank overrides inherit; legacy policies retain 2x."""
    if not policy:
        return frappe._dict(benefit=fallback, multiplier=2, ordinary_pay_included=1)
    field = 'holiday_benefit' if event == 'Holiday' else 'weekly_off_benefit' if event == 'Weekly Off' else None
    benefit = (policy.get(field) if field else None) or policy.comp_off_benefit
    multiplier = flt(policy.get('total_pay_multiplier') or 2)
    for row in policy.get('employment_benefits') or []:
        if row.employment_type == employment_type:
            benefit = (row.get(field) if field else None) or benefit
            multiplier = flt(row.get('total_pay_multiplier') or multiplier)
            break
    included = policy.get('ordinary_pay_included')
    return frappe._dict(benefit=benefit, multiplier=multiplier,
                        ordinary_pay_included=1 if included is None else int(included))


def additional_compensation(rate, days, rule):
    return flt(flt(rate) * flt(days) * (rule.multiplier - rule.ordinary_pay_included), 2)

"""Effective-dated rules. No active version means existing company rules apply."""
import calendar
import json
import frappe
from frappe.utils import getdate, flt, add_months, add_days, today


def policy_for(company, day):
    names = frappe.get_all("HR Policy Settings HRO", filters={"company": company, "status": "Active",
        "effective_from": ["<=", getdate(day)]}, order_by="effective_from desc", pluck="name", limit_page_length=1)
    return frappe.get_doc("HR Policy Settings HRO", names[0]) if names else None


def leave_rule(company, day, leave_type, fallback=None, leave_policy=None):
    policy = policy_for(company, day)
    if policy and (not leave_policy or policy.leave_policy == leave_policy):
        for row in json.loads(policy.snapshot or "[]"):
            if row["leave_type"] == leave_type:
                return frappe._dict(row)
    return fallback


def daily_rate(assignment, day, policy):
    basis = policy.daily_salary_basis if policy else "Monthly Gross"
    monthly = flt(assignment.get("monthly_basic_pay")) if basis == "Basic" else flt(assignment.monthly_gross or assignment.base_salary)
    divisor = flt(policy.fixed_days) if policy and policy.daily_divisor == "Fixed Days" else calendar.monthrange(getdate(day).year, getdate(day).month)[1]
    if divisor <= 0 or monthly <= 0:
        frappe.throw("Daily pay requires a positive salary and divisor.")
    return monthly / divisor, f"{basis} {monthly} / {divisor} days"


def comp_expiry(company, work_date):
    policy = policy_for(company, work_date)
    expiry = add_months(work_date, policy.comp_off_months if policy else 3)
    return expiry if not policy or policy.expiry_inclusive else add_days(expiry, -1)

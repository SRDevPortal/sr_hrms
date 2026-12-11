"""Company-scoped payroll decisions. Never cache policy state across sites."""
import frappe
from frappe.utils import getdate, flt, add_months, get_first_day, add_days
from sr_hrms.services import employee_gateway as gateway


def tds_amount(assignment, profile, share=1):
    mode = assignment.get('tds_override_method') or 'Automatic'
    if mode == 'Not Applicable':
        return 0
    if mode == 'Fixed Monthly Amount':
        return flt(assignment.get('tds_override_amount')) * share
    return flt(profile.get('tds_monthly_amount')) if profile.get('tds_applicable') else 0


def esi_wages(employee, company, day, current_wages, settings):
    if settings.get('esi_coverage_mode') == 'Current Salary':
        return current_wages
    from sr_hrms.services.payroll import get_salary_assignment_segments
    start = esi_period_start(employee, company, day, settings)
    segments = get_salary_assignment_segments(employee, company, start, day)
    # The lowest covered-period salary retains eligibility after a raise. Rates
    # and ceilings remain in the employee's effective, configurable Payroll Rule.
    return min(flt(s.assignment.monthly_gross or s.assignment.base_salary) for s in segments)


def esi_period_start(employee, company, day, settings):
    day = getdate(day)
    month = int(settings.get('esi_period_start_month') or 4)
    duration = int(settings.get('esi_period_months') or 6)
    start = day.replace(year=day.year if day.month >= month else day.year-1, month=month, day=1)
    while getdate(add_months(start, duration)) <= day:
        start = getdate(add_months(start, duration))
    joined = gateway.get_value('Employee HRO', employee, 'current_company_joining_date')
    start = max(start, getdate(joined)) if joined else start
    return start


def preview_esi_wages(assignment, settings):
    """Overlay a proposed revision on the same historical coverage used by payroll."""
    current = flt(assignment.monthly_gross)
    if settings.get('esi_coverage_mode') == 'Current Salary':
        return current
    day = getdate(assignment.from_date)
    start = esi_period_start(assignment.employee, assignment.company, day, settings)
    if start >= day:
        return current
    rows = gateway.get_all('Salary Structure Assignment', filters={
        'employee': assignment.employee, 'company': assignment.company,
        'status': ['in', ['Active', 'Approved']], 'from_date': ['<', day]},
        fields=['from_date', 'to_date'], order_by='from_date asc', limit_page_length=0)
    history = [r for r in rows if not r.to_date or getdate(r.to_date) >= start]
    if not history:
        return current  # Initial assignment, with no covered-period salary history.
    from sr_hrms.services.payroll import get_salary_assignment_segments
    history_start = max(start, min(getdate(r.from_date) for r in history))
    segments = get_salary_assignment_segments(assignment.employee, assignment.company,
        history_start, add_days(day, -1))
    return min([current] + [flt(s.assignment.monthly_gross or s.assignment.base_salary) for s in segments])


def deduction_sources(structure, company, day, settings):
    from sr_hrms.services.payroll_rules import approved_rule
    approved, legacy = {}, {}
    for row in structure.deductions:
        if row.rule_mode == 'Approved Payroll Rule':
            code = approved_rule(company, row.salary_component, day).template_code
            kind = 'PF' if code == 'EPF_EMPLOYEE' else 'TDS' if code in ('TDS','TDS_NEW','TDS_OLD') else None
            if kind:
                approved.setdefault(kind, []).append(row.salary_component)
        else:
            component = gateway.get_doc('Salary Component', row.salary_component)
            kind = 'PF' if component.is_pf else 'TDS' if component.is_tds else None
            if kind:
                legacy.setdefault(kind, []).append(row.salary_component)
    for kind, rows in legacy.items():
        if len(rows) > 1:
            frappe.throw(f'Multiple legacy {kind} deductions are ambiguous. Keep one deduction source.')
        if kind in approved and settings.get('statutory_source_policy') == 'Reject Mixed':
            frappe.throw(f'Mixed legacy and approved {kind} deductions are disabled by company payroll settings.')
    if len(approved.get('PF', [])) > 1:
        frappe.throw('Multiple approved employee PF deductions are ambiguous.')
    return approved


def annual_projection(context, recurring_monthly, employee, period_end, settings):
    if settings.get('tax_projection_mode') == 'Annualized Current Month':
        income = context.taxable_income * 12
    else:
        end = getdate(context.financial_year_end)
        exit_date = gateway.get_value('Employee HRO', employee, 'last_working_date')
        if exit_date:
            end = min(end, getdate(exit_date))
        month = getdate(add_months(get_first_day(period_end), 1))
        future = 0
        while month <= end:
            from calendar import monthrange
            future += min(monthrange(month.year, month.month)[1], (end-month).days+1) / monthrange(month.year, month.month)[1]
            month = getdate(add_months(month, 1))
        income = flt(context.get('taxable_income_ytd')) + context.taxable_income + recurring_monthly * future
    return max(income + context.previous_employer_income - context.annual_exemptions
               - context.annual_deductions - context.standard_deduction, 0)

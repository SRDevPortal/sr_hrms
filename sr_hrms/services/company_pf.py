"""Legacy PF preset and opt-in, effective-dated company PF rule policies."""
import re
import math
import frappe

from frappe.utils import flt


def is_hra(component):
    # Match whole labels, not unrelated abbreviations such as PHRASE.
    return bool(re.search(r'\bhra\b|\bhouse rent allowance\b',
                          f"{component.get('abbr') or ''} {component.get('component_name') or ''}", re.I))


def monthly_pf(context):
    # Compatibility only: configured policies use the shared Payroll Rule engine.
    return flt((flt(context.get('basic')) + flt(context.get('hra'))) * 0.12, 2)


def contribution_cap(rule):
    """Blank/new fields preserve the historic maximum_amount behavior."""
    mode = rule.get('pf_cap_mode') or 'Existing limit'
    if not rule.get('pf_configurable_policy') or mode == 'Existing limit':
        return flt(rule.get('maximum_amount'), 6) or None
    if mode == 'No maximum':
        return None
    if mode != 'Maximum monthly contribution':
        frappe.throw('Choose a valid PF contribution cap option.')
    amount = flt(rule.get('maximum_amount'))
    if not math.isfinite(amount) or amount <= 0:
        frappe.throw('Enter a positive maximum monthly PF contribution for this share.')
    return amount


def validate_policy(rule, allowed):
    if not rule.get('pf_configurable_policy'):
        return
    cap = contribution_cap(rule)
    if cap is not None and (cap < 0 or flt(rule.get('minimum_amount')) > cap):
        frappe.throw('PF maximum must be non-negative and at least the minimum contribution.')
    from sr_hrms.services.payroll_rules import validate_expression, expression_names
    employee = rule.template_code == 'EPF_EMPLOYEE'
    if rule.template_code not in ('EPF_EMPLOYEE', 'EPF_EMPLOYER'):
        frappe.throw('Configured PF policies require an Employee PF or Employer PF template code.')
    expected = ('Employee Deduction', 0, 1, 0) if employee else ('Employer Contribution', 0, 0, 1)
    actual = (rule.category, int(bool(rule.affects_gross)), int(bool(rule.affects_net_pay)), int(bool(rule.affects_ctc)))
    if actual != expected or rule.affects_taxable_income:
        frappe.throw('Employee PF must deduct net pay only; Employer PF must add CTC only. Neither changes gross or taxable earnings.')
    if rule.calculation_method not in ('Percentage','Fixed Amount','Formula','Slab Based'):
        frappe.throw('PF policies support percentage, fixed amount, formula or slabs.')
    if not rule.pf_wage_base:
        frappe.throw('Enter the PF Wage Base Expression, or 0 for a fixed contribution without a wage basis.')
    validate_expression(rule.pf_wage_base, allowed, 'PF Wage Base Expression')
    if rule.proration_method != 'None' and 'gross' in expression_names(rule.pf_wage_base, rule.formula, rule.calculation_base, rule.post_calculation_formula):
        frappe.throw('Use monthly_gross for prorated PF policies. Earned gross is already prorated and requires Proration None.')
    if rule.calculation_method == 'Percentage':
        if not math.isfinite(flt(rule.percentage)) or not 0 <= flt(rule.percentage) <= 100:
            frappe.throw('PF percentage must be between 0 and 100.')
        if rule.pf_wage_base.strip() != rule.calculation_base.strip():
            frappe.throw('PF Wage Base Expression must match Calculation Base for a percentage policy.')
    if rule.calculation_method == 'Fixed Amount' and (not math.isfinite(flt(rule.fixed_amount)) or flt(rule.fixed_amount) < 0):
        frappe.throw('Fixed PF contribution must be a finite, non-negative amount.')
    if any(not math.isfinite(flt(rule.get(field))) for field in ('minimum_amount', 'maximum_amount')):
        frappe.throw('PF contribution limits must be finite amounts.')


def policy_wages(rule, context):
    from sr_hrms.services.payroll_rules import evaluate_expression
    wages = flt(evaluate_expression(rule.pf_wage_base, context))
    if not math.isfinite(wages) or wages < 0:
        frappe.throw('PF wage base must produce finite, non-negative wages.')
    factor = (flt(context.salary_proration_factor) if rule.proration_method == 'Attendance' else
              flt(context.calendar_proration_factor) if rule.proration_method == 'Calendar' else 1)
    return dict(rule=rule.name, source='Configured Company PF Policy', base=rule.pf_wage_base,
                monthly_wages=wages, proration_factor=factor, pf_wages=flt(wages * factor, 6))


def assert_history_safe(rule):
    if not rule.get('pf_configurable_policy') and not frappe.db.exists('Payroll Rule', {
        'company': rule.company, 'salary_component': rule.salary_component, 'pf_configurable_policy': 1,
    }):
        return
    rows = frappe.db.sql('''select s.name from `tabSalary Slip` s
        inner join `tabSalary Detail` d on d.parent=s.name and d.parenttype='Salary Slip'
        where s.company=%s and s.docstatus=1 and d.salary_component=%s
        and s.end_date >= %s limit 1''', (rule.company,rule.salary_component,rule.effective_from))
    if rows:
        frappe.throw('A finalized salary slip already uses this component in the affected dates. Create a future-dated PF version; do not rewrite finalized payroll.')


def calculate_dated(row, structure, assignments, context, slip, settings):
    """Intersect PF and salary revisions before multiplying wages by rates.

    Multiplying an average salary by an average rate loses the correlation
    between revisions. Retain dated attendance and wage evidence instead.
    """
    import json
    from frappe.utils import getdate, add_days, date_diff
    from sr_hrms.services.payroll_rules import approved_rule_segments, calculate_rule, round_amount, RuleResult
    from sr_hrms.services.payroll import calculate_employee_payroll_detail
    from sr_hrms.services.overtime_pay import salary_context
    start = getdate(slip.employee_period_start_date or slip.start_date)
    end = getdate(slip.employee_period_end_date or slip.end_date)
    rules = approved_rule_segments(slip.company, row.salary_component, start, end)
    if not any(s.rule.get('pf_configurable_policy') for s in rules):
        return None
    recovery_modes = {(bool(s.rule.get('recover_from_salary')),
        s.rule.get('salary_recovery_component') if s.rule.get('recover_from_salary') else None)
        for s in rules}
    if len(recovery_modes) != 1:
        frappe.throw('Employer cost recovery cannot change inside one payroll period. Use a month-boundary rule version.')
    boundaries = {start, add_days(end, 1)}
    for s in list(rules) + list(assignments):
        boundaries.update((getdate(s.start), add_days(s.end, 1)))
    earning_changes = False
    for earning in structure.earnings:
        if earning.rule_mode == 'Approved Payroll Rule' and earning.salary_component != row.salary_component:
            revisions = approved_rule_segments(slip.company, earning.salary_component, start, end)
            if len(revisions) > 1:
                earning_changes = True
                for s in revisions:
                    boundaries.update((getdate(s.start), add_days(s.end, 1)))
    if len(boundaries) == 2:
        return None
    points = sorted(boundaries)
    parts = []
    for left, stop in zip(points, points[1:]):
        right = add_days(stop, -1)
        assignment = next(s.assignment for s in assignments if getdate(s.start) <= left <= getdate(s.end))
        rule = next(s.rule for s in rules if getdate(s.start) <= left <= getdate(s.end))
        detail = calculate_employee_payroll_detail(slip.employee, frappe._dict(company=slip.company, start_date=left, end_date=right))
        denominator = (flt(settings.fixed_month_days) if settings.proration_basis == 'Fixed Days' else
                       detail['scheduled_working_days'] if settings.proration_basis == 'Working Days' else
                       date_diff(right, left) + 1)
        units = detail['salary_proration_factor'] * denominator
        local = frappe._dict(context.copy())
        if len(assignments) > 1 or earning_changes:
            # Annual CTC was already resolved for this assignment's effective
            # interval by calculate_salary_slip. Do not solve it again per day.
            resolved = frappe._dict(assignment.as_dict())
            resolved.salary_basis = 'Monthly Gross'
            local = salary_context(structure, row, resolved, left, local, slip.employee, settings)
        local.salary_proration_factor = local.calendar_proration_factor = 1
        result = calculate_rule(rule, local, assignment, slip.employee, left, right, settings)
        parts.append((left, right, rule, result, units, assignment.name))
    total_units = sum(p[4] for p in parts)
    total = monthly = wages = 0
    evidence = []
    for left, right, rule, result, units, assignment_name in parts:
        days = date_diff(right, left) + 1
        share = days / (date_diff(end, start) + 1)
        factor = (units / total_units * flt(context.salary_proration_factor) if total_units else 0) if rule.proration_method == 'Attendance' else (
            days / flt(context.payroll_month_days) if rule.proration_method == 'Calendar' else share)
        # Explicit employee PF overrides always use attendance proration.
        snapshot = json.loads(result.snapshot)
        if snapshot.get('employee_override', {}).get('type') == 'PF':
            factor = units / total_units * flt(context.salary_proration_factor) if total_units else 0
        total += result.monthly_amount * factor
        monthly += result.monthly_amount * share
        wages += flt(result.pf_wages) * factor
        evidence.append(dict(start=str(left), end=str(right), assignment=assignment_name,
            factor=factor, amount=result.monthly_amount * factor, calculation=snapshot))
    rule = parts[-1][2]
    total = round_amount(total, rule.rounding_method, settings)
    monthly = round_amount(monthly, rule.rounding_method, settings)
    explanation = 'PF calculated using effective salary, policy and payable days.'
    return rule, RuleResult(monthly, total, explanation,
        json.dumps(dict(pf_segments=evidence, amount=total, pf_wages=wages), default=str),
        rule.category, bool(rule.affects_gross), bool(rule.affects_net_pay), bool(rule.affects_ctc),
        bool(rule.affects_taxable_income), pf_wages=wages)


@frappe.whitelist()
def policy_summary(employee, salary_structure, on_date, method='Company Rule'):
    from sr_hrms.services import employee_gateway as gateway
    from sr_hrms.services.payroll import require_company_payroll_manager
    from sr_hrms.services.payroll_rules import approved_rule, has_esi_eligibility
    person = gateway.get_doc('Employee HRO', employee)
    require_company_payroll_manager(person.company)
    structure = gateway.get_doc('Salary Structure',salary_structure)
    if structure.company != person.company:
        frappe.throw('Salary structure belongs to another company.',frappe.PermissionError)
    policies=[]
    esi_policies=[]
    employee_component = False
    legacy_pf = False
    for row in list(structure.earnings)+list(structure.deductions):
        if row.parentfield == 'deductions' and frappe.db.get_value('Salary Component', row.salary_component, 'is_pf'):
            employee_component = True
            legacy_pf |= row.rule_mode != 'Approved Payroll Rule'
        if row.rule_mode != 'Approved Payroll Rule':continue
        rule=approved_rule(person.company,row.salary_component,on_date)
        if rule.template_code in ('ESI_EMPLOYEE', 'ESI_EMPLOYER'):
            esi_policies.append(dict(name=rule.name,
                side='Employee' if rule.template_code == 'ESI_EMPLOYEE' else 'Employer',
                method=rule.calculation_method, base=rule.calculation_base,
                formula=rule.formula, rate=rule.percentage, eligibility=rule.condition_expression,
                eligibility_configured=has_esi_eligibility(rule),
                recover_from_salary=bool(rule.get('recover_from_salary')),
                recovery_component=rule.get('salary_recovery_component'),
                effective_from=str(rule.effective_from), effective_to=str(rule.effective_to or '')))
        if rule.template_code not in ('EPF_EMPLOYEE','EPF_EMPLOYER','EPS_EMPLOYER'):continue
        if rule.template_code == 'EPF_EMPLOYEE':
            employee_component = True
        policies.append(dict(name=rule.name,side='Employee' if rule.template_code=='EPF_EMPLOYEE' else 'Employer',
            configured=bool(rule.get('pf_configurable_policy')),base=rule.get('pf_wage_base') or rule.calculation_base,
            formula=rule.formula,rate=rule.percentage,method=rule.calculation_method,
            fixed=rule.fixed_amount,proration=rule.proration_method,maximum=contribution_cap(rule),
            cap_mode=rule.get('pf_cap_mode') or 'Existing limit',
            rounding=rule.rounding_method,effective_from=str(rule.effective_from),effective_to=str(rule.effective_to or '')))
    configured=any(r['side']=='Employee' and r['configured'] for r in policies)
    profiles = frappe.get_all('Employee Payroll Profile', filters={'employee': employee,
        'company': person.company, 'status': 'Active', 'effective_from': ['<=', on_date]}, fields=['effective_to'])
    from frappe.utils import getdate
    has_profile = any(not row.effective_to or getdate(row.effective_to) >= getdate(on_date) for row in profiles)
    defaults = frappe.db.get_value('Company Payroll Settings', {'company': person.company}, 'pf_cost_sharing_default')
    return dict(legacy_pf=legacy_pf, pf_cost_sharing_default=defaults or 'Use existing setup', has_employee_pf_component=employee_component,
        has_employer_pf_rule=any(r['side']=='Employer' for r in policies), has_payroll_profile=has_profile,
        employee_source=method if method!='Company Rule' else
        'Configured Company PF Policy' if configured else 'Legacy preset: 12% of Basic + HRA',
        esi_policies=esi_policies, policies=policies,employer_source='Not Applicable (salary assignment)' if method == 'Not Applicable' else
        'Approved rules' if any(r['side']=='Employer' for r in policies) else 'Existing payroll profile/settings')

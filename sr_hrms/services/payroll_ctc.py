"""Resolve a fixed monthly CTC against configured recurring employer costs."""
import calendar
import frappe
from frappe.utils import flt, getdate
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.payroll_rules import (
    CORE_VARIABLES, approved_rule_segments, calculate_effective_rule, company_payroll_settings,
    ordered_rule_rows,
)


def resolve_monthly_gross(assignment, on_date, profile=None, period_end=None):
    if assignment.salary_basis != 'Annual CTC':
        return flt(assignment.monthly_gross or assignment.base_salary, 2)
    target = flt(assignment.annual_ctc / 12, 2)
    if target <= 0:
        frappe.throw('Annual CTC must be greater than zero.')
    structure = gateway.get_doc('Salary Structure', assignment.salary_structure)
    settings = company_payroll_settings(assignment.company)
    period_end = period_end or on_date
    rows = ordered_rule_rows(structure.earnings, assignment.company, period_end)
    rows += ordered_rule_rows(structure.deductions, assignment.company, period_end)
    prepared = []
    for row in rows:
        versions = approved_rule_segments(assignment.company, row.salary_component, on_date, period_end) if row.rule_mode == 'Approved Payroll Rule' else []
        prepared.append((row, gateway.get_doc('Salary Component', row.salary_component),
                         versions[-1].rule if versions else None, versions))
    if profile is None:
        from sr_hrms.services.salary_setup import profile_document
        if assignment.get('manage_payroll_profile'):
            profile = profile_document(assignment)
        else:
            matches = gateway.get_all('Employee Payroll Profile', filters={
                'employee': assignment.employee, 'company': assignment.company,
                'status': 'Active', 'effective_from': ['<=', on_date]},
                fields=['name', 'effective_to'], order_by='effective_from desc')
            match = next((row for row in matches if not row.effective_to
                          or getdate(row.effective_to) >= getdate(on_date)), None)
            profile = gateway.get_doc('Employee Payroll Profile', match.name) if match else frappe._dict()
    days = calendar.monthrange(getdate(on_date).year, getdate(on_date).month)[1]

    def cost(gross):
        context = frappe._dict({name: 0 for name in CORE_VARIABLES})
        context.update(monthly_gross=gross, base_salary=gross, annual_ctc=assignment.annual_ctc,
                       month_days=days, payroll_month_days=days, calendar_days=days,
                       payable_days=days, salary_proration_factor=1, calendar_proration_factor=1,
                       esi_applicable=int(bool(profile.get('esi_applicable'))),
                       esi_eligibility_wages=gross, ctc_preview=True)
        if context.esi_applicable and any(rule and rule.template_code in ('ESI_EMPLOYEE', 'ESI_EMPLOYER') for _, _, rule, _ in prepared):
            from sr_hrms.services.payroll_statutory import preview_esi_wages
            candidate = frappe._dict(employee=assignment.employee, company=assignment.company,
                from_date=on_date, monthly_gross=gross)
            context.esi_eligibility_wages = preview_esi_wages(candidate, settings)
        employer = 0
        from sr_hrms.services.company_pf import is_hra
        from sr_hrms.services.payroll import component_monthly_amount
        for row, component, rule, versions in prepared:
            if row.component_type == 'Deduction' and (not rule or rule.category != 'Employer Contribution'):
                continue
            variable = 'overtime_hours' in ((rule.formula if rule else row.formula) or '')
            if rule:
                variable = variable or rule.get('use_recorded_overtime') or rule.calculation_method in ('Manual Input', 'Quantity x Rate')
            if variable:
                amount = 0
            elif rule:
                _, result = calculate_effective_rule(assignment.company, component.name, context,
                    assignment, assignment.employee, on_date, period_end, settings, rule_segments=versions)
                amount = result.amount
                if result.category == 'Employer Contribution':
                    employer += amount
                    from sr_hrms.services.employer_cost_recovery import line as recovery_line
                    recovered = recovery_line(rule, amount, assignment)
                    if recovered:
                        employer -= recovered['amount']
                if result.affects_gross:
                    context.gross += amount
            else:
                amount = component_monthly_amount(row, context, settings)
                context.gross += amount
            if component.is_basic:
                context.basic = amount
            if is_hra(component):
                context.hra += amount
            if component.abbr and component.abbr.lower() != 'hra':
                context[component.abbr.lower()] = amount
        if employer < 0:
            frappe.throw('Employer contributions cannot be negative in a CTC salary.')
        return flt(context.gross + employer, 2), flt(context.gross, 2)

    # Work in paise so rounding cannot silently expand the contracted CTC.
    low, high = 1, int(round(target * 100))
    while low <= high:
        middle = (low + high) // 2
        gross = middle / 100
        actual, earnings = cost(gross)
        if abs(actual - target) < .005:
            if abs(earnings - gross) >= .005:
                reconciled_cost, reconciled_earnings = cost(earnings)
                if abs(reconciled_cost-target) >= .005 or abs(reconciled_earnings-earnings) >= .005:
                    frappe.throw('CTC salary earnings must reconcile to Monthly Gross. Review the salary structure.')
                return earnings
            return gross
        if actual < target:
            low = middle + 1
        else:
            high = middle - 1
    frappe.throw('Configured salary rules cannot reconcile this CTC exactly. Review employer costs, wage ceilings and rounding; CTC has not been increased.')

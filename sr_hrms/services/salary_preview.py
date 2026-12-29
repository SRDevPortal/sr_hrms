"""Read-only recurring salary illustration using the payroll rule engine."""
import calendar
import frappe
from frappe.utils import flt, getdate
from sr_hrms.services import employee_gateway as g
from sr_hrms.services.payroll import require_company_payroll_manager, component_monthly_amount
from sr_hrms.services.payroll_rules import approved_rule, ordered_rule_rows, calculate_rule, company_payroll_settings, CORE_VARIABLES


def calculation(row, rule):
    if not rule:
        return row.formula or f'Fixed monthly amount: {flt(row.amount, 2)}'
    method = rule.calculation_method
    text = (f'({rule.calculation_base}) x {flt(rule.percentage)}%' if method == 'Percentage' else
            rule.formula if method == 'Formula' else
            f'Fixed amount: {flt(rule.fixed_amount)}' if method == 'Fixed Amount' else method)
    return text + (f'; then {rule.post_calculation_formula}' if rule.post_calculation_formula else '')


@frappe.whitelist()
def structure_details(salary_structure, on_date=None):
    structure = g.get_doc('Salary Structure', salary_structure)
    require_company_payroll_manager(structure.company)
    return describe(structure, on_date or frappe.utils.today())


def describe(structure, day):
    lines = []
    for table in ('earnings', 'deductions'):
        for row in structure.get(table) or []:
            component = g.get_doc('Salary Component', row.salary_component)
            rule = approved_rule(structure.company, component.name, day) if row.rule_mode == 'Approved Payroll Rule' else None
            lines.append(dict(row=row.name, component=component.name,
                label=component.salary_component or component.component_name or component.name,
                category=rule.category if rule else ('Employee Deduction' if table == 'deductions' else 'Earning'),
                calculation=calculation(row, rule), rule=rule.name if rule else None))
    return lines


@frappe.whitelist()
def assignment_breakdown(values):
    values = frappe.parse_json(values)
    # Only salary inputs are accepted; no caller-controlled company or permission flags.
    fields = ('employee', 'salary_structure', 'from_date', 'to_date', 'salary_basis', 'monthly_gross',
        'base_salary', 'annual_ctc', 'monthly_basic_pay', 'pf_override_method', 'pf_override_amount',
        'pf_override_rate', 'pf_override_wage_limit', 'rule_overrides', 'tds_override_method', 'tds_override_amount',
        'manage_payroll_profile', 'payroll_esi_applicable', 'payroll_tds_applicable', 'payroll_tds_monthly_amount')
    a = frappe._dict({key: values.get(key) for key in fields})
    from sr_hrms.services.salary_inputs import normalize_monthly_salary
    normalize_monthly_salary(a)
    from sr_hrms.services.pf_cost_sharing import FIELDS, recovery_amount
    from sr_hrms.services.esi_cost_sharing import FIELDS as ESI_FIELDS, validate_assignment as validate_esi
    a.update({key: values.get(key) for key in FIELDS + ESI_FIELDS})
    person = g.get_doc('Employee HRO', a.employee)
    require_company_payroll_manager(person.company)
    a.company = person.company
    structure = g.get_doc('Salary Structure', a.salary_structure)
    if structure.company != a.company:
        frappe.throw('Salary structure belongs to another company.', frappe.PermissionError)
    from sr_hrms.services.pf_cost_sharing import validate_assignment
    validate_assignment(a, create_component=False)
    validate_esi(a, create_component=False)
    a.rule_overrides = [frappe._dict(r) for r in a.rule_overrides or []]
    day = getdate(a.from_date)
    days = calendar.monthrange(day.year, day.month)[1]
    profile = frappe._dict()
    matches = g.get_all('Employee Payroll Profile', filters={'employee': a.employee, 'company': a.company,
        'status': 'Active', 'effective_from': ['<=', day]}, fields=['name', 'effective_to'], order_by='effective_from desc')
    match = next((r for r in matches if not r.effective_to or getdate(r.effective_to) >= day), None)
    if match:
        profile = g.get_doc('Employee Payroll Profile', match.name)
    if a.manage_payroll_profile:
        from sr_hrms.services.salary_setup import profile_document
        profile = profile_document(a)
    from sr_hrms.services.payroll_ctc import resolve_monthly_gross
    a.monthly_gross = resolve_monthly_gross(a, day, profile=profile)
    a.base_salary = a.monthly_gross
    if a.monthly_gross <= 0:
        frappe.throw('Enter a positive salary to preview the breakdown.')
    settings = company_payroll_settings(a.company)
    context = frappe._dict({key: 0 for key in CORE_VARIABLES})
    context.update(base_salary=a.monthly_gross, monthly_gross=a.monthly_gross, annual_ctc=flt(a.annual_ctc),
        month_days=days, payroll_month_days=days, calendar_days=days, payable_days=days,
        salary_proration_factor=1, calendar_proration_factor=1, ctc_preview=True,
        esi_applicable=int(bool(profile.get('esi_applicable'))), esi_eligibility_wages=a.monthly_gross,
        tds_applicable=int(bool(profile.get('tds_applicable'))))
    from sr_hrms.services.payroll_statutory import preview_esi_wages
    has_esi_rules = any(approved_rule(a.company, row.salary_component, day).template_code in ('ESI_EMPLOYEE', 'ESI_EMPLOYER')
        for row in list(structure.earnings) + list(structure.deductions) if row.rule_mode == 'Approved Payroll Rule')
    if context.esi_applicable and has_esi_rules:
        context.esi_eligibility_wages = preview_esi_wages(a, settings)
    lines, notices = [], []
    if a.get('pf_cost_mode') in ('Both shares from salary', 'Employer share paid extra') and a.get('pf_share_method') != 'Approved company rules':
        notices.append('Direct PF shares replace company PF formulas and their caps. The assignment wage ceiling and contribution limit apply instead.')
    totals = dict(gross=0, deductions=0, employer=0, additions=0)
    incomplete = False
    basic_total, basic_complete, basic_found = 0, True, False
    employer_pf = 0
    rule_recovery = 0
    recovery_lines = []
    from sr_hrms.services.company_pf import is_hra, contribution_cap
    from sr_hrms.services.pf_cost_sharing import enabled as explicit_pf, COMPANY_RULES
    for table in ('earnings', 'deductions'):
        for row in ordered_rule_rows(structure.get(table), a.company, day):
            component = g.get_doc('Salary Component', row.salary_component)
            rule = approved_rule(a.company, component.name, day) if row.rule_mode == 'Approved Payroll Rule' else None
            category = rule.category if rule else ('Employee Deduction' if table == 'deductions' else 'Earning')
            expression = calculation(row, rule)
            variable = 'overtime_hours' in expression or bool(rule and (rule.get('use_recorded_overtime') or rule.calculation_method in ('Manual Input', 'Quantity x Rate')))
            unsupported = bool((rule and (rule.template_code or '').startswith('TDS')) or
                               (not rule and (component.is_pf or component.is_tds)))
            amount, detail = 0, expression
            if variable or unsupported:
                incomplete = True
                detail = 'Calculated during payroll; not included in this estimate.'
            elif rule:
                result = calculate_rule(rule, context, a, a.employee, day, day, settings)
                amount, detail = result.amount, result.explanation
                if a.get('pf_cost_mode') in ('Both shares from salary', 'Employer share paid extra') and rule.template_code in ('EPF_EMPLOYEE', 'EPF_EMPLOYER'):
                    expression = detail.split('; attendance factor')[0]
                if rule.template_code == 'EPF_EMPLOYER': employer_pf += amount
                if result.affects_gross:
                    context.gross += amount
                if category == 'Employer Contribution':
                    totals['employer'] += amount
                    from sr_hrms.services.employer_cost_recovery import line as recovery_line
                    recovered = recovery_line(rule, amount, a)
                    if recovered:
                        if any(row.salary_component == recovered['salary_component'] for row in structure.deductions):
                            frappe.throw('Employer cost allocation is already present in deductions. Remove the duplicate before payroll.')
                        rule_recovery += recovered['amount']
                        recovery_lines.append(dict(label=recovered['salary_component'], is_recovery=True,
                            category='Employee Deduction', calculation='Actual employer cost allocation',
                            detail=recovered['calculation_explanation'], amount=recovered['amount']))
                elif category == 'Employee Deduction' and result.affects_net_pay: totals['deductions'] += amount
                elif category == 'Reimbursement' and result.affects_net_pay: totals['additions'] += amount
            else:
                amount = component_monthly_amount(row, context, settings)
                if table == 'earnings': context.gross += amount
                else: totals['deductions'] += amount
            if component.is_basic:
                context.basic = amount
                if table == 'earnings':
                    basic_found = True
                    basic_complete = basic_complete and not (variable or unsupported)
                    basic_total += amount
            if is_hra(component): context.hra += amount
            if component.abbr and component.abbr.lower() != 'hra': context[component.abbr.lower()] = amount
            if rule and rule.affects_taxable_income: context.taxable_income += amount
            lines.append(dict(component=component.name, label=component.salary_component or component.component_name or component.name,
                category=category, calculation=expression, detail=detail,
                rule=rule.name if rule else None,
                pf_wages=(result.pf_wages if rule and not (variable or unsupported)
                          and rule.template_code in ('EPF_EMPLOYEE', 'EPF_EMPLOYER') else None),
                pf_cap=((flt(a.get('pf_share_contribution_limit')) or None)
                        if explicit_pf(a) and a.get('pf_share_method') != COMPANY_RULES
                        else contribution_cap(rule))
                        if rule and rule.template_code in ('EPF_EMPLOYEE', 'EPF_EMPLOYER') else None,
                amount=None if variable or unsupported else flt(amount, 2)))
    recovery = recovery_amount(a, employer_pf)
    if recovery:
        lines.append(dict(label='Employer PF cost recovery', is_recovery=True, category='Employee Deduction',
            calculation='Actual employer PF share included in salary',
            detail='Separate cost recovery; not an additional statutory employee PF contribution.', amount=recovery))
        totals['deductions'] += recovery
    lines.extend(recovery_lines)
    totals['deductions'] += rule_recovery
    totals['deductions'] = flt(totals['deductions'], 2)
    totals['recovery'] = flt(recovery + rule_recovery, 2)
    totals['gross'] = flt(context.gross, 2)
    totals['net'] = flt(totals['gross'] - totals['deductions'] + totals['additions'], 2)
    totals['ctc'] = flt(totals['gross'] + totals['employer'] - recovery - rule_recovery, 2)
    if not match and not a.manage_payroll_profile:
        notices.append('Payroll profile is missing. Save payment and deduction settings before generating payroll.')
    if incomplete:
        notices.append('Some components require payroll-period data. Totals below are partial estimates.')
    from sr_hrms.services.salary_preview_checks import preview_warnings
    warnings = preview_warnings(a, lines, totals, template_active=structure.get('is_active'))
    return dict(lines=lines, totals=totals, incomplete=incomplete, notices=notices, warnings=warnings,
        monthly_basic=flt(basic_total, 2), basic_complete=bool(basic_found and basic_complete),
        currency=structure.currency, on_date=str(day))

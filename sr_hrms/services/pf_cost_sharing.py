"""Opt-in employee PF shares and employer cost recovery; legacy assignments are unchanged."""
import hashlib
import json
import math
import frappe
from frappe.utils import flt

LEGACY = 'Use existing setup'
BOTH = 'Both shares from salary'
EXTRA = 'Employer share paid extra'
COMPANY_RULES = 'Approved company rules'
FIELDS = ('pf_cost_mode', 'pf_share_method', 'pf_share_base', 'pf_share_rate',
          'pf_share_fixed_total', 'pf_share_wage_limit', 'pf_cost_component', 'pf_other_allowance_component', 'pf_share_contribution_limit')


def enabled(assignment):
    return assignment.get('pf_cost_mode') in (BOTH, EXTRA)


def validate_inputs(a):
    mode = a.get('pf_cost_mode') or LEGACY
    if mode not in (LEGACY, BOTH, EXTRA):
        frappe.throw('Select a valid PF cost option.')
    if not enabled(a):
        return
    if a.get('salary_basis') != 'Monthly Gross':
        frappe.throw('Use Monthly Gross for the explicit PF cost options. Enter the monthly amount before PF; do not also use Annual CTC.')
    if a.get('pf_override_method') not in (None, '', 'Company Rule'):
        frappe.throw('Turn off the previous employee PF override before using the PF cost options.')
    if a.get('pf_share_method') not in ('Percentage', 'Fixed total amount', COMPANY_RULES):
        frappe.throw('Choose Approved company rules, Percentage or Fixed total amount for PF.')
    for key in ('pf_share_rate', 'pf_share_fixed_total', 'pf_share_wage_limit', 'pf_share_contribution_limit'):
        if not math.isfinite(flt(a.get(key))) or flt(a.get(key)) < 0:
            frappe.throw('PF rates, amounts and wage limits must be finite and non-negative.')
    if a.pf_share_method == 'Percentage':
        if a.get('pf_share_base') not in ('Basic + HRA', 'Basic + Other Allowance', 'Basic', 'Monthly Gross'):
            frappe.throw('Select the PF wage base.')
        if not 0 < flt(a.get('pf_share_rate')) <= 100:
            frappe.throw('PF rate per share must be greater than zero and at most 100%.')
    elif a.pf_share_method == 'Fixed total amount' and flt(a.get('pf_share_fixed_total')) <= 0:
        frappe.throw('Enter a positive total monthly PF amount, including both shares.')


def validate_assignment(a, create_component=True):
    if not enabled(a):
        validate_inputs(a)
        return
    from sr_hrms.services import employee_gateway as g
    from sr_hrms.services.payroll_rules import approved_rule
    structure = g.get_doc('Salary Structure', a.salary_structure)
    if structure.company != a.company:
        frappe.throw('Salary structure belongs to another company.', frappe.PermissionError)
    codes = []
    pf_components = set()
    legacy_pf = False
    for row in list(structure.earnings) + list(structure.deductions):
        if row.rule_mode != 'Approved Payroll Rule':
            legacy_pf = legacy_pf or bool(g.get_doc('Salary Component', row.salary_component).is_pf)
        if row.rule_mode == 'Approved Payroll Rule':
            rule = approved_rule(a.company, row.salary_component, a.from_date)
            if rule.template_code in ('EPF_EMPLOYEE', 'EPF_EMPLOYER', 'EPS_EMPLOYER', 'EDLI_EMPLOYER'):
                codes.append(rule.template_code)
                pf_components.add(row.salary_component)
                if rule.proration_method != 'Attendance':
                    frappe.throw('Explicit PF shares require attendance-prorated PF rules.')
    if not codes and not legacy_pf:
        return  # Cost-sharing defaults do not make PF applicable to a no-PF template.
    validate_inputs(a)
    if a.pf_share_method == 'Percentage' and a.pf_share_base in ('Basic', 'Basic + HRA', 'Basic + Other Allowance'):
        if not any(g.get_doc('Salary Component', r.salary_component).is_basic for r in structure.earnings):
            frappe.throw('Mark the Basic salary component as Basic before using this PF wage base.')
    if a.pf_share_method == 'Percentage' and a.pf_share_base == 'Basic + Other Allowance':
        other_allowance_key(a, structure)
    if legacy_pf:
        frappe.throw('This template uses legacy PF amounts or formulas. Explicit PF cost sharing requires exactly one approved Employee PF and one Employer PF rule. Ask HR to review the template and payroll profile; do not disable PF to bypass this error.')
    if sorted(codes) != ['EPF_EMPLOYEE', 'EPF_EMPLOYER']:
        frappe.throw('Link exactly one approved Employee PF and one Employer PF rule before choosing PF shares. Separate EPS/EDLI rules require the existing setup.')
    if any(r.salary_component in pf_components for r in a.get('rule_overrides') or []):
        frappe.throw('Remove custom PF rule overrides before selecting explicit PF shares.')
    if a.pf_cost_mode == BOTH and create_component:
        a.pf_cost_component = ensure_cost_component(a.company)


def template_has_pf(a):
    from sr_hrms.services import employee_gateway as g
    from sr_hrms.services.payroll_rules import approved_rule
    structure = g.get_doc('Salary Structure', a.salary_structure)
    if structure.company != a.company:
        frappe.throw('Salary structure belongs to another company.', frappe.PermissionError)
    for row in list(structure.earnings) + list(structure.deductions):
        if row.rule_mode == 'Approved Payroll Rule':
            rule = approved_rule(a.company, row.salary_component, a.from_date)
            if rule.template_code in ('EPF_EMPLOYEE', 'EPF_EMPLOYER', 'EPS_EMPLOYER', 'EDLI_EMPLOYER'):
                return True
        elif g.get_doc('Salary Component', row.salary_component).is_pf:
            return True
    return False


def other_allowance_key(a, structure=None):
    """Use the selected earning, never gross-minus-HRA or a guessed abbreviation."""
    from sr_hrms.services import employee_gateway as g
    from sr_hrms.services.company_pf import is_hra
    name = a.get('pf_other_allowance_component')
    if not name:
        frappe.throw('Select the Other Allowance salary component for this PF wage base.')
    component = g.get_doc('Salary Component', name)
    if (component.company != a.company or component.type != 'Earning'
            or component.disabled or component.is_basic or is_hra(component)
            or not component.abbr or component.abbr.lower() == 'basic'):
        frappe.throw('Select an active Other Allowance earning from the same company, with its own abbreviation; Basic and HRA cannot be selected.')
    if structure is not None and not any(row.salary_component == name for row in structure.earnings):
        frappe.throw('The selected Other Allowance must be present in this salary structure earnings.')
    return component.abbr.lower()


def ensure_cost_component(company, kind="PF"):
    from sr_hrms.services import employee_gateway as g
    from sr_hrms.services.payroll import require_company_payroll_manager
    require_company_payroll_manager(company)
    label = f'Employer {kind} cost recovery'
    names = g.get_all('Salary Component', filters={'company': company, 'component_name': label}, pluck='name')
    if names:
        component = g.get_doc('Salary Component', names[0])
        if component.type != 'Deduction' or component.disabled or component.is_pf or component.is_tds:
            frappe.throw('Employer PF cost recovery must be an active, non-statutory deduction component.')
        return component.name
    # Account mapping is deliberately left to payroll/accounts, never guessed.
    component = g.get_doc(dict(doctype='Salary Component', company=company, component_name=label,
        type='Deduction', payroll_category='Employee Deduction', abbr=kind + 'C' + hashlib.sha256(company.encode()).hexdigest()[:6],
        affects_net_pay=1, affects_gross=0, affects_ctc=0, is_taxable=0, is_statutory=0,
        depends_on_payment_days=0, description=f'Employer {kind} cost borne within agreed salary; separate from statutory employee contribution.'))
    component.insert()
    return component.name


def share_result(rule, context, a, settings):
    if not enabled(a) or rule.template_code not in ('EPF_EMPLOYEE', 'EPF_EMPLOYER'):
        return None
    validate_inputs(a)
    if a.pf_share_method == COMPANY_RULES:
        # Continue through the existing effective-dated rule engine. Cost recovery
        # remains controlled by pf_cost_mode, not by a second wage-base override.
        return None
    from sr_hrms.services.payroll_rules import _result, round_amount
    wages = 0
    if a.pf_share_method == 'Fixed total amount':
        total = flt(a.pf_share_fixed_total, 2)
        employee = flt(total / 2, 2)
        monthly = employee if rule.template_code == 'EPF_EMPLOYEE' else flt(total - employee, 2)
        formula = f'Fixed total PF {total}; employee {employee}; employer {flt(total - employee, 2)}'
    else:
        wages = (flt(context.basic) + flt(context.hra) if a.pf_share_base == 'Basic + HRA' else
                 flt(context.basic) if a.pf_share_base == 'Basic' else flt(context.monthly_gross))
        if a.pf_share_base == 'Basic + Other Allowance':
            key = other_allowance_key(a)
            if key not in context:
                frappe.throw('Calculate the selected Other Allowance earning before PF.')
            wages = flt(context.basic) + flt(context[key])
        cap = flt(a.get('pf_share_wage_limit'))
        if cap: wages = min(wages, cap)
        monthly = round_amount(wages * flt(a.pf_share_rate) / 100, rule.rounding_method, settings)
        formula = f'{a.pf_share_base} ({wages}) x {flt(a.pf_share_rate)}% per share'
    contribution_limit = flt(a.get('pf_share_contribution_limit'))
    if contribution_limit:
        monthly = min(monthly, contribution_limit)
        formula += f'; maximum monthly contribution per share {contribution_limit}'
    factor = flt(context.salary_proration_factor)
    result = _result(rule, monthly, monthly * factor, f'{formula}; attendance factor {factor}; {a.pf_cost_mode}', context, settings)
    result.pf_wages = flt(wages * factor, 6)
    snapshot = json.loads(result.snapshot)
    snapshot['employee_override'] = dict(type='PF', method='Explicit shares', cost_mode=a.pf_cost_mode, pf_wages=result.pf_wages)
    snapshot['pf_wages'] = result.pf_wages
    result.snapshot = json.dumps(snapshot, default=str, sort_keys=True)
    return result


def recovery_amount(a, employer_pf):
    return flt(employer_pf, 2) if a.get('pf_cost_mode') == BOTH else 0


def add_recovery_line(doc, assignment, employer_pf):
    amount = recovery_amount(assignment, employer_pf)
    if not amount:
        return 0
    from sr_hrms.services import employee_gateway as g
    component = g.get_doc('Salary Component', assignment.get('pf_cost_component'))
    if component.company != doc.company or component.type != 'Deduction' or component.disabled:
        frappe.throw('Configure a valid company deduction component for employer PF cost recovery.')
    doc.append('deductions', dict(salary_component=component.name, component_name=component.component_name,
        component_type='Deduction', payroll_category='Employee Deduction', amount=amount,
        monthly_amount=amount, affects_net_pay=1, affects_gross=0, affects_ctc=0,
        depends_on_payment_days=0, is_taxable=0,
        calculation_explanation='Employer PF cost included in agreed salary. Matches actual employer PF once; not additional employee statutory PF.',
        rule_snapshot=json.dumps(dict(pf_cost_mode=BOTH, employer_pf_cost_recovery=amount, assignment=assignment.name))))
    return amount

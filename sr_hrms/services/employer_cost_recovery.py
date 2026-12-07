"""Explicit employer cost allocation, separate from statutory employee shares.

This is an accounting capability, not a determination that wage recovery is lawful.
Enabled by an approved company rule or an explicit assignment cost option.
"""
import json
import frappe
from frappe.utils import flt


def validate(rule):
    if not rule.get('recover_from_salary'):
        return
    if (rule.category != 'Employer Contribution' or rule.affects_gross
            or rule.affects_net_pay or not rule.affects_ctc or rule.affects_taxable_income):
        frappe.throw('Salary cost recovery requires a separate employer contribution that affects CTC only.')
    name = rule.get('salary_recovery_component')
    component = frappe.db.get_value('Salary Component', name,
        ['company', 'type', 'disabled', 'is_pf', 'is_tds'], as_dict=True) if name else None
    if (not component or component.company != rule.company or component.type != 'Deduction'
            or component.disabled or component.is_pf or component.is_tds):
        frappe.throw('Choose an active, non-statutory deduction component from the same company for employer cost recovery.')


def line(rule, amount, assignment):
    mode = assignment.get('esi_cost_mode') or 'Use existing setup'
    if rule.template_code == 'ESI_EMPLOYER' and mode != 'Use existing setup':
        if mode == 'Employer share paid extra':
            return None
        if mode != 'Both shares from salary':
            frappe.throw('Select a valid ESIC cost option.')
        # A copy prevents an assignment choice from changing the approved rule.
        rule = frappe._dict(rule.as_dict() if callable(getattr(rule, 'as_dict', None)) else dict(rule))
        rule.recover_from_salary = 1
        rule.salary_recovery_component = assignment.get('esi_cost_component')
        if not rule.salary_recovery_component and not assignment.get('name'):
            # Unsaved previews are read-only; save creates the company component.
            if (rule.category != 'Employer Contribution' or rule.affects_gross
                    or rule.affects_net_pay or not rule.affects_ctc or rule.affects_taxable_income):
                frappe.throw('ESIC employer contribution must affect CTC only.')
            rule.salary_recovery_component = 'Employer ESIC cost recovery'
        else:
            validate(rule)
    else:
        if not rule.get('recover_from_salary'):
            return None
        validate(rule)
    if rule.template_code == 'EPF_EMPLOYER' and assignment.get('pf_cost_mode') == 'Both shares from salary':
        frappe.throw('Employer PF recovery is configured twice. Use the company rule or employee PF cost option, not both.')
    amount = flt(amount, 2)
    if amount < 0:
        frappe.throw('Employer cost recovery cannot be negative.')
    if not amount:
        return None
    return dict(salary_component=rule.salary_recovery_component,
        component_type='Deduction', payroll_category='Employee Deduction',
        amount=amount, monthly_amount=amount, affects_net_pay=1, affects_gross=0,
        affects_ctc=0, depends_on_payment_days=0, is_taxable=0,
        calculation_explanation='Employer cost allocation from salary; not statutory employee contribution. Matches employer rule ' + rule.name,
        rule_snapshot=json.dumps(dict(employer_cost_recovery=amount, employer_rule=rule.name,
            employer_component=rule.salary_component, esi_cost_mode=assignment.get('esi_cost_mode'), assignment=assignment.get('name')), sort_keys=True))

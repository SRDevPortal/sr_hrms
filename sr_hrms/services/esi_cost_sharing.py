"""Assignment cost allocation; ESIC rates and eligibility remain rule controlled."""
import frappe
from sr_hrms.services.pf_cost_sharing import LEGACY, BOTH, EXTRA, ensure_cost_component

FIELDS = ('esi_cost_mode', 'esi_cost_component')


def validate_assignment(a, create_component=True):
    mode = a.get('esi_cost_mode') or LEGACY
    if mode not in (LEGACY, BOTH, EXTRA):
        frappe.throw('Select a valid ESIC cost option.')
    if mode == LEGACY:
        return
    if a.get('salary_basis') != 'Monthly Gross':
        frappe.throw('Use Monthly Gross for explicit ESIC cost options.')
    from sr_hrms.services import employee_gateway as g
    from sr_hrms.services.payroll_rules import approved_rule
    structure = g.get_doc('Salary Structure', a.salary_structure)
    if structure.company != a.company:
        frappe.throw('Salary structure belongs to another company.', frappe.PermissionError)
    codes = [approved_rule(a.company, row.salary_component, a.from_date).template_code
             for row in list(structure.earnings) + list(structure.deductions)
             if row.rule_mode == 'Approved Payroll Rule']
    codes = [code for code in codes if code in ('ESI_EMPLOYEE', 'ESI_EMPLOYER')]
    if not codes:
        return
    if sorted(codes) != ['ESI_EMPLOYEE', 'ESI_EMPLOYER']:
        frappe.throw('Link exactly one Employee ESIC and one Employer ESIC approved rule.')
    if mode == BOTH and create_component:
        a.esi_cost_component = ensure_cost_component(a.company, kind='ESIC')

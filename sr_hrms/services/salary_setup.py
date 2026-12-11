"""Salary form snapshots payment settings; activate them with the salary revision."""
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import getdate, add_days, cint, flt
from sr_hrms.services.payroll import require_company_payroll_manager

FIELDS = ('payment_mode', 'pf_applicable', 'pf_calculation_method', 'pf_fixed_amount', 'pf_percent', 'pf_wage_limit_applicable',
          'pf_wage_limit', 'tds_applicable', 'tds_monthly_amount', 'tax_regime',
          'professional_tax_applicable', 'esi_applicable', 'remarks')


def prepare_direct_save(doc):
    """Activate managed HR salary setup before native docstatus/permission checks."""
    from sr_hrms.services.attendance.rules import set_employee_details
    set_employee_details(doc)
    require_company_payroll_manager(doc.company)
    doc.flags.direct_salary_setup = False
    if doc.status in (None, '', 'Draft', 'Pending Approval', 'Rejected'):
        doc.status = 'Active'
        doc.flags.direct_salary_setup = True
    if doc.status == 'Active' and not (doc.change_reason or '').strip():
        doc.change_reason = 'HR salary setup'

@frappe.whitelist()
def defaults(employee, from_date):
    company = employee_gateway.get_value('Employee HRO', employee, 'company')
    require_company_payroll_manager(company)
    rows = employee_gateway.get_all('Employee Payroll Profile', filters={'employee': employee, 'status': 'Active',
        'effective_from': ['<=', from_date]}, fields=['name', 'effective_to'], order_by='effective_from desc')
    for row in rows:
        if not row.effective_to or getdate(row.effective_to) >= getdate(from_date):
            doc = employee_gateway.get_doc('Employee Payroll Profile', row.name)
            doc.check_permission('read')
            return {field: doc.get(field) for field in FIELDS}
    empty = frappe.new_doc("Employee Payroll Profile")
    return {field: empty.get(field) for field in FIELDS}

def profile_document(assignment):
    doc = frappe.new_doc('Employee Payroll Profile')
    doc.update({field: assignment.get('payroll_' + field) for field in FIELDS})
    doc.pf_calculation_method = 'Percentage'
    doc.pf_fixed_amount = 0
    mode = assignment.get('pf_override_method') or 'Company Rule'
    if mode == 'Not Applicable':
        doc.pf_applicable = 0
    elif mode == 'Company Rule':
        doc.update(dict(pf_applicable=1, pf_percent=12,
                        pf_wage_limit_applicable=0, pf_wage_limit=0))
    elif mode == 'Fixed Employee Contribution':
        doc.update(dict(pf_applicable=1, pf_calculation_method='Fixed Amount',
                        pf_fixed_amount=assignment.get('pf_override_amount'),
                        pf_percent=0, pf_wage_limit_applicable=0, pf_wage_limit=0))
    elif mode in ('Percentage of Basic', 'Percentage of Gross'):
        doc.update(dict(pf_applicable=1, pf_percent=assignment.get('pf_override_rate'),
                        pf_wage_limit=assignment.get('pf_override_wage_limit') or 0,
                        pf_wage_limit_applicable=int(flt(assignment.get('pf_override_wage_limit')) > 0)))
    from sr_hrms.services.pf_cost_sharing import template_has_pf
    if not template_has_pf(assignment):
        doc.pf_applicable = 0
    doc.update(dict(employee=assignment.employee, company=assignment.company,
               effective_from=assignment.from_date, effective_to=assignment.to_date, status='Active'))
    return doc

def validate_settings(assignment):
    if not cint(assignment.get('manage_payroll_profile')):
        return
    require_company_payroll_manager(assignment.company)
    # Reuse the profile's numeric rules without its overlap query (revision replaces coverage).
    doc = profile_document(assignment)
    doc.before_validate()
    if doc.pf_applicable and doc.pf_calculation_method != 'Fixed Amount' and doc.pf_percent <= 0:
        frappe.throw('Enter a positive PF deduction rate in Payment & deductions.')
    if doc.pf_applicable and doc.pf_wage_limit_applicable and doc.pf_wage_limit <= 0:
        frappe.throw('Enter a positive PF wage limit, or disable the wage limit.')
    if any(doc.get(f) < 0 for f in ('pf_percent','pf_wage_limit','pf_fixed_amount','tds_monthly_amount')):
        frappe.throw('Payment & deduction amounts cannot be negative.')

def same_settings(current, desired):
    numeric = {'pf_applicable','pf_fixed_amount','pf_percent','pf_wage_limit_applicable','pf_wage_limit','tds_applicable','tds_monthly_amount','professional_tax_applicable','esi_applicable'}
    return all((flt(current.get(f)) == flt(desired.get(f))) if f in numeric else (str(current.get(f) or '') == str(desired.get(f) or '')) for f in FIELDS)

def sync_profile(assignment):
    if not cint(assignment.get('manage_payroll_profile')) or assignment.status not in ('Active','Approved'):
        return
    require_company_payroll_manager(assignment.company)
    table = 'Employee' if employee_gateway.enabled() else 'Employee HRO'
    frappe.db.sql(f'select name from `tab{table}` where name=%s for update', assignment.employee)
    start = getdate(assignment.from_date)
    end = getdate(assignment.to_date or '9999-12-31')
    rows = employee_gateway.get_all('Employee Payroll Profile', filters={'employee': assignment.employee, 'status':'Active'}, fields=['name','effective_from','effective_to'])
    overlaps = [r for r in rows if getdate(r.effective_from) <= end and getdate(r.effective_to or '9999-12-31') >= start]
    desired = profile_document(assignment)
    desired.before_validate()
    if len(overlaps) == 1:
        current = employee_gateway.get_doc('Employee Payroll Profile', overlaps[0].name)
        # Unchanged settings already covering this salary need no mutation or extra revision.
        if getdate(current.effective_from) <= start and getdate(current.effective_to or '9999-12-31') >= end and same_settings(current, desired):
            return
    if employee_gateway.exists('Salary Slip', {'employee': assignment.employee,'docstatus':['!=',2], 'start_date':['<=',str(end)], 'end_date':['>=',str(start)]}):
        frappe.throw('Salary slips already exist for these dates. Use a future salary start date or resolve those slips before changing deduction settings.')
    if any(getdate(r.effective_from) > start or (end < getdate('9999-12-31') and getdate(r.effective_to or '9999-12-31') > end) for r in overlaps):
        frappe.throw('These dates overlap another scheduled payroll profile. Resolve its dates before approving this salary.')
    for row in overlaps:
        current = employee_gateway.get_doc('Employee Payroll Profile', row.name)
        if getdate(current.effective_from) == start:
            current.status = 'Inactive'
        else:
            current.effective_to = add_days(start, -1)
        current.save()
    desired.insert()

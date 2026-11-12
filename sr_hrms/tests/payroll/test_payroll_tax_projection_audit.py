"""Real approved tax declaration and generated payroll projection probes."""
import json
from datetime import date
from unittest.mock import patch
import frappe
from frappe.utils import getdate
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_senior_payroll_audit import TestSeniorPayrollAudit
from sr_hrms.services import employee_gateway as gateway


class TestPayrollTaxProjectionAudit(FrappeTestCase):
    def test_starter_new_regime_rule_handles_rebate_marginal_relief(self):
        from sr_hrms.setup.india_payroll import _tds_rule,_new_regime_slabs
        from sr_hrms.services.payroll_rules import calculate_rule
        rule=frappe._dict(_tds_rule('TDS_NEW','Marginal relief audit',{'TDS_NEW':'AUDIT'},_new_regime_slabs(),'2026-04-01'))
        rule.update(name='AUDIT',company='AUDIT',parameters=[frappe._dict(parameter_name=k,value=v)
            for k,v in rule.parameters.items()],slabs=[frappe._dict(row) for row in rule.slabs])
        context=frappe._dict(taxable_income=1210000/12,previous_employer_income=0,annual_exemptions=0,
            annual_deductions=0,standard_deduction=0,annual_projected_taxable_income=1210000,
            new_regime=1,old_regime=0,surcharge_rate=0,previous_employer_tds=0,tds_deducted_ytd=0,months_remaining=12)
        result=calculate_rule(rule,context,frappe._dict(rule_overrides=[]),'AUDIT','2026-04-01','2026-04-30',
            frappe._dict(rounding_method='Half Up',decimal_precision=2))
        print('TAX_MARGINAL_RELIEF_AUDIT '+json.dumps(dict(taxable_income=1210000,
            expected_monthly=866.67,actual_monthly=result.amount)),flush=True)
        self.assertEqual(result.amount,866.67,'Starter new-regime tax needs rebate marginal relief: 10000 tax plus 4% cess, spread over 12 months')

    def test_new_joiner_projection_uses_only_employed_financial_year_months(self):
        from sr_hrms.setup.india_payroll import _tds_rule,_new_regime_slabs,_ensure_rule
        audit=TestSeniorPayrollAudit(methodName='runTest')
        # Keep this six-month projection scenario stable when CI runs next month.
        with patch('sr_hrms.tests.payroll.test_payroll.today', return_value='2026-11-12'):
            audit.setUp()
        f=audit.f
        employee=f._employee_with_payroll(original_joining_date=f.period_start,current_company_joining_date=f.period_start)
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        assignment.update(dict(monthly_gross=150000,base_salary=150000,pf_override_method='Not Applicable'));assignment.save()
        profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name})
        profile.update(dict(tds_applicable=1,tax_regime='New',tds_monthly_amount=0));profile.save()
        for row in f.structure.earnings:
            component=gateway.get_doc('Salary Component',row.salary_component)
            component.is_taxable=1;component.save()
        f.structure.save()
        day=getdate(f.period_start);year=day.year if day.month>=4 else day.year-1
        declaration=frappe.get_doc(dict(doctype='Payroll Tax Declaration',employee=employee.name,
            financial_year_start=date(year,4,1),financial_year_end=date(year+1,3,31),tax_regime='New',
            standard_deduction=75000,previous_employer_income=0,previous_employer_tds=0,
            change_reason='New joiner annual projection audit')).insert()
        declaration.submit_for_approval();declaration.approve()
        component=f._component('Automatic new TDS','Deduction',abbr='AUTO_TDS')
        rule=_ensure_rule(f.company.name,f.period_start,
            _tds_rule('TDS_NEW','Automatic new TDS',{'TDS_NEW':component.name},_new_regime_slabs(),f.period_start))
        rule.activate()
        f.structure.append('deductions',dict(salary_component=component.name,component_type='Deduction',
            rule_mode='Approved Payroll Rule'));f.structure.save()
        _,slips=audit.generate();slip=slips[0]
        self.assertEqual(slip.taxable_income,150000,'Audit salary must be taxable before testing its annual projection')
        months=((3-day.month)%12)+1
        expected_projection=150000*months-75000
        print('TAX_PROJECTION_AUDIT '+json.dumps(dict(joined=f.period_start,months_employed=months,
            expected_projection=expected_projection,gross=slip.gross_pay,tds=slip.tds_amount,
            rules=json.loads(slip.calculation_snapshot)['rules']),default=str),flush=True)
        self.assertEqual(months,6,'This November audit expects an October joiner with six remaining months')
        self.assertEqual(slip.tds_amount,0,'Six months of 150000 salary less configured standard deduction is below the configured rebate limit')

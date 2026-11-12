import frappe
from frappe.utils import add_days, date_diff
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_senior_payroll_audit import TestSeniorPayrollAudit, money
from sr_hrms.services import employee_gateway as gateway


class TestCTCEffectiveDates(FrappeTestCase):
    def test_proration_rounds_money_after_exact_day_fraction(self):
        from sr_hrms.services.payroll_rules import calculate_rule
        rule=frappe._dict(name='Precision',rule_name='Precision',company='Test',parameters=[],
            template_code='AUDIT',salary_component='Test',calculation_method='Formula',
            formula='basic * 0.12',proration_method='Attendance',category='Employer Contribution')
        result=calculate_rule(rule,frappe._dict(basic=9610.99,salary_proration_factor=30/31),
            frappe._dict(rule_overrides=[]),'Test','2026-10-01','2026-10-31',
            frappe._dict(rounding_method='Half Up',decimal_precision=2))
        self.assertEqual(result.amount,1116.11)

    def test_zero_calendar_proration_does_not_become_full_pay(self):
        from sr_hrms.services.payroll_rules import calculate_rule
        rule=frappe._dict(name='Zero',rule_name='Zero',company='Test',parameters=[],
            template_code='AUDIT',salary_component='Test',calculation_method='Fixed Amount',
            fixed_amount=1000,proration_method='Calendar',category='Employer Contribution')
        result=calculate_rule(rule,frappe._dict(calendar_proration_factor=0),
            frappe._dict(rule_overrides=[]),'Test','2026-10-01','2026-10-31',
            frappe._dict(rounding_method='Half Up',decimal_precision=2))
        self.assertEqual(result.amount,0)

    def test_employer_rate_revision_keeps_full_month_ctc_fixed(self):
        audit=TestSeniorPayrollAudit(methodName='runTest');audit.setUp();f=audit.f
        employee=audit.employee(21000)
        f.structure.earnings[1].formula='base_salary - basic';f.structure.save()
        component=f._component('Employer cost','Earning',abbr='ERCOST')
        dates=((f.period_start,add_days(f.period_start,14),1000),
               (add_days(f.period_start,15),f.period_end,2000))
        for start,end,cost in dates:
            rule=gateway.get_doc(dict(doctype='Payroll Rule',company=f.company.name,
                rule_name='Dated employer '+str(cost),salary_component=component.name,
                template_code='AUDIT_EMPLOYER',category='Employer Contribution',effective_from=start,
                effective_to=end,calculation_method='Formula',formula=str(cost),proration_method='None',
                affects_gross=0,affects_net_pay=0,affects_ctc=1,affects_taxable_income=0,
                change_reason='CTC effective date regression')).insert()
            rule.activate()
        f.structure.append('earnings',dict(salary_component=component.name,component_type='Earning',
                                         rule_mode='Approved Payroll Rule'));f.structure.save()
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        assignment.update(dict(from_date=f.period_start,salary_basis='Annual CTC',annual_ctc=252000));assignment.save()
        _,slips=audit.generate();slip=slips[0]
        days=date_diff(f.period_end,f.period_start)+1
        expected_cost=money((1000*15+2000*(days-15))/days)
        self.assertEqual(slip.employer_contribution_total,expected_cost)
        self.assertEqual(slip.gross_pay,money(21000-expected_cost))
        self.assertEqual(slip.total_ctc,21000)

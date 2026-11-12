"""Independent audit probes: real rows and generated slips, no money/OT mocks."""
import json
import frappe
from frappe.utils import add_days, getdate
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_senior_payroll_audit import TestSeniorPayrollAudit
from sr_hrms.services import employee_gateway as gateway


class TestPayrollDeepAudit(FrappeTestCase):
    def setUp(self):
        self.audit=TestSeniorPayrollAudit(methodName='runTest');self.audit.setUp()
        self.f=self.audit.f

    def trace(self, **values):
        print('DEEP_PAYROLL '+json.dumps(dict(test=self._testMethodName,**values),default=str),flush=True)

    def ot_rule(self, component, rate, start=None, end=None):
        rule=gateway.get_doc(dict(doctype='Payroll Rule',company=self.f.company.name,
            rule_name='Audit OT '+str(rate),salary_component=component.name,
            category='Earning',effective_from=start or self.f.period_start,effective_to=end,
            calculation_method='Quantity x Rate',quantity_variable='overtime_hours',
            use_recorded_overtime=1,overtime_rate_formula=str(rate),proration_method='None',
            affects_gross=1,affects_net_pay=1,affects_ctc=1,affects_taxable_income=1,
            change_reason='Isolated end-to-end OT audit')).insert()
        rule.activate()

    def ot_case(self, rate, expected, revision=False):
        employee=self.audit.employee(48000)
        self.audit.policy()
        component=self.f._component('Real OT','Earning',abbr='REALOT',depends_on_payment_days=0)
        if revision:
            self.ot_rule(component,100,end=add_days(self.f.period_start,14))
            self.ot_rule(component,200,start=add_days(self.f.period_start,15))
        else:self.ot_rule(component,rate)
        self.f.structure.append('earnings',dict(salary_component=component.name,
            component_type='Earning',rule_mode='Approved Payroll Rule'));self.f.structure.save()
        days=[getdate(row.attendance_date) for row in gateway.get_all('Attendance',
            filters={'employee':employee.name},fields=['attendance_date'],order_by='attendance_date')]
        if revision:
            self.audit.ot(employee,days[0],minutes=75,approved=60)
            second=next(day for day in days if day>=getdate(add_days(self.f.period_start,15)))
            self.audit.ot(employee,second,minutes=150,approved=120)
        else:self.audit.ot(employee,days[0],minutes=210,approved=180)
        entry,slips=self.audit.generate();slip=slips[0]
        actual=sum(row.amount for row in slip.earnings if row.salary_component==component.name)
        self.trace(rate=rate,revision=revision,expected_ot=expected,actual_ot=actual,
                   gross=slip.gross_pay,net=slip.net_pay,slip=slip.name)
        self.assertEqual(actual,expected);self.assertEqual(slip.gross_pay,48000+expected)
        self.assertEqual(slip.net_pay,48000+expected)
        self.assertEqual(entry.generate_salary_slips(),[])
        slip.reload();self.assertEqual(slip.gross_pay,48000+expected)

    def test_real_payslip_ot_rate_100(self):self.ot_case(100,300)
    def test_real_payslip_ot_rate_200(self):self.ot_case(200,600)
    def test_real_payslip_salary_based_ot(self):self.ot_case('basic / 30 / 8 * 2',600)
    def test_real_payslip_mid_month_ot_rate_change(self):self.ot_case('100 then 200',500,True)

    def test_pf_percentage_caps_reach_actual_slips(self):
        expected={}
        for mode,rate,cap,payment in [('Percentage of Basic',12,15000,1800),
                                     ('Percentage of Gross',10,20000,2000),('Not Applicable',0,0,0)]:
            employee=self.audit.employee(48000)
            assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
            assignment.update(dict(pf_override_method=mode,pf_override_rate=rate,pf_override_wage_limit=cap));assignment.save()
            expected[employee.name]=payment
        _,slips=self.audit.generate()
        for slip in slips:
            self.trace(employee=slip.employee,pf=slip.pf_employee_contribution,expected=expected[slip.employee],net=slip.net_pay)
            self.assertEqual(slip.pf_employee_contribution,expected[slip.employee])
            self.assertEqual(slip.net_pay,48000-expected[slip.employee])

    def test_mixed_legacy_and_approved_pf_must_not_deduct_twice(self):
        employee=self.audit.employee(48000)
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        assignment.update(dict(pf_override_method='Percentage of Basic',pf_override_rate=12,pf_override_wage_limit=15000));assignment.save()
        self.audit.rule('Approved employee PF','EPF_EMPLOYEE','basic * 0.12')
        _,slips=self.audit.generate();slip=slips[0]
        self.trace(expected_pf=1800,actual_total_deduction=slip.total_deduction,
                   displayed_pf=slip.pf_employee_contribution,net=slip.net_pay)
        self.assertEqual(slip.total_deduction,1800,'Duplicate legacy/approved employee PF must be rejected or calculated once')

    def test_legacy_employer_pf_is_in_cost_totals(self):
        employee=self.audit.employee(48000)
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        assignment.update(dict(pf_override_method='Percentage of Basic',pf_override_rate=12,pf_override_wage_limit=15000));assignment.save()
        _,slips=self.audit.generate();slip=slips[0]
        self.trace(gross=slip.gross_pay,employer_pf_displayed=slip.pf_employer_contribution,
            employer_total=slip.employer_contribution_total,total_ctc=slip.total_ctc)
        self.assertGreaterEqual(slip.employer_contribution_total,slip.pf_employer_contribution,
            'Displayed employer PF must be included in employer cost, or require an explicit employer rule instead of showing unaccounted PF')

    def test_legacy_tds_respects_assignment_overrides(self):
        expected={}
        for mode,value in [('Not Applicable',0),('Fixed Monthly Amount',700)]:
            employee=self.audit.employee(48000)
            profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name})
            profile.update(dict(tds_applicable=1,tds_monthly_amount=500));profile.save()
            assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
            assignment.update(dict(tds_override_method=mode,tds_override_amount=value));assignment.save()
            expected[employee.name]=value
        _,slips=self.audit.generate()
        for slip in slips:
            self.trace(expected_tds=expected[slip.employee],actual_tds=slip.tds_amount,net=slip.net_pay)
            with self.subTest(expected=expected[slip.employee]):self.assertEqual(slip.tds_amount,expected[slip.employee])

    def test_tds_profile_off_blocks_approved_deduction(self):
        employee=self.audit.employee(48000)
        profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name})
        profile.tds_applicable=0;profile.save()
        self.audit.rule('Approved TDS','TDS','500')
        _,slips=self.audit.generate();slip=slips[0]
        self.trace(profile_tds_applicable=0,actual_tds=slip.tds_amount,total_deduction=slip.total_deduction)
        self.assertEqual(slip.total_deduction,0,'Disabled employee TDS must not be charged by an automatic approved TDS rule')

    def test_profile_tax_regime_is_not_silently_lost(self):
        employee=self.audit.employee(150000)
        profile=gateway.get_doc('Employee Payroll Profile',{'employee':employee.name})
        profile.update(dict(tds_applicable=1,tax_regime='New'));profile.save()
        component=self.f._component('New regime TDS','Deduction',abbr='NRTDS')
        rule=gateway.get_doc(dict(doctype='Payroll Rule',company=self.f.company.name,
            rule_name='Regime audit',salary_component=component.name,template_code='TDS_NEW',
            category='Employee Deduction',effective_from=self.f.period_start,calculation_method='Formula',
            formula='500',condition_expression='new_regime',proration_method='None',
            affects_gross=0,affects_net_pay=1,affects_ctc=0,affects_taxable_income=0,
            change_reason='Audit profile regime selection')).insert();rule.activate()
        self.f.structure.append('deductions',dict(salary_component=component.name,component_type='Deduction',
            rule_mode='Approved Payroll Rule'));self.f.structure.save()
        _,slips=self.audit.generate();slip=slips[0]
        self.trace(profile_regime='New',declarations=0,expected_configured_tds=500,actual_tds=slip.tds_amount)
        self.assertEqual(slip.tds_amount,500,'Use the selected profile regime, or block incomplete tax setup instead of silent zero TDS')

    def test_esi_continues_after_mid_contribution_period_raise(self):
        employee=self.audit.employee(21000,esi=1)
        self.audit.rule('Employee ESI','ESI_EMPLOYEE','gross * 0.0075 if gross <= 21000 else 0')
        assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
        revision=frappe.copy_doc(assignment)
        revision.update(dict(from_date=add_days(self.f.period_start,15),to_date=None,
            monthly_gross=22000,base_salary=22000,change_reason='Raise after contribution period began'))
        revision.insert()
        _,slips=self.audit.generate();slip=slips[0]
        self.trace(start_wage=21000,revised_wage=22000,gross=slip.gross_pay,esi=slip.total_deduction,
                   period_start=self.f.period_start,raise_date=revision.from_date)
        self.assertGreater(slip.total_deduction,0,'ESI coverage must continue through the contribution period after a covered employee receives a raise')

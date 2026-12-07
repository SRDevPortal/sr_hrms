import json,unittest
from unittest.mock import patch
import frappe
from frappe.utils import add_days,date_diff
from sr_hrms.services.payroll_rules import calculate_rule,calculate_effective_rule
from sr_hrms.services.company_pf import validate_policy
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_senior_payroll_audit import TestSeniorPayrollAudit as Fixture
from sr_hrms.services import employee_gateway as g

class PFPolicyMath(unittest.TestCase):
    def test_explicit_caps_and_no_cap_preserve_legacy_limit(self):
        self.assertEqual(self.calc(self.rule(maximum_amount=1000)).amount,500)
        self.assertEqual(self.calc(self.rule(maximum_amount=1000,pf_cap_mode='Existing limit')).amount,500)
        self.assertEqual(self.calc(self.rule(maximum_amount=1000,pf_cap_mode='No maximum')).amount,600)
        self.assertEqual(self.calc(self.rule(maximum_amount=1000,pf_cap_mode='Maximum monthly contribution')).amount,500)

    def test_invalid_explicit_caps(self):
        from sr_hrms.services.company_pf import contribution_cap
        for amount in (0,-1,float('inf'),float('nan')):
            with self.subTest(amount=amount),self.assertRaises(frappe.ValidationError):
                contribution_cap(self.rule(pf_cap_mode='Maximum monthly contribution',maximum_amount=amount))

    def test_company_rules_use_other_allowance_not_hra_with_separate_caps(self):
        from sr_hrms.services.pf_cost_sharing import BOTH, EXTRA, COMPANY_RULES, recovery_amount
        for mode in (BOTH,EXTRA):
            for wages in (10000,25000,40000):
                for factor in (0,.5,1):
                    results=[]
                    for employer in (False,True):
                        cap,rate=(2500,10) if employer else (3000,12)
                        rule=self.rule(template_code='EPF_EMPLOYER' if employer else 'EPF_EMPLOYEE',
                            category='Employer Contribution' if employer else 'Employee Deduction',
                            affects_net_pay=not employer,affects_ctc=employer,
                            pf_wage_base='basic + other',calculation_base='basic + other',percentage=rate,
                            pf_cap_mode='Maximum monthly contribution',maximum_amount=cap)
                        a=frappe._dict(salary_basis='Monthly Gross',pf_cost_mode=mode,pf_share_method=COMPANY_RULES,
                            pf_override_method='Company Rule',rule_overrides=[],pf_share_base='Basic + HRA',pf_share_rate=99)
                        ctx=frappe._dict(basic=wages*.6,other=wages*.4,hra=99999,salary_proration_factor=factor)
                        result=calculate_rule(rule,ctx,a,'TEST','2026-11-01','2026-11-30',frappe._dict(rounding_method='Half Up',decimal_precision=2))
                        self.assertEqual(result.amount,min(wages*rate/100,cap)*factor)
                        results.append(result.amount)
                    self.assertEqual(recovery_amount(a,results[1]),results[1] if mode==BOTH else 0)

    def rule(self,**kw):
        r=frappe._dict(name='PF',rule_name='PF policy',company='TEST',salary_component='PF',template_code='EPF_EMPLOYEE',
            pf_configurable_policy=1,pf_wage_base='basic',category='Employee Deduction',calculation_method='Percentage',
            calculation_base='basic',percentage=12,parameters=[],slabs=[],proration_method='Attendance',result_period='Monthly',
            affects_gross=0,affects_net_pay=1,affects_ctc=0,affects_taxable_income=0,minimum_amount=0,maximum_amount=0,rounding_method='Half Up')
        r.update(kw);return r
    def calc(self,rule=None,mode='Company Rule',**override):
        assignment=frappe._dict(name='TEST',pf_override_method=mode,rule_overrides=[],**override)
        context=frappe._dict(basic=10000,hra=5000,da=2000,monthly_gross=24000,gross=12000,salary_proration_factor=.5,calendar_proration_factor=.5,payroll_month_days=30)
        return calculate_rule(rule or self.rule(),context,assignment,'TEST','2026-11-01','2026-11-30',frappe._dict(rounding_method='Half Up',decimal_precision=2))
    def test_bases_and_independent_rates(self):
        for base,wages in [('basic',10000),('basic + hra',15000),('basic + da',12000),('monthly_gross',24000)]:
            for rate in (0,5,12,18):
                with self.subTest(base=base,rate=rate):
                    r=self.calc(self.rule(pf_wage_base=base,calculation_base=base,percentage=rate))
                    self.assertEqual(r.amount,wages*rate/100*.5);self.assertEqual(r.pf_wages,wages*.5)
    def test_wage_ceiling_and_contribution_cap_before_proration(self):
        r=self.calc(self.rule(pf_wage_base='min(monthly_gross, 15000)',calculation_base='min(monthly_gross, 15000)',maximum_amount=1500))
        self.assertEqual((r.monthly_amount,r.amount,r.pf_wages),(1500,750,7500))
    def test_fixed_custom_formula_rounding_and_no_proration(self):
        self.assertEqual(self.calc(self.rule(calculation_method='Fixed Amount',fixed_amount=1000,pf_wage_base='0')).amount,500)
        self.assertEqual(self.calc(self.rule(calculation_method='Formula',formula='min(basic + da, 11000) * 0.1',pf_wage_base='min(basic + da, 11000)')).amount,550)
        self.assertEqual(self.calc(self.rule(proration_method='None')).amount,1200)
        self.assertEqual(self.calc(self.rule(calculation_method='Fixed Amount',fixed_amount=1000.01,pf_wage_base='0')).amount,500.01)
    def test_explicit_employee_choices_take_priority_over_condition(self):
        rule=self.rule(condition_expression='0')
        self.assertEqual(self.calc(rule,mode='Fixed Employee Contribution',pf_override_amount=800).amount,400)
        self.assertEqual(self.calc(rule,mode='Percentage of Gross',pf_override_rate=5,pf_override_wage_limit=15000).amount,375)
        self.assertEqual(self.calc(rule).amount,0)
        self.assertEqual(self.calc(mode='Not Applicable').amount,0)
    def test_legacy_opt_out_preserves_twelve_percent_basic_hra(self):
        r=self.calc(self.rule(pf_configurable_policy=0,percentage=5))
        self.assertEqual(r.amount,900)
    def test_employer_is_separate_and_disabled_by_not_applicable(self):
        r=self.rule(template_code='EPF_EMPLOYER',category='Employer Contribution',affects_net_pay=0,affects_ctc=1,percentage=10)
        result=self.calc(r);self.assertEqual(result.amount,500);self.assertFalse(result.affects_net_pay);self.assertTrue(result.affects_ctc)
        self.assertEqual(self.calc(r,mode='Not Applicable').amount,0)
    def test_snapshot_captures_actual_policy_and_wages(self):
        s=json.loads(self.calc().snapshot)
        self.assertEqual(s['company_pf_policy']['source'],'Configured Company PF Policy');self.assertEqual(s['pf_wages'],5000)
    def test_zero_attendance_and_calendar_proration(self):
        r=self.rule(calculation_method='Fixed Amount',fixed_amount=1200,pf_wage_base='0',proration_method='Calendar')
        self.assertEqual(self.calc(r).amount,600)
        with patch('sr_hrms.services.payroll_rules.employee_statutory_override',return_value=None):
            result=calculate_rule(self.rule(),frappe._dict(basic=10000,salary_proration_factor=0),frappe._dict(rule_overrides=[]),'TEST','2026-11-01','2026-11-30',frappe._dict(rounding_method='Half Up',decimal_precision=2))
        self.assertEqual((result.amount,result.pf_wages),(0,0))
    def test_negative_formula_result_is_not_silently_clamped(self):
        with self.assertRaises(frappe.ValidationError):self.calc(self.rule(calculation_method='Formula',formula='-100'))
    def test_invalid_accounting_and_double_proration_are_blocked(self):
        for kw in [dict(affects_ctc=1),dict(percentage=-1),dict(percentage=101),dict(pf_wage_base='gross',calculation_base='gross'),dict(pf_wage_base='hra')]:
            with self.subTest(kw=kw),self.assertRaises(frappe.ValidationError):validate_policy(self.rule(**kw),{'basic','hra','gross'})
    def test_invalid_wage_expression_is_rejected(self):
        with self.assertRaises(frappe.ValidationError):validate_policy(self.rule(pf_wage_base='__import__("os")',calculation_base='__import__("os")'),{'basic'})
    def test_dated_revisions_aggregate_pf_wages_once(self):
        a=self.rule();b=self.rule(name='PF2',pf_wage_base='monthly_gross',calculation_base='monthly_gross',percentage=10)
        context=frappe._dict(basic=10000,monthly_gross=20000,salary_proration_factor=.5,payroll_month_days=30,calendar_proration_factor=.5)
        _,r=calculate_effective_rule('TEST','PF',context,frappe._dict(name='TEST',pf_override_method='Company Rule',rule_overrides=[]),'TEST','2026-11-01','2026-11-30',frappe._dict(rounding_method='Half Up',decimal_precision=2),rule_segments=[frappe._dict(rule=a,start='2026-11-01',end='2026-11-15'),frappe._dict(rule=b,start='2026-11-16',end='2026-11-30')])
        self.assertEqual(r.amount,800);self.assertEqual(r.pf_wages,7500)

class PFPolicyIntegration(FrappeTestCase):
    def setUp(self):
        self.audit=Fixture(methodName='runTest');self.audit.setUp();self.f=self.audit.f
        self.employee=self.audit.employee(20000,esi=0)
        self.assignment=g.get_doc('Salary Structure Assignment',{'employee':self.employee.name})
        self.assignment.pf_override_method='Company Rule';self.assignment.save()
    def policy(self,employer=False,**values):
        component=self.f._component('Configured employer PF' if employer else 'Configured employee PF','Earning' if employer else 'Deduction',abbr='CFER' if employer else 'CFEE')
        data=dict(doctype='Payroll Rule',company=self.f.company.name,rule_name='Configured PF',salary_component=component.name,
            template_code='EPF_EMPLOYER' if employer else 'EPF_EMPLOYEE',category='Employer Contribution' if employer else 'Employee Deduction',
            pf_configurable_policy=1,pf_wage_base='basic',effective_from=self.f.period_start,calculation_method='Percentage',calculation_base='basic',percentage=12,
            proration_method='Attendance',result_period='Monthly',affects_gross=0,affects_net_pay=0 if employer else 1,affects_ctc=1 if employer else 0,affects_taxable_income=0,change_reason='Isolated PF UAT')
        data.update(values);rule=g.get_doc(data).insert();rule.activate()
        self.f.structure.append('earnings' if employer else 'deductions',dict(salary_component=component.name,component_type='Earning' if employer else 'Deduction',rule_mode='Approved Payroll Rule'))
        self.f.structure.save();return rule
    def generate(self):return self.audit.generate()
    def test_gross_employee_employer_and_export_reconcile(self):
        self.policy();self.policy(True,percentage=10)
        _,slips=self.generate();s=slips[0]
        self.assertEqual((s.gross_pay,s.pf_employee_contribution,s.pf_employer_contribution,s.net_pay,s.total_ctc),(20000,1200,1000,18800,21000))
        self.assertEqual(s.pf_wages,10000)
        from sr_hrms.services.salary_export import salary_row
        row=salary_row(1,s,g.get_doc('Employee HRO',self.employee.name))
        self.assertEqual(row[-5],1000);self.assertEqual(row[-4],18800)
    def test_ctc_solver_preserves_total_and_net(self):
        self.policy();self.policy(True)
        self.assignment.update(dict(from_date=self.f.period_start,salary_basis='Annual CTC',annual_ctc=240000));self.assignment.save()
        _,slips=self.generate();s=slips[0]
        self.assertEqual(s.total_ctc,20000)
        self.assertAlmostEqual(s.gross_pay+s.pf_employer_contribution,20000,places=2)
        self.assertAlmostEqual(s.net_pay,s.gross_pay-s.pf_employee_contribution,places=2)
        self.assertEqual(s.pf_employee_contribution,s.pf_employer_contribution)
    def test_actual_employee_override_precedes_company_policy(self):
        self.policy();self.policy(True,percentage=10)
        self.assignment.update(dict(pf_override_method='Fixed Employee Contribution',pf_override_amount=700));self.assignment.save()
        _,slips=self.generate();s=slips[0]
        self.assertEqual((s.pf_employee_contribution,s.pf_employer_contribution,s.net_pay),(700,1000,19300))
    def test_duplicate_employee_pf_is_blocked(self):
        self.policy();self.policy()
        with self.assertRaises(frappe.ValidationError):self.generate()
    def test_invalid_employer_deduction_is_blocked(self):
        with self.assertRaises(frappe.ValidationError):self.policy(True,affects_net_pay=1)
    def test_dated_policy_versions_and_saved_history(self):
        first=self.policy();second=frappe.copy_doc(first);second.name=None;second.status='Draft';second.percentage=10;second.effective_from=add_days(self.f.period_start,15);second.insert();second.activate()
        first.reload();self.assertEqual(str(first.effective_to),str(add_days(self.f.period_start,14)))
        _,slips=self.generate();s=slips[0];days=date_diff(self.f.period_end,self.f.period_start)+1
        self.assertAlmostEqual(s.pf_employee_contribution,round((1200*15+1000*(days-15))/days,2),places=2)
        self.assertEqual(s.pf_wages,10000)
        second.percentage=30
        with self.assertRaises(frappe.ValidationError):second.save()
    def test_finalized_payroll_blocks_backdated_pf_change(self):
        rule=self.policy();entry,slips=self.generate();entry.submit_payroll();entry.mark_paid_and_lock()
        version=frappe.copy_doc(rule);version.name=None;version.status='Draft';version.percentage=10;version.insert()
        with self.assertRaises(frappe.ValidationError):version.activate()
        with self.assertRaises(frappe.ValidationError):rule.retire()
        self.assertEqual(slips[0].reload().pf_employee_contribution,1200)
    def test_salary_and_pf_rate_revisions_are_correlated(self):
        first=self.policy()
        start=add_days(self.f.period_start,15)
        version=frappe.copy_doc(first);version.name=None;version.status='Draft';version.percentage=10;version.effective_from=start;version.insert();version.activate()
        self.assignment.to_date=add_days(start,-1);self.assignment.save()
        revision=frappe.copy_doc(self.assignment);revision.name=None;revision.from_date=start;revision.to_date=None
        revision.monthly_gross=40000;revision.base_salary=40000;revision.insert()
        _,slips=self.generate();s=slips[0];days=date_diff(self.f.period_end,self.f.period_start)+1
        self.assertAlmostEqual(s.pf_employee_contribution,round((1200*15+2000*(days-15))/days,2),places=2)
        self.assertEqual(len(json.loads(next(r.rule_snapshot for r in s.deductions if r.salary_component==first.salary_component))['pf_segments']),2)
    def test_unpaid_day_uses_rate_for_its_own_effective_dates(self):
        first=self.policy();start=add_days(self.f.period_start,15)
        version=frappe.copy_doc(first);version.name=None;version.status='Draft';version.percentage=10;version.effective_from=start;version.insert();version.activate()
        attendance=g.get_all('Attendance',filters={'employee':self.employee.name,'attendance_date':['>=',start]},fields=['name'],limit_page_length=1)[0]
        # Synthetic persisted attendance fixture; no production record is changed.
        frappe.db.set_value('Attendance',attendance.name,{'status':'Absent','attendance_status':'Absent'})
        _,slips=self.generate();days=date_diff(self.f.period_end,self.f.period_start)+1
        self.assertAlmostEqual(slips[0].pf_employee_contribution,round((1200*15+1000*(days-16))/days,2),places=2)
    def test_ctc_with_employer_policy_revision_reconciles(self):
        self.f.structure.earnings[1].formula='base_salary - basic';self.f.structure.save()
        self.policy();first=self.policy(True)
        version=frappe.copy_doc(first);version.name=None;version.status='Draft';version.percentage=10;version.effective_from=add_days(self.f.period_start,15);version.insert();version.activate()
        days=date_diff(self.f.period_end,self.f.period_start)+1
        target=20000+round((1200*15+1000*(days-15))/days,2)
        self.assignment.update(dict(from_date=self.f.period_start,salary_basis='Annual CTC',annual_ctc=target*12));self.assignment.save()
        _,slips=self.generate();s=slips[0]
        self.assertAlmostEqual(s.total_ctc,target,places=2)
        self.assertAlmostEqual(s.net_pay,s.gross_pay-s.pf_employee_contribution,places=2)
    def test_ctc_rejects_unreconcilable_paise_without_increasing_budget(self):
        # October has 31 days. These rates jump from 19999.99 to 20000.01
        # when gross moves one paise; no exact 20000 solution exists.
        if date_diff(self.f.period_end,self.f.period_start)+1 != 31:
            self.skipTest('Exact rounding boundary uses a 31-day payroll period')
        self.f.structure.earnings[1].formula='base_salary - basic';self.f.structure.save()
        self.policy();first=self.policy(True)
        version=frappe.copy_doc(first);version.name=None;version.status='Draft';version.percentage=10;version.effective_from=add_days(self.f.period_start,15);version.insert();version.activate()
        self.assignment.update(dict(from_date=self.f.period_start,salary_basis='Annual CTC',annual_ctc=240000));self.assignment.save()
        with self.assertRaisesRegex(frappe.ValidationError,'cannot reconcile this CTC exactly'):self.generate()
    def test_hr_can_activate_and_approved_policy_cannot_be_deleted(self):
        from sr_hrms.tests.shared.factories import create_user,assign_company
        user=create_user('HR HRO');assign_company(user,self.f.company);frappe.set_user(user.name)
        rule=self.policy()
        self.assertEqual(rule.status,'Approved')
        with self.assertRaises(frappe.ValidationError):frappe.delete_doc('Payroll Rule',rule.name)
    def test_company_scope_is_enforced(self):
        from sr_hrms.tests.shared.factories import create_user,assign_company,create_company
        user=create_user('HR HRO');other=create_company();assign_company(user,other)
        rule=self.policy();frappe.set_user(user.name)
        from sr_hrms.services.company_pf import policy_summary
        with self.assertRaises(frappe.PermissionError):policy_summary(self.employee.name,self.f.structure.name,self.f.period_start)
        with self.assertRaises(frappe.PermissionError):rule.retire()
    def test_summary_exposes_effective_policy_and_employee_access_is_denied(self):
        rule=self.policy();self.policy(True)
        from sr_hrms.services.company_pf import policy_summary
        result=policy_summary(self.employee.name,self.f.structure.name,self.f.period_start)
        self.assertEqual(result['employee_source'],'Configured Company PF Policy')
        self.assertEqual(len(result['policies']),2)
        self.assertTrue(result['has_employee_pf_component'])
        self.assertTrue(result['has_employer_pf_rule'])
        self.assertTrue(result['has_payroll_profile'])
        disabled=policy_summary(self.employee.name,self.f.structure.name,self.f.period_start,method='Not Applicable')
        self.assertEqual(disabled['employer_source'],'Not Applicable (salary assignment)')
        from sr_hrms.tests.shared.factories import create_user,assign_company
        user=create_user('Employee HRO');assign_company(user,self.f.company);frappe.set_user(user.name)
        with self.assertRaises(frappe.PermissionError):policy_summary(self.employee.name,self.f.structure.name,self.f.period_start)

    def test_summary_reports_missing_profile_and_pf_components(self):
        from sr_hrms.services.company_pf import policy_summary
        self.f.structure.set('deductions', [])
        self.f.structure.save()
        frappe.db.set_value('Employee Payroll Profile', {'employee': self.employee.name}, 'status', 'Inactive')
        result=policy_summary(self.employee.name,self.f.structure.name,self.f.period_start)
        self.assertFalse(result['has_employee_pf_component'])
        self.assertFalse(result['has_employer_pf_rule'])
        self.assertFalse(result['has_payroll_profile'])


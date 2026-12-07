import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services.pf_cost_sharing import BOTH, EXTRA, validate_inputs, recovery_amount
from sr_hrms.services.payroll_rules import calculate_rule
from sr_hrms.tests.payroll.test_configurable_company_pf import PFPolicyMath, PFPolicyIntegration

class PFShareMath(unittest.TestCase):
    def calc(self, mode=BOTH, method='Percentage', factor=1, employer=False, **kw):
        a=frappe._dict(name='A',salary_basis='Monthly Gross',pf_override_method='Company Rule',
            pf_cost_mode=mode,pf_share_method=method,pf_share_base='Basic + HRA',pf_share_rate=12,pf_share_fixed_total=3600)
        a.update(kw)
        r=PFPolicyMath().rule(template_code='EPF_EMPLOYER' if employer else 'EPF_EMPLOYEE',
            category='Employer Contribution' if employer else 'Employee Deduction',affects_net_pay=not employer,affects_ctc=employer)
        return calculate_rule(r,frappe._dict(basic=13500,hra=6750,monthly_gross=27000,salary_proration_factor=factor),
            a,'E','2026-11-01','2026-11-30',frappe._dict(rounding_method='Half Up',decimal_precision=2))
    def test_percentage_both_modes_and_proration(self):
        for mode in (BOTH, EXTRA):
            for factor in (0,.5,1):
                for employer in (False,True):
                    self.assertEqual(self.calc(mode=mode,factor=factor,employer=employer).amount,2430*factor)
    def test_fixed_total_and_partial_attendance(self):
        for mode in (BOTH,EXTRA):
            for employer in (False,True):
                self.assertEqual(self.calc(mode,'Fixed total amount',.5,employer).amount,900)
    def test_ceiling_rate_and_base(self):
        self.assertEqual(self.calc(pf_share_wage_limit=15000).amount,1800)
        self.assertEqual(self.calc(pf_share_rate=10,pf_share_base='Basic').amount,1350)
        self.assertEqual(self.calc(pf_share_base='Monthly Gross').amount,3240)
    def test_recovery_is_exactly_employer_share(self):
        self.assertEqual(recovery_amount({'pf_cost_mode':BOTH},2430),2430)
        for mode in (EXTRA,'Use existing setup',None):self.assertEqual(recovery_amount({'pf_cost_mode':mode},2430),0)
    def test_invalid_or_conflicting_inputs_fail(self):
        for kw in [dict(salary_basis='Annual CTC'),dict(pf_override_method='Not Applicable'),dict(pf_share_rate=-1),
            dict(pf_share_base='Unknown'),dict(pf_share_rate=101),dict(pf_share_wage_limit=-1)]:
            with self.subTest(kw=kw),self.assertRaises(frappe.ValidationError):self.calc(**kw)
    def test_empty_legacy_settings_unchanged(self):validate_inputs(frappe._dict())

class PFShareIntegration(PFPolicyIntegration):
    def test_approved_company_rules_cap_both_shares_and_recover_once(self):
        self.policy(maximum_amount=900,pf_cap_mode='Maximum monthly contribution')
        self.policy(True,maximum_amount=700,pf_cap_mode='Maximum monthly contribution')
        self.assignment.update(dict(from_date=self.f.period_start,pf_cost_mode=BOTH,
            pf_share_method='Approved company rules',pf_share_base='Basic + HRA',pf_share_rate=12))
        self.assignment.save()
        _,slips=self.generate();s=slips[0]
        self.assertEqual((s.pf_employee_contribution,s.pf_employer_contribution),(900,700))
        self.assertEqual((s.net_pay,s.total_ctc),(18400,20000))
        recovery=[r for r in s.deductions if r.salary_component==self.assignment.pf_cost_component]
        self.assertEqual(len(recovery),1)
        self.assertEqual(recovery[0].amount,700)

    def configure(self,mode,method='Percentage'):
        self.policy();self.policy(True)
        self.assignment.update(dict(from_date=self.f.period_start,pf_cost_mode=mode,pf_share_method=method,pf_share_base='Basic',
            pf_share_rate=12,pf_share_fixed_total=3600))
        self.assignment.save()
    def verify(self,mode,method,each):
        self.configure(mode,method)
        _,slips=self.generate();s=slips[0]
        recovery=each if mode==BOTH else 0
        self.assertEqual((s.pf_employee_contribution,s.pf_employer_contribution),(each,each))
        self.assertEqual(s.net_pay,20000-each-recovery)
        self.assertEqual(s.total_ctc,20000+each-recovery)
        self.assertEqual(s.total_deduction,sum(r.amount for r in s.deductions))
        recovery_rows=[r for r in s.deductions if r.salary_component==self.assignment.pf_cost_component]
        self.assertEqual(len(recovery_rows),int(mode==BOTH))
    def test_new_percentage_both(self):self.verify(BOTH,'Percentage',1200)
    def test_new_percentage_extra(self):self.verify(EXTRA,'Percentage',1200)
    def test_new_fixed_both(self):self.verify(BOTH,'Fixed total amount',1800)
    def test_new_fixed_extra(self):self.verify(EXTRA,'Fixed total amount',1800)
    def test_new_history_protected(self):
        self.configure(BOTH);self.generate();self.assignment.pf_cost_mode=EXTRA
        with self.assertRaises(frappe.ValidationError):self.assignment.save()
    def test_new_requires_both_pf_rules(self):
        self.assignment.update(dict(pf_cost_mode=EXTRA,pf_share_method='Percentage',pf_share_base='Basic',pf_share_rate=12))
        with self.assertRaises(frappe.ValidationError):self.assignment.save()

    def test_new_midmonth_cost_mode_change(self):
        from frappe.utils import add_days,date_diff
        self.configure(BOTH,'Fixed total amount')
        start=add_days(self.f.period_start,15)
        self.assignment.to_date=add_days(start,-1);self.assignment.save()
        revision=frappe.copy_doc(self.assignment);revision.name=None;revision.from_date=start;revision.to_date=None
        revision.pf_cost_mode=EXTRA;revision.insert()
        _,slips=self.generate();s=slips[0]
        days=date_diff(self.f.period_end,self.f.period_start)+1
        recovery=round(1800*15/days,2)
        self.assertAlmostEqual(s.pf_employee_contribution,1800,places=2)
        self.assertAlmostEqual(s.pf_employer_contribution,1800,places=2)
        self.assertAlmostEqual(s.net_pay,20000-1800-recovery,places=2)
        self.assertAlmostEqual(s.total_ctc,21800-recovery,places=2)
    def test_new_component_is_company_scoped(self):
        self.configure(BOTH)
        from sr_hrms.services import employee_gateway as g
        c=g.get_doc('Salary Component',self.assignment.pf_cost_component)
        self.assertEqual(c.company,self.assignment.company)
        self.assertEqual(c.type,'Deduction')
        self.assertFalse(c.is_pf)

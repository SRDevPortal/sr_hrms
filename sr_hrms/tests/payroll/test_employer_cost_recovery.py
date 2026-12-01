from unittest.mock import patch
import frappe
from sr_hrms.services import salary_preview
from sr_hrms.services.employer_cost_recovery import line
from sr_hrms.tests.payroll.test_salary_preview import SalaryPreviewTest
from sr_hrms.tests.payroll.test_configurable_company_pf import PFPolicyIntegration, PFPolicyMath


class EmployerRecoveryPreview(SalaryPreviewTest):
    def test_four_annexure_cases_and_cap(self):
        for pf, esi, gross, expected in [(1,1,20000,15600),(1,0,20000,16400),
                (0,1,20000,19200),(0,0,25000,25000),(1,0,40000,34000)]:
            with self.subTest(pf=pf, esi=esi, gross=gross):
                self.structure.earnings = self.structure.earnings[:3]
                self.structure.deductions = []
                for name, code, category, formula in [
                    ('PF','EPF_EMPLOYEE','Employee Deduction','min(monthly_gross * 0.09, 3000)'),
                    ('EmployerPF','EPF_EMPLOYER','Employer Contribution','min(monthly_gross * 0.09, 3000)'),
                    ('ESI','','Employee Deduction','monthly_gross * 0.0075'),
                    ('EmployerESI','','Employer Contribution','monthly_gross * 0.0325')]:
                    if ('PF' in name and not pf) or ('ESI' in name and not esi):
                        continue
                    employer = category == 'Employer Contribution'
                    self.components[name] = frappe._dict(name=name,salary_component=name)
                    self.rules[name] = PFPolicyMath().rule(name=name,company='C',salary_component=name,
                        calculation_method='Formula',formula=formula,template_code=code,category=category,
                        pf_configurable_policy=int('PF' in name),pf_wage_base='monthly_gross * 0.75',
                        affects_ctc=int(employer),affects_net_pay=int(not employer),
                        recover_from_salary=int(employer),salary_recovery_component='Recovery')
                    self.structure['earnings' if employer else 'deductions'].append(
                        frappe._dict(salary_component=name,rule_mode='Approved Payroll Rule'))
                with patch('frappe.db.get_value',return_value=frappe._dict(company='C',type='Deduction',disabled=0)):
                    result=salary_preview.assignment_breakdown(dict(self.values,monthly_gross=gross))
                self.assertEqual(result['totals']['net'],expected)
                self.assertEqual(result['totals']['ctc'],gross)

    def test_duplicate_pf_recovery_rejected(self):
        rule=self.rules['EmployerPF'];rule.update(company='C',recover_from_salary=1,salary_recovery_component='R')
        with patch('frappe.db.get_value',return_value=frappe._dict(company='C',type='Deduction')):
            with self.assertRaises(frappe.ValidationError):
                line(rule,100,frappe._dict(pf_cost_mode='Both shares from salary'))

    def test_cross_company_recovery_rejected(self):
        rule=self.rules['EmployerPF'];rule.update(company='C',recover_from_salary=1,salary_recovery_component='R')
        with patch('frappe.db.get_value',return_value=frappe._dict(company='OTHER',type='Deduction')):
            with self.assertRaises(frappe.ValidationError):line(rule,100,frappe._dict())


class EmployerRecoveryIntegration(PFPolicyIntegration):
    def test_recovery_matches_real_slip_and_ctc(self):
        recovery=self.f._component('Employer cost allocation','Deduction',abbr='ERCA')
        self.policy()
        self.policy(True,recover_from_salary=1,salary_recovery_component=recovery.name)
        _,slips=self.generate();s=slips[0]
        self.assertEqual((s.gross_pay,s.pf_employee_contribution,s.pf_employer_contribution),
                         (20000,1200,1200))
        self.assertEqual((s.net_pay,s.total_ctc),(17600,20000))
        self.assertEqual(sum(r.amount for r in s.deductions if r.salary_component==recovery.name),1200)

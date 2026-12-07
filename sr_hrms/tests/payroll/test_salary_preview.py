import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import salary_preview as preview
from sr_hrms.tests.payroll.test_configurable_company_pf import PFPolicyMath


class SalaryPreviewTest(unittest.TestCase):
    def setUp(self):
        self.structure = frappe._dict(company='C', currency='INR', earnings=[], deductions=[])
        self.components = {}
        for name, fraction, basic in [('Basic', .5, 1), ('HRA', .25, 0), ('Other', .25, 0)]:
            self.components[name] = frappe._dict(name=name, salary_component=name, component_name=name,
                abbr=name, is_basic=basic)
            self.structure.earnings.append(frappe._dict(salary_component=name, formula=f'base_salary * {fraction}', rule_mode='Legacy Amount / Formula'))
        self.rules = {}
        for name, employer in [('PF', False), ('EmployerPF', True)]:
            self.components[name] = frappe._dict(name=name, salary_component=name)
            self.rules[name] = PFPolicyMath().rule(name=name, salary_component=name, pf_wage_base='basic + hra',
                calculation_base='basic + hra', category='Employer Contribution' if employer else 'Employee Deduction',
                template_code='EPF_EMPLOYER' if employer else 'EPF_EMPLOYEE', affects_ctc=int(employer), affects_net_pay=int(not employer))
            self.structure['earnings' if employer else 'deductions'].append(frappe._dict(salary_component=name,rule_mode='Approved Payroll Rule'))
        self.values = dict(employee='E', salary_structure='S', from_date='2026-11-01', salary_basis='Monthly Gross',
            monthly_gross=27000, pf_override_method='Company Rule')
        def get_doc(dt, name):
            return frappe._dict(company='C') if dt == 'Employee HRO' else self.structure if dt == 'Salary Structure' else self.components[name]
        self.patches = [patch.object(preview.g,'get_doc',side_effect=get_doc), patch.object(preview.g,'get_all',return_value=[]),
            patch.object(preview,'require_company_payroll_manager'), patch.object(preview,'ordered_rule_rows',side_effect=lambda rows,*args: rows),
            patch.object(preview,'approved_rule',side_effect=lambda company,name,day:self.rules[name]),
            patch.object(preview,'company_payroll_settings',return_value=frappe._dict(rounding_method='Half Up',decimal_precision=2))]
        for p in self.patches: p.start(); self.addCleanup(p.stop)

    def test_basic_hra_pf_separate_from_gross_and_net(self):
        data = preview.assignment_breakdown(self.values)
        self.assertEqual(data['totals'], dict(gross=27000, deductions=2430, employer=2430, additions=0, recovery=0, net=24570, ctc=29430))
        self.assertTrue(data['notices'])

    def test_unsaved_ctc_based_earnings_and_both_pf_cost_modes(self):
        self.structure.earnings[0].formula = 'annual_ctc / 24'
        self.structure.earnings[1].formula = 'annual_ctc / 48'
        self.structure.earnings[2].formula = 'monthly_gross - basic - hra'
        for rule in self.rules.values():
            rule.update(pf_wage_base='basic + other', calculation_base='basic + other',
                        pf_cap_mode='Maximum monthly contribution', maximum_amount=3000)
        for mode, net, ctc in [('Both shares from salary', 25420, 31000),
                               ('Employer share paid extra', 28210, 33790)]:
            with patch('sr_hrms.services.payroll_rules.approved_rule', side_effect=lambda company,name,day:self.rules[name]):
                data = preview.assignment_breakdown(dict(self.values, monthly_gross=31000,
                    annual_ctc=0, pf_cost_mode=mode, pf_share_method='Approved company rules'))
            self.assertEqual([line['amount'] for line in data['lines'][:3]], [15500, 7750, 7750])
            self.assertEqual((data['totals']['net'], data['totals']['ctc']), (net, ctc))

    def test_approved_company_caps_preview_and_recovery(self):
        # Unequal HRA/Other makes an accidental Basic+HRA substitution visible.
        self.structure.earnings[1].formula='base_salary * .1'
        self.structure.earnings[2].formula='base_salary * .4'
        for rule in self.rules.values():
            rule.update(pf_wage_base='basic + other',calculation_base='basic + other',
                pf_cap_mode='Maximum monthly contribution',maximum_amount=3000)
        for gross,each in [(20000,2160),(40000,3000),(60000,3000)]:
            with patch('sr_hrms.services.payroll_rules.approved_rule',side_effect=lambda company,name,day:self.rules[name]):
                data=preview.assignment_breakdown(dict(self.values,monthly_gross=gross,
                    pf_cost_mode='Both shares from salary',pf_share_method='Approved company rules',
                    pf_share_base='Basic + HRA',pf_share_rate=99))
            self.assertEqual(data['totals']['deductions'],2*each)
            self.assertEqual(data['totals']['recovery'],each)
            self.assertEqual(data['totals']['net'],gross-2*each)
            self.assertEqual(data['totals']['ctc'],gross)

    def test_opt_out_and_employee_override_preserve_employer_rule(self):
        for mode, employee, employer, extra in [('Not Applicable',0,0,{}), ('Fixed Employee Contribution',1800,2430,dict(pf_override_amount=1800)),
                ('Percentage of Basic',1620,2430,dict(pf_override_rate=12))]:
            with self.subTest(mode=mode):
                data = preview.assignment_breakdown(dict(self.values,pf_override_method=mode,**extra))
                self.assertEqual((data['totals']['deductions'],data['totals']['employer']),(employee,employer))

    def test_cross_company_rejected(self):
        self.structure.company='OTHER'
        with self.assertRaises(frappe.PermissionError): preview.assignment_breakdown(self.values)

    def test_variable_component_is_explicitly_partial(self):
        self.structure.earnings[2].formula='overtime_hours * 100'
        data=preview.assignment_breakdown(self.values)
        self.assertTrue(data['incomplete'])
        self.assertIsNone(data['lines'][2]['amount'])

    def test_approved_formula_description(self):
        lines=preview.describe(self.structure,'2026-11-01')
        self.assertEqual(lines[-1]['calculation'],'(basic + hra) x 12.0%')
        self.assertEqual(lines[-2]['category'],'Employer Contribution')

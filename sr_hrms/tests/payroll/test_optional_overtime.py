import json
from unittest.mock import patch
import frappe
from frappe.utils import add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.payroll.test_configurable_payroll import TestConfigurablePayroll as Fixture
from sr_hrms.services.payroll_rules import calculate_effective_rule


class TestOptionalOvertime(FrappeTestCase):
    def setUp(self):
        self.f = Fixture(methodName='runTest')
        self.f.setUp()
        self.component = self.f._component('Overtime', 'OT')
        self.context = frappe._dict(overtime_hours=3, basic=24000, salary_proration_factor=.5,
                                   calendar_proration_factor=1, payroll_month_days=30)
        self.assignment = frappe._dict(name='TEST', rule_overrides=[])

    def rule(self, rate, start=None, end=None, automatic=True):
        rule = self.f._rule(self.component, '0', effective_from=start, effective_to=end)
        rule.calculation_method = 'Quantity x Rate'
        rule.quantity_variable = 'overtime_hours'
        rule.proration_method = 'None'
        rule.use_recorded_overtime = int(automatic)
        rule.overtime_rate_formula = str(rate)
        rule.save()
        return self.f._approve(rule)

    def calculate(self, end=None):
        return calculate_effective_rule(self.f.company.name, self.component.name, self.context,
            self.assignment, 'TEST-EMPLOYEE', self.f.effective_from,
            end or add_days(self.f.effective_from, 29))[1]

    def test_opt_in_quantity_times_rate_not_prorated_twice(self):
        self.rule(125)
        result = self.calculate()
        self.assertEqual(result.amount, 375)
        self.assertIn('3 hours', result.explanation)

    def test_legacy_quantity_rate_keeps_manual_input_behaviour(self):
        self.rule(125, automatic=False)
        self.assertEqual(self.calculate().amount, 0)

    def test_rate_formula_can_use_salary_variables(self):
        self.rule('basic / 30 / 8 * 2')
        self.assertEqual(self.calculate().amount, 600)

    def test_rate_revision_uses_hours_in_each_segment_once(self):
        self.rule(100, end=add_days(self.f.effective_from, 14))
        self.rule(200, start=add_days(self.f.effective_from, 15))
        with patch('sr_hrms.services.policy_overtime.overtime_hours', side_effect=[1, 2]) as quantity:
            result = self.calculate()
        self.assertEqual(result.amount, 500)
        self.assertEqual(quantity.call_count, 2)
        self.assertEqual(len(json.loads(result.snapshot)['effective_segments']), 2)

    def test_manual_inputs_cannot_duplicate_automatic_ot(self):
        self.rule(100)
        with patch('sr_hrms.services.payroll_rules.approved_variable_inputs', return_value=[frappe._dict(amount=100)]):
            with self.assertRaises(frappe.ValidationError): self.calculate()

    def test_zero_hours_do_not_apply_a_minimum_or_divide_by_zero(self):
        self.rule('basic / overtime_hours')
        self.context.overtime_hours = 0
        self.assertEqual(self.calculate().amount, 0)

    def test_negative_and_unsafe_rate_formulas_are_rejected(self):
        self.rule('-100')
        with self.assertRaises(frappe.ValidationError): self.calculate()
        with self.assertRaises(frappe.ValidationError): self.rule('__import__(1)')

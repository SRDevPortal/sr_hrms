"""Database-free boundary regressions using real Frappe date/currency utilities."""
import unittest
from datetime import date
from unittest.mock import patch

import frappe
from frappe.utils import getdate

from sr_hrms.services import holiday_benefits, hr_policy


class TestAuditPolicy(unittest.TestCase):
    def setUp(self):
        settings = patch.object(frappe, "get_system_settings", return_value="Banker's Rounding")
        settings.start()
        self.addCleanup(settings.stop)

    def test_special_date_whitespace_is_eligible(self):
        policy = frappe._dict(special_dates=" 2026-10-16 \n", eligible_holidays=0,
                              eligible_weekly_offs=0)
        with patch("sr_hrms.services.attendance.processor._effective_assignment",
                   return_value=frappe._dict(work_schedule="Audit", from_date="2026-01-01")), \
             patch.object(holiday_benefits.employee_gateway, "get_doc",
                          return_value=frappe._dict(holiday_list="Audit")), \
             patch("sr_hrms.services.attendance.processor._schedule_day",
                   return_value=frappe._dict(is_working_day=1)), \
             patch("sr_hrms.services.attendance.processor._is_holiday", return_value=False):
            self.assertTrue(holiday_benefits.eligible_off_day("Audit Employee", "Audit Company",
                                                           "2026-10-16", policy))

    def test_three_calendar_months_and_month_end(self):
        with patch.object(hr_policy, "policy_for", return_value=None):
            for start, expected in [("2026-01-10", date(2026, 4, 10)),
                                    ("2026-01-31", date(2026, 4, 30)),
                                    ("2023-11-30", date(2024, 2, 29)),
                                    ("2026-11-30", date(2027, 2, 28))]:
                with self.subTest(start=start):
                    self.assertEqual(getdate(hr_policy.comp_expiry("Audit", start)), expected)

    def test_six_months_exclusive_expiry(self):
        with patch.object(hr_policy, "policy_for",
                          return_value=frappe._dict(comp_off_months=6, expiry_inclusive=0)):
            self.assertEqual(getdate(hr_policy.comp_expiry("Audit", "2026-01-31")), date(2026, 7, 30))

    def test_double_pay_additional_amount_and_half_day(self):
        self.assertEqual(holiday_benefits.extra_pay(31000, "2026-01-10", 1), 1000)
        self.assertEqual(holiday_benefits.extra_pay(31000, "2026-01-10", .5), 500)
        self.assertEqual(holiday_benefits.extra_pay(28000, "2026-02-10", 1), 1000)

    def test_configured_basic_fixed_daily_rate(self):
        assignment = frappe._dict(monthly_basic_pay=26000, monthly_gross=31000)
        policy = frappe._dict(daily_salary_basis="Basic", daily_divisor="Fixed Days", fixed_days=26)
        self.assertEqual(hr_policy.daily_rate(assignment, "2026-01-10", policy)[0], 1000)

    def test_invalid_divisor_rejected(self):
        with patch.object(hr_policy.frappe, "throw", side_effect=ValueError):
            with self.assertRaises(ValueError):
                hr_policy.daily_rate(frappe._dict(monthly_basic_pay=1000), "2026-01-10",
                                    frappe._dict(daily_salary_basis="Basic", daily_divisor="Fixed Days", fixed_days=0))

    def test_payroll_conditional_skips_unused_division(self):
        from sr_hrms.services.payroll_rules import evaluate_expression
        with patch("sr_hrms.services.payroll_rules._", side_effect=lambda s: s), \
             patch.object(frappe, "throw", side_effect=ValueError):
            self.assertEqual(evaluate_expression("if(days > 0, gross / days, 0)",
                                                 {"days": 0, "gross": 31000}), 0)

    def test_payroll_boolean_guards_skip_unused_division(self):
        from sr_hrms.services.payroll_rules import evaluate_expression
        with patch("sr_hrms.services.payroll_rules._", side_effect=lambda s: s), \
             patch.object(frappe, "throw", side_effect=ValueError):
            self.assertFalse(evaluate_expression("days > 0 and gross / days > 100", {"days": 0, "gross": 31000}))
            self.assertTrue(evaluate_expression("days == 0 or gross / days > 100", {"days": 0, "gross": 31000}))

    def test_payroll_conditional_selected_branch_and_arity(self):
        from sr_hrms.services.payroll_rules import evaluate_expression
        with patch("sr_hrms.services.payroll_rules._", side_effect=lambda s: s), \
             patch.object(frappe, "throw", side_effect=ValueError):
            self.assertEqual(evaluate_expression("if(days > 0, gross / days, 0)", {"days": 31, "gross": 31000}), 1000)
            with self.assertRaises(ValueError):
                evaluate_expression("if(1, 2)", {})

    def test_leave_cumulative_accrual_has_no_annual_rounding_drift(self):
        from sr_hrms.services.leave_accrual import monthly_entitlement
        rule = frappe._dict(annual_allocation=8, monthly_credit_from_annual=1)
        self.assertEqual(monthly_entitlement(rule, 1), .67)
        self.assertEqual(monthly_entitlement(rule, 6), 4)
        self.assertEqual(monthly_entitlement(rule, 12), 8)

    def test_payroll_formula_rejects_code_and_unknown_variables(self):
        from sr_hrms.services.payroll_rules import validate_expression
        with patch("sr_hrms.services.payroll_rules._", side_effect=lambda s: s), \
             patch.object(frappe, "throw", side_effect=ValueError):
            for formula in ("gross.__class__", "__import__('os')", "[x for x in gross]", "unknown + 1"):
                with self.subTest(formula=formula), self.assertRaises(ValueError):
                    validate_expression(formula, {"gross"})

    def test_payroll_formula_arithmetic_and_functions(self):
        from sr_hrms.services.payroll_rules import evaluate_expression
        self.assertEqual(evaluate_expression("round(min(gross, cap) * rate / 100, 2)",
                                             {"gross": 31000, "cap": 10000, "rate": 7.25}), 725)

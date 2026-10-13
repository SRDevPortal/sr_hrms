import unittest
from unittest.mock import patch

import frappe
from sr_hrms.services.payroll import validate_monthly_payroll_dates
from sr_hrms.services.payroll_demo import is_demo_month, require_completed_month


class TestPayrollDemo(unittest.TestCase):
    def test_all_server_gates_required(self):
        config = dict(hrms_allow_simulation=1, allow_tests=1,
                      hro_company="Demo", hrms_payroll_demo_month="2026-10")
        with patch.object(frappe.local, "conf", frappe._dict(config)):
            self.assertTrue(is_demo_month("Demo", "2026-10-31"))
            self.assertFalse(is_demo_month("Other", "2026-10-31"))
            self.assertFalse(is_demo_month("Demo", "2026-11-30"))
            for key in config:
                with patch.dict(frappe.conf, {key: None}):
                    self.assertFalse(is_demo_month("Demo", "2026-10-31"))

    def test_demo_cannot_finalize_early(self):
        with patch("sr_hrms.services.payroll_demo.today", return_value="2026-10-12"):
            with self.assertRaises(frappe.ValidationError):
                require_completed_month("2026-10-31")
            require_completed_month("2026-09-30")

    def test_demo_still_requires_whole_month(self):
        doc = frappe._dict(company="Demo", start_date="2026-10-02",
                          end_date="2026-10-31", payment_date="2026-10-31", payroll_type="Regular")
        with patch("sr_hrms.services.payroll_demo.is_demo_month", return_value=True):
            with self.assertRaises(frappe.ValidationError):
                validate_monthly_payroll_dates(doc)

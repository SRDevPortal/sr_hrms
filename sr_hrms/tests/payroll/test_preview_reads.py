"""Payroll Center page boundaries, read isolation and permission checks."""
import unittest
from unittest.mock import patch

import frappe
from frappe.utils import getdate

from sr_hrms.services import payroll_center as pc, payroll_preview_reads as reads
from sr_hrms.services.schedule_exceptions import effective_day


class PageReads(unittest.TestCase):
    def setUp(self):
        self.start, self.end = pc.dates("2026-12")

    def test_cache_never_outlives_preview_or_leaks_mutation(self):
        seen = []

        @reads.cached
        def value(key):
            seen.append(key)
            return dict(values=[len(seen)])

        with self.assertRaises(RuntimeError):
            with reads.page("A", [], self.start, self.end):
                value("x")["values"].append(42)
                self.assertEqual(value("x"), dict(values=[1]))
                self.assertEqual(value("y"), dict(values=[2]))
                with reads.page("B", [], self.start, self.end):
                    self.assertEqual(value("x"), dict(values=[3]))
                self.assertEqual(value("x"), dict(values=[1]))
                raise RuntimeError
        self.assertIsNone(reads.current())
        self.assertEqual(value("x"), dict(values=[4]))
        self.assertEqual(value("x"), dict(values=[5]))

    def test_schedule_lookup_and_duplicates(self):
        exception = frappe._dict(employee="e", attendance_date=self.start, day_type="Weekly Off")
        base = frappe._dict(is_working_day=True)
        with patch("frappe.get_all", side_effect=[[exception], [], [], [], []]) as fetch:
            with reads.page("A", ["e"], self.start, self.end):
                self.assertFalse(effective_day("e", self.start, base).is_working_day)
                self.assertIs(effective_day("e", self.end, base), base)
                self.assertEqual(fetch.call_count, 3)
                effective_day("other", self.start, base)
                effective_day("e", getdate("2027-01-01"), base)
                self.assertEqual(fetch.call_count, 5)
        with patch("frappe.get_all", side_effect=[[exception, exception], [], []]):
            with reads.page("A", ["e"], self.start, self.end):
                with self.assertRaises(frappe.ValidationError):
                    effective_day("e", self.start, base)

    def test_plan_no_bank_or_amounts(self):
        employees = [frappe._dict(name=str(i), status="Active", bank_ac_no="private") for i in range(26)]
        with patch.object(pc, "company", return_value="A"), patch.object(pc, "rules", return_value={}), \
                patch.object(pc, "_roster", return_value=(employees, "token")):
            plan = pc.preview_plan("2026-12")
            self.assertEqual(plan["offsets"], [0, 25])
            self.assertEqual(set(plan["rows"][0]), {"employee", "employee_name", "department", "state"})
            for offset in (0, 25):
                with self.assertRaises(frappe.ValidationError):
                    pc.overview("2026-12", offset, "stale")

    def test_role_boundary_before_reading_roster(self):
        from sr_hrms.services import payroll
        with patch.object(pc, "site_company", return_value="A"), patch.object(pc, "_roster") as roster, \
                patch.dict(frappe.session, user="preview@example.invalid"), \
                patch("sr_hrms.access.policies.get_payroll_user_company", return_value="B") as owner, \
                patch.object(payroll, "effective_roles", return_value=["HR Manager HRO"]) as roles:
            with self.assertRaises(frappe.PermissionError):
                pc.preview_plan("2026-12")
            owner.return_value = "A"
            roles.return_value = ["Employee HRO"]
            with self.assertRaises(frappe.PermissionError):
                pc.preview_plan("2026-12")
            roster.assert_not_called()

from unittest.mock import patch

import frappe
from sr_hrms.tests.shared.base import FrappeTestCase

from sr_hrms.setup.attendance_simulation import run_simulation


class TestAttendanceSimulation(FrappeTestCase):
    def setUp(self):
        self.original_user = frappe.session.user
        frappe.set_user("Administrator")

    def tearDown(self):
        frappe.set_user(self.original_user)

    def test_disabled_simulation_creates_no_company(self):
        before = frappe.db.count("Company HRO")
        with patch.dict(frappe.conf, {"hrms_allow_simulation": 0}):
            with self.assertRaises(frappe.ValidationError):
                run_simulation()
        self.assertEqual(frappe.db.count("Company HRO"), before)

    def test_guest_cannot_enable_simulation(self):
        frappe.set_user("Guest")
        with patch.dict(frappe.conf, {"hrms_allow_simulation": 1}):
            with self.assertRaises(frappe.PermissionError):
                run_simulation()

    def test_real_ingestion_replay_and_attendance_results(self):
        with patch.dict(frappe.conf, {"hrms_allow_simulation": 1}):
            result = run_simulation()
        expected = {"present": ("Present", 9), "half_day": ("Half Day", 4), "overnight": ("Present", 8)}
        for scenario, row in result["scenarios"].items():
            with self.subTest(scenario=scenario):
                count = len(row["batch"]["punches"])
                self.assertEqual(row["import"]["imported_count"], count)
                self.assertEqual(row["import"]["failed_count"], 0)
                self.assertTrue(row["retry_reused_log"])
                self.assertEqual(row["replay"]["duplicate_count"], count)
                self.assertEqual(row["replay"]["imported_count"], 0)
                self.assertIsNotNone(row["attendance"])
                if scenario in expected:
                    status, hours = expected[scenario]
                    self.assertEqual(row["attendance"].attendance_status, status)
                    self.assertEqual(row["attendance"].working_hours, hours)
                else:
                    self.assertEqual(row["attendance"].processing_status, "Exception")
        self.assertEqual(result["unmapped_import"]["failed_count"], 2)
        self.assertFalse(result["physical_device_verified"])

    def test_http_fixtures_do_not_preimport_or_process_punches(self):
        with patch.dict(frappe.conf, {"hrms_allow_simulation": 1}):
            result = run_simulation(prepare_only=True)
        for doctype in ("Employee Checkin HRO", "Attendance HRO", "Device Sync Log HRO"):
            self.assertEqual(frappe.db.count(doctype, {"company": result["company"]}), 0)
        self.assertEqual(len(result["scenarios"]), 4)
        self.assertIn("unmapped_batch", result)

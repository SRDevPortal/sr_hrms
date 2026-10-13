from importlib import import_module

from sr_hrms.tests.shared.base import FrappeTestCase


class TestCompatibilityImports(FrappeTestCase):
    def test_legacy_modules_export_canonical_functions(self):
        mappings = (
            (
                "sr_hrms.attendance_processor",
                "sr_hrms.services.attendance.processor",
                "run_attendance_processing",
            ),
            (
                "sr_hrms.attendance_utils",
                "sr_hrms.services.attendance.rules",
                "get_employee_request_defaults",
            ),
            ("sr_hrms.leave_utils", "sr_hrms.services.leave", "iter_dates"),
            (
                "sr_hrms.payroll_utils",
                "sr_hrms.services.payroll",
                "calculate_salary_slip",
            ),
            ("sr_hrms.transfer", "sr_hrms.services.transfer", "execute_transfer"),
            ("sr_hrms.device_api", "sr_hrms.api.device", "ingest_punches"),
            ("sr_hrms.demo", "sr_hrms.setup.demo", "seed_demo_data"),
            ("sr_hrms.permissions", "sr_hrms.access.policies", "get_user_company"),
        )

        for legacy_path, canonical_path, function_name in mappings:
            with self.subTest(legacy_path=legacy_path):
                legacy_module = import_module(legacy_path)
                canonical_module = import_module(canonical_path)
                self.assertIs(
                    getattr(legacy_module, function_name),
                    getattr(canonical_module, function_name),
                )

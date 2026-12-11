"""Isolated validation tests; run without a Frappe site using unittest discovery."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class EmployeeCodeTests(unittest.TestCase):
    def setUp(self):
        def throw(message, exception=ValueError):
            raise exception(message)

        self.admin = Mock(return_value=False)
        self.hr_guard = Mock()
        modules = {
            'frappe': types.SimpleNamespace(throw=throw),
            'sr_hrms.single_company': types.SimpleNamespace(is_admin=self.admin),
            'sr_hrms.services.attendance.rules': types.SimpleNamespace(require_company_hr_manager=self.hr_guard),
        }
        self.modules = patch.dict(sys.modules, modules)
        self.modules.start()
        self.addCleanup(self.modules.stop)
        spec = importlib.util.spec_from_file_location(
            'employee_codes_under_test', Path(__file__).resolve().parents[1] / 'services' / 'employee_codes.py')
        self.codes = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.codes)

    def validate(self, value, pending=False):
        self.codes.validate_business_code(value, pending, 'OLD-001', company='Company A')

    def test_hr_correction_requires_company_permission(self):
        self.validate('NEW-001')
        self.hr_guard.assert_called_once_with('Company A')

    def test_admin_can_correct(self):
        self.admin.return_value = True
        self.validate('NEW-001')
        self.hr_guard.assert_not_called()

    def test_unauthorized_or_wrong_company_correction_is_rejected(self):
        self.hr_guard.side_effect = PermissionError('Company access denied')
        with self.assertRaises(PermissionError):
            self.validate('NEW-001')

    def test_unchanged_code_does_not_require_editor_role(self):
        self.validate('OLD-001')
        self.hr_guard.assert_not_called()

    def test_assigned_code_cannot_be_cleared_even_while_pending(self):
        self.admin.return_value = True
        with self.assertRaisesRegex(ValueError, 'cannot be cleared'):
            self.validate('', pending=True)

    def test_invalid_replacement_is_rejected(self):
        self.admin.return_value = True
        with self.assertRaisesRegex(ValueError, '1-30'):
            self.validate('INVALID CODE')

    def test_pending_new_profile_can_have_no_code(self):
        self.codes.validate_business_code('', True)
        self.hr_guard.assert_not_called()

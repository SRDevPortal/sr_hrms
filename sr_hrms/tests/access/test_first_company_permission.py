import unittest
from unittest.mock import patch

import frappe
from sr_hrms.access import policies


class TestFirstCompanyPermission(unittest.TestCase):
    def check(self, roles, configured=None, existing=False, action='create'):
        with patch.object(policies, 'single_company', return_value=configured), \
                patch.object(frappe, 'get_roles', return_value=roles), \
                patch.object(frappe.db, 'exists', return_value=existing):
            return policies.company_has_permission(
                frappe._dict(name=None), user='setup@example.test', ptype=action)

    def test_first_company_allowed_for_application_admin(self):
        self.assertTrue(self.check(['Admin HRO']))

    def test_first_company_allowed_for_system_manager(self):
        self.assertTrue(self.check(['System Manager']))

    def test_regular_hr_and_employee_cannot_create_company(self):
        self.assertFalse(self.check(['HR HRO']))
        self.assertFalse(self.check(['Employee HRO']))

    def test_existing_or_configured_company_blocks_additional_creation(self):
        self.assertFalse(self.check(['Admin HRO'], existing=True))
        self.assertFalse(self.check(['Admin HRO'], configured='Existing Company'))

    def test_initial_setup_does_not_grant_delete(self):
        self.assertFalse(self.check(['Admin HRO'], action='delete'))

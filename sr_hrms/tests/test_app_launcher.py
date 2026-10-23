"""Company branding must not change launcher access or leak between requests."""
import unittest
from unittest.mock import patch

import frappe
from sr_hrms import app_launcher


class TestAppLauncher(unittest.TestCase):
    def test_native_hr_launcher_uses_custom_entry_only_for_hrms_users(self):
        apps = [{"name": "hrms", "route": "/app/hr"},
                {"name": "erpnext", "route": "/app/home"}]
        with patch.object(app_launcher, "has_app_permission", return_value=True):
            result = app_launcher.brand_apps(apps)
        self.assertEqual(result[0]["route"], "/hro")
        self.assertEqual(result[1], apps[1])
        self.assertEqual(apps[0]["route"], "/app/hr")
        with patch.object(app_launcher, "has_app_permission", return_value=False):
            self.assertEqual(app_launcher.brand_apps(apps), apps)

    def test_rename_is_visible_without_mutating_source(self):
        apps = [{"name": "sr_hrms", "title": "sr_hrms", "route": "/hro"},
                {"name": "other", "title": "Other"}]
        with patch.object(app_launcher, "has_app_permission", return_value=True), \
                patch("sr_hrms.single_company.company", return_value="stable-id"), \
                patch.object(frappe.db, "get_value", side_effect=["Before", "After"]):
            self.assertEqual(app_launcher.brand_apps(apps)[0]["title"], "Before")
            result = app_launcher.brand_apps(apps)
        self.assertEqual(result[0]["title"], "After")
        self.assertEqual(result[0]["route"], "/hro")
        self.assertEqual(result[1], apps[1])
        self.assertEqual(apps[0]["title"], "sr_hrms")

    def test_no_company_or_permission_uses_generic_title(self):
        with patch.object(app_launcher, "has_app_permission", return_value=False):
            self.assertEqual(app_launcher.company_title(), "HRMS")
        with patch.object(app_launcher, "has_app_permission", return_value=True), \
                patch("sr_hrms.single_company.company", return_value=None), \
                patch("sr_hrms.access.policies.get_accessible_company", return_value=None), \
                patch.object(frappe.db, "get_value", return_value=None):
            self.assertEqual(app_launcher.company_title(), "HRMS")

    def test_api_preserves_filtered_app_list(self):
        with patch("frappe.apps.get_apps", return_value=[]):
            self.assertEqual(app_launcher.get_apps(), [])

    def test_website_and_api_share_branding(self):
        apps = [{"name": "sr_hrms", "title": "sr_hrms"}]
        context = frappe._dict(path="apps", apps=apps)
        with patch.object(app_launcher, "company_title", return_value="Sriaas"), \
                patch("frappe.apps.get_apps", return_value=apps):
            app_launcher.update_website_context(context)
            self.assertEqual(context.apps, app_launcher.get_apps())
            self.assertEqual(context.no_cache, 1)
            other = frappe._dict(path="other", apps=apps)
            app_launcher.update_website_context(other)
            self.assertEqual(other.apps, apps)

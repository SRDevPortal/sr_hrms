"""Company branding must not change launcher access or leak between requests."""
import unittest
from unittest.mock import patch

import frappe
from sr_hrms import app_launcher
# Import before patching single_company.company: policies binds that function
# at import time. A lazy import inside a mock would leak the mock into later
# permission tests in the same process.
from sr_hrms.access import policies


class TestAppLauncher(unittest.TestCase):
    def test_native_hr_launcher_is_preserved_for_all_users(self):
        apps = [{"name": "hrms", "route": "/app/hr"},
                {"name": "erpnext", "route": "/app/home"}]
        with patch.object(app_launcher, "has_app_permission", return_value=True):
            result = app_launcher.brand_apps(apps)
        self.assertEqual(result[0]["route"], "/app/hr")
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

    def test_all_modes_neutralise_only_hrms_owned_fallback(self):
        apps = [{'name': 'erpnext', 'route': '/app/hr-setup-hro'},
                {'name': 'agent', 'route': '/agent'},
                {'name': 'erpnext', 'route': '/app/selling'}]
        with patch.dict(frappe.conf, identity_only_user_sync=1), \
                patch.object(frappe, 'get_all', return_value=['HR Setup HRO']):
            result = app_launcher.brand_apps(apps)
        self.assertEqual(result[0]['route'], '/apps')
        self.assertEqual(result[1:], apps[1:])
        self.assertEqual(apps[0]['route'], '/app/hr-setup-hro')
        with patch.dict(frappe.conf, identity_only_user_sync=0), \
                patch.object(frappe, "get_all", return_value=["HR Setup HRO"]):
            self.assertEqual(app_launcher.brand_apps(apps), result)

    def test_real_frappe_fallback_is_contained_without_changing_valid_erp_route(self):
        from frappe.apps import get_route
        app = {'name': 'erpnext', 'route': '/app/home'}
        old_modules = getattr(frappe.local, 'module_app', None)
        self.addCleanup(setattr, frappe.local, 'module_app', old_modules)
        frappe.local.module_app = {'sr hrms': 'sr_hrms', 'selling': 'erpnext'}
        hr = frappe._dict(name='HR Setup HRO', module='SR HRMS')
        selling = frappe._dict(name='Selling', module='Selling')
        with patch.dict(frappe.conf, identity_only_user_sync=1), \
                patch.object(frappe, 'get_all', return_value=['HR Setup HRO']):
            for workspaces, expected in [([hr], '/apps'), ([hr, selling], '/app/selling'), ([], '/app')]:
                route = get_route(app, workspaces)
                self.assertEqual(app_launcher.brand_apps([dict(app, route=route)])[0]['route'], expected)

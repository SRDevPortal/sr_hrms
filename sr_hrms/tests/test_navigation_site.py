"""Integration checks for a fresh, disposable Frappe/ERPNext/HRMS/SR site."""
import unittest
from unittest.mock import patch
import frappe
from sr_hrms import app_launcher

class FreshSiteNavigationTests(unittest.TestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.email='routing-uat-'+frappe.generate_hash(length=10)+'@example.invalid'
        self.user=frappe.get_doc(dict(doctype='User',email=self.email,first_name='Routing UAT',
            enabled=1,user_type='System User',send_welcome_email=0,default_app='erpnext',
            roles=[dict(role='Sales User')])).insert(ignore_permissions=True)
        # This fixture exercises app routing after setup, not the setup wizard.
        frappe.db.sql('UPDATE `tabInstalled Application` SET is_setup_complete=1')
        frappe.clear_cache()

    def tearDown(self):
        frappe.set_user('Administrator')
        frappe.db.rollback()
        frappe.clear_cache(user=self.email)

    def test_real_user_role_changes_preserve_erp_launcher_and_preferences(self):
        before=frappe.db.get_value('User',self.email,['default_app','enabled','user_type'],as_dict=True)
        for role in [None,'Employee HRO','HR HRO','Admin HRO',None]:
            frappe.set_user('Administrator')
            user=frappe.get_doc('User',self.email)
            user.set('roles',[dict(role='Sales User')]+([dict(role=role)] if role else []))
            user.save(ignore_permissions=True)
            frappe.set_user(self.email)
            apps=app_launcher.get_apps()
            self.assertTrue(any(a['name']=='erpnext' for a in apps),apps)
            for app in apps:
                if app['name']!='sr_hrms':
                    self.assertNotEqual(app['route'],'/hro',app)
                    self.assertNotEqual(app['route'],'/app/hrms',app)
            self.assertIn('Sales User',frappe.get_roles())
            self.assertEqual(before,frappe.db.get_value('User',self.email,['default_app','enabled','user_type'],as_dict=True))

    def test_native_and_agent_destinations_preserved_with_actual_membership(self):
        self.user.append('roles',dict(role='Employee HRO'))
        self.user.save(ignore_permissions=True)
        frappe.set_user(self.email)
        entries=[dict(name='hrms',route='/app/hr'),dict(name='crm',route='/crm'),
                 dict(name='agent',route='/app/wa-chat-hub'),dict(name='erpnext',route='/app/selling')]
        self.assertEqual(app_launcher.brand_apps(entries),entries)

    def test_website_picker_matches_api_for_real_user(self):
        frappe.set_user(self.email)
        from frappe.apps import get_apps
        context=frappe._dict(path='apps',apps=get_apps())
        app_launcher.update_website_context(context)
        self.assertEqual(context.apps,app_launcher.get_apps())

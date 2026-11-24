"""User sync and Employee-owned access must preserve other applications."""
import unittest
from unittest.mock import patch

import frappe
from sr_hrms.api import user_employee_sync as api
from sr_hrms.services import employee_access as access
from sr_hrms.tests.access.test_employee_owned_access import EmployeeOwnedAccessTests


class SharedUserSyncTests(unittest.TestCase):
    setUpClass = classmethod(EmployeeOwnedAccessTests.setUpClass.__func__)
    tearDownClass = classmethod(EmployeeOwnedAccessTests.tearDownClass.__func__)
    setUp = EmployeeOwnedAccessTests.setUp
    tearDown = EmployeeOwnedAccessTests.tearDown

    def identity(self, *, roles=('Sales User',), enabled=1, kind='System User'):
        email = 'sync-uat-' + frappe.generate_hash(length=10) + '@example.invalid'
        doc = frappe.get_doc(dict(doctype='User', name=email, email=email, first_name='Shared identity',
            last_name='Preserved', enabled=enabled, user_type=kind, send_welcome_email=0))
        doc.db_insert()
        for role in roles:
            frappe.get_doc(dict(doctype='Has Role', parent=email, parenttype='User',
                parentfield='roles', role=role)).db_insert()
        self.addCleanup(frappe.clear_cache, user=email)
        return email

    def sync_one(self, email):
        result = api.sync([email])
        self.assertEqual(result['counts']['failed'], 0, result)
        return result['results'][0]

    def test_sync_creates_pending_profile_without_changing_shared_identity(self):
        email = self.identity()
        before = frappe.get_doc('User', email).as_dict()
        with patch('frappe.sendmail') as mail, patch('frappe.enqueue'):
            row = self.sync_one(email)
        self.assertEqual(row['status'], 'created')
        employee = frappe.get_doc('Employee', row['employee'])
        self.assertEqual(employee.custom_sr_status, 'Pending Onboarding')
        self.assertEqual(employee.custom_sr_hrms_access, 'Employee')
        after = frappe.get_doc('User', email).as_dict()
        for key in before:
            if key not in {'roles', 'hro_role', '__onload'}:
                self.assertEqual(before[key], after[key], key)
        self.assertEqual(set(frappe.get_roles(email)) & {'Sales User', 'Employee HRO'},
                         {'Sales User', 'Employee HRO'})
        self.assertFalse(frappe.db.exists('User Permission', {'user': email}))
        mail.assert_not_called()
        self.assertFalse(employee.date_of_joining)

    def test_repeat_sync_preserves_employee_and_access(self):
        email = self.identity()
        first = self.sync_one(email)
        doc = frappe.get_doc('Employee', first['employee'])
        access.set_access(doc.name, 'HR', str(doc.modified))
        before = frappe.get_doc('Employee', doc.name).as_dict()
        row = self.sync_one(email)
        self.assertEqual(row['status'], 'skipped')
        self.assertEqual(before, frappe.get_doc('Employee', doc.name).as_dict())
        self.assertEqual(frappe.db.count('Employee', {'user_id': email}), 1)

    def test_disabled_login_is_excluded_without_enabling_it(self):
        email = self.identity(enabled=0)
        self.assertNotIn(email, api.candidate_users())
        self.assertEqual(self.sync_one(email)['status'], 'skipped')
        self.assertFalse(frappe.db.exists('Employee', {'user_id': email}))
        self.assertEqual(frappe.db.get_value('User', email, 'enabled'), 0)

    def test_new_links_do_not_inherit_hr_and_admin_access(self):
        for role, level in [('HR HRO', 'HR'), ('Admin HRO', 'Admin')]:
            email = self.identity(roles=('Sales User', role))
            self.assertIn(email, api.candidate_users())
            row = self.sync_one(email)
            self.assertEqual(frappe.db.get_value('Employee', row['employee'], access.FIELD), 'Employee')
            self.assertIn('Sales User', frappe.get_roles(email))

    def test_hrms_admin_can_sync_normal_users_but_hr_cannot(self):
        email = self.identity()
        frappe.set_user(self.people['Admin'].user_id)
        self.sync_one(email)
        frappe.set_user(self.people['HR'].user_id)
        for fn, args in [(api.preview, ()), (api.sync, ([email],))]:
            with self.assertRaises(frappe.PermissionError):
                fn(*args)

    def test_hrms_admin_cannot_link_system_manager(self):
        email = self.identity(roles=('System Manager',))
        frappe.set_user(self.people['Admin'].user_id)
        self.assertEqual(self.sync_one(email)['status'], 'skipped')
        self.assertFalse(frappe.db.exists('Employee', {'user_id': email}))

    def test_website_and_reserved_accounts_are_excluded(self):
        email = self.identity(roles=(), kind='Website User')
        candidates = api.candidate_users()
        for name in (email, 'Administrator', 'Guest'):
            self.assertNotIn(name, candidates)
            self.assertEqual(self.sync_one(name)['status'], 'skipped')

    def test_reuses_existing_unlinked_pending_profile(self):
        email = self.identity()
        employee = self.people['Employee']
        frappe.db.set_value('Employee', employee.name,
                            {'user_id': None, 'custom_sr_login_email': email})
        row = self.sync_one(email)
        self.assertEqual(row['status'], 'linked')
        self.assertEqual(row['employee'], employee.name)

    def test_foreign_employee_link_fails_without_role_changes(self):
        email = self.people['Employee'].user_id
        frappe.db.set_value('Employee', self.people['Employee'].name, 'company', 'Foreign UAT Company')
        before = set(frappe.get_roles(email))
        result = api.sync([email])
        self.assertEqual(result['counts']['failed'], 1)
        self.assertEqual(before, set(frappe.get_roles(email)))

"""Native User permissions must not require HRMS administrative membership."""
import unittest
from unittest.mock import patch

import frappe


class SharedUserEditingTests(unittest.TestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        frappe.db.savepoint('shared_user_editing')
        self.users = []
        config = patch.dict(frappe.conf, hro_company='Shared User UAT', employee_owned_hrms_access=0)
        config.start()
        self.addCleanup(config.stop)
        for name in ('frappe.sendmail', 'frappe.enqueue',
                     'frappe.core.doctype.user.user.throttle_user_creation'):
            mock = patch(name)
            mock.start()
            self.addCleanup(mock.stop)
        self.editor_role = 'UAT User Editor ' + frappe.generate_hash(length=8)
        frappe.get_doc(dict(doctype='Role', role_name=self.editor_role, desk_access=1)).db_insert()
        frappe.get_doc(dict(doctype='Custom DocPerm', parent='User', parenttype='DocType',
                            parentfield='permissions', role=self.editor_role, permlevel=0,
                            read=1, write=1, select=1)).db_insert()
        frappe.clear_cache(doctype='User')
        self.editor = self.make_user([self.editor_role])
        self.manager = self.make_user(['System Manager'])

    def tearDown(self):
        frappe.set_user('Administrator')
        frappe.db.rollback(save_point='shared_user_editing')
        frappe.clear_cache(doctype='User')
        for user in self.users:
            frappe.clear_cache(user=user)

    def make_user(self, roles, hro_role=''):
        name = 'shared-user-' + frappe.generate_hash(length=10) + '@example.invalid'
        frappe.get_doc(dict(doctype='User', name=name, email=name, first_name='Shared',
                            enabled=1, user_type='System User', send_welcome_email=0,
                            hro_role=hro_role)).db_insert()
        for role in roles:
            frappe.get_doc(dict(doctype='Has Role', parent=name, parenttype='User',
                                parentfield='roles', role=role)).db_insert()
        self.users.append(name)
        return name

    def test_delegated_editor_can_edit_shared_profiles_in_both_modes(self):
        for mode in (0, 1):
            for hrms in ('', 'Employee HRO'):
                with self.subTest(mode=mode, hrms=hrms):
                    frappe.conf.employee_owned_hrms_access = mode
                    target = self.make_user(['Sales User'] + ([hrms] if hrms else []), hrms)
                    frappe.set_user(self.editor)
                    doc = frappe.get_doc('User', target)
                    doc.first_name = 'Updated by delegated editor'
                    doc.mobile_no = '9' + str(int(frappe.generate_hash(length=8), 16)).zfill(10)
                    doc.save()
                    doc.reload()
                    self.assertEqual(doc.first_name, 'Updated by delegated editor')
                    self.assertEqual(doc.hro_role or '', hrms)
                    self.assertIn('Sales User', {r.role for r in doc.roles})

    def test_delegated_editor_updates_user_through_native_api_without_hrms_role(self):
        from frappe.client import set_value
        frappe.conf.employee_owned_hrms_access = 1
        target = self.make_user(['Employee HRO'], 'Employee HRO')
        frappe.set_user(self.editor)
        set_value('User', target, 'first_name', 'API delegated edit')
        self.assertEqual(frappe.db.get_value('User',target,'first_name'),'API delegated edit')
        self.assertFalse(set(frappe.get_roles(self.editor)) & {'HR HRO','Admin HRO'})

    def test_delegated_editor_can_disable_with_owner_only_notification_settings(self):
        frappe.conf.employee_owned_hrms_access = 1
        target = self.make_user(['Employee HRO'], 'Employee HRO')
        frappe.get_doc(dict(doctype='Notification Settings',name=target,enabled=1)).insert(ignore_permissions=True)
        frappe.set_user(self.editor)
        doc=frappe.get_doc('User',target); doc.enabled=0; doc.save()
        self.assertEqual(frappe.db.get_value('User',target,'enabled'),0)
        self.assertEqual(frappe.db.get_value('Notification Settings',target,'enabled'),0)
        settings=frappe.get_doc('Notification Settings',target); settings.enabled=1
        with self.assertRaises(frappe.PermissionError): settings.save()

    def test_hr_with_separately_granted_user_permission_can_edit(self):
        frappe.conf.employee_owned_hrms_access = 1
        actor=self.make_user([self.editor_role,'HR HRO'],'HR HRO')
        target=self.make_user(['Employee HRO'],'Employee HRO')
        frappe.set_user(actor)
        doc=frappe.get_doc('User',target); doc.first_name='Delegated HR editor'; doc.save()
        self.assertEqual(frappe.db.get_value('User',target,'first_name'),'Delegated HR editor')

    def test_system_manager_can_disable_hrms_login_without_hrms_admin(self):
        for mode in (0, 1):
            with self.subTest(mode=mode):
                frappe.conf.employee_owned_hrms_access = mode
                target = self.make_user(['Employee HRO'], 'Employee HRO')
                frappe.set_user(self.manager)
                doc = frappe.get_doc('User', target)
                doc.enabled = 0
                doc.save()
                self.assertEqual(frappe.db.get_value('User', target, 'enabled'), 0)

    def test_unrelated_user_creation_does_not_enroll_in_hrms(self):
        for mode in (0, 1):
            with self.subTest(mode=mode):
                frappe.conf.employee_owned_hrms_access = mode
                frappe.set_user(self.manager)
                email = 'unrelated-' + frappe.generate_hash(length=10) + '@example.invalid'
                self.users.append(email)
                doc = frappe.get_doc(dict(doctype='User', email=email, first_name='Other app',
                    enabled=1, user_type='System User', send_welcome_email=0,
                    roles=[dict(role='Sales User')])).insert()
                self.assertFalse(doc.hro_role)
                self.assertFalse(frappe.db.exists('Employee', {'user_id': email}))
                self.assertNotIn('Employee HRO', frappe.get_roles(email))

    def test_user_editor_cannot_grant_hrms_or_system_admin(self):
        for mode in (0, 1):
            for role in ('Admin HRO', 'System Manager'):
                with self.subTest(mode=mode, role=role):
                    frappe.conf.employee_owned_hrms_access = mode
                    target = self.make_user(['Employee HRO'], 'Employee HRO')
                    frappe.set_user(self.editor)
                    doc = frappe.get_doc('User', target)
                    doc.append('roles', dict(role=role))
                    if role == 'Admin HRO':
                        doc.hro_role = role
                    with self.assertRaises(frappe.PermissionError):
                        doc.save(ignore_permissions=True)

    def test_user_without_write_permission_cannot_edit_someone_else(self):
        for mode in (0, 1):
            with self.subTest(mode=mode):
                frappe.conf.employee_owned_hrms_access = mode
                actor = self.make_user(['Sales User'])
                target = self.make_user(['Sales User'])
                frappe.set_user(actor)
                doc = frappe.get_doc('User', target)
                doc.first_name = 'Unauthorized'
                with self.assertRaises(frappe.PermissionError):
                    doc.save()

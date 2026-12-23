"""Tenant and permission checks without modifying a shared site."""
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from sr_hrms import single_company
from sr_hrms.services import employee_access as access


class LinkedAccessTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(frappe, 'local', frappe._dict(flags=frappe._dict())))
        self.enterContext(patch.object(single_company, '_', str))
        self.f = Mock()
        self.f.local.site = 'eternityerp.m.frappe.cloud'
        self.f.conf = {'hro_company': 'Company'}
        self.f.PermissionError = PermissionError
        self.f.throw.side_effect = self.fail_request
        self.f.session.user = 'admin@example.test'
        self.f.get_roles.return_value = ['Admin HRO']
        self.f.db.exists.return_value = False
        self.employee = frappe._dict(name='EMP', company='Company', user_id='staff@example.test',
            modified='v1', status='Active', check_permission=Mock(), add_comment=Mock())
        self.user = frappe._dict(name=self.employee.user_id, user_type='System User', enabled=1,
            hro_role='Employee HRO', roles=[frappe._dict(role='Employee HRO'), frappe._dict(role='Sales User')])
        self.f.get_doc.side_effect = lambda dt, *args, **kwargs: {
            'Company': Mock(), 'Employee': self.employee, 'User': self.user
        }[dt] if isinstance(dt, str) else Mock()
        for module in (access, single_company):
            self.enterContext(patch.object(module, 'frappe', self.f))
        self.sync = self.enterContext(patch.object(access, 'sync_user'))

    @staticmethod
    def fail_request(message, error=ValueError):
        raise error(message)

    def change(self, role='HR HRO'):
        return access.change_linked_access('EMP', 'v1', self.user.name, 'Employee HRO', role)

    def test_scoped_change_and_audit(self):
        self.assertEqual(access.linked_access('EMP', 'v1')['role'], 'Employee HRO')
        self.assertEqual(self.change(), 'HR HRO')
        self.sync.assert_called_once_with(self.user.name, 'HR HRO')
        self.employee.add_comment.assert_called_once()
        self.employee.check_permission.assert_called_with('read')

    def test_other_sites_and_employee_owned_mode_reject_both_operations(self):
        for site, owned in [('other.example', False), ('eternityerp.m.frappe.cloud', True)]:
            self.f.local.site = site
            self.f.conf['employee_owned_hrms_access'] = owned
            with self.assertRaises(PermissionError):
                access.linked_access('EMP', 'v1')
            with self.assertRaises(PermissionError):
                self.change()
        self.f.get_doc.assert_not_called()
        self.sync.assert_not_called()

    def test_no_cross_company_or_shared_account_administration(self):
        with self.assertRaises(ValueError):
            self.change('System Manager')
        with self.assertRaises(ValueError):
            access.change_linked_access('EMP', 'v1', 'other', 'Employee HRO', 'Admin HRO')
        with self.assertRaises(ValueError):
            access.change_linked_access('EMP', 'old', self.user.name, 'Employee HRO', 'HR HRO')
        self.employee.company = 'Elsewhere'
        with self.assertRaises(PermissionError):
            self.change()
        self.sync.assert_not_called()

    def test_no_self_change_or_non_admin_grants(self):
        self.f.session.user = self.user.name
        with self.assertRaises(PermissionError):
            self.change()
        self.f.session.user = 'hr@example.test'
        self.f.get_roles.return_value = ['HR HRO']
        with self.assertRaises(PermissionError):
            self.change()
        self.sync.assert_not_called()

    def test_reassignment_required_before_demoting_reviewer(self):
        self.user.hro_role = self.user.roles[0].role = 'HR HRO'
        with patch.object(access, 'pending_approvals', return_value=['Leave Application']):
            with self.assertRaisesRegex(ValueError, 'Reassign pending approvals'):
                access.change_linked_access('EMP', 'v1', self.user.name, 'HR HRO', 'Employee HRO')
        self.sync.assert_not_called()

    def test_reject_disabled_and_ambiguous_logins(self):
        self.user.enabled = 0
        with self.assertRaises(ValueError):
            self.change()
        self.user.enabled = 1
        self.f.db.exists.return_value = True
        with self.assertRaises(ValueError):
            self.change()
        self.sync.assert_not_called()

"""Dependency-light contract tests for independent employee activation."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS, ModuleType
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]

def load_function(path, name, namespace, cls=None):
    tree = ast.parse((ROOT / path).read_text())
    body = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls).body if cls else tree.body
    node = next(n for n in body if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
    return namespace[name]

class IndependentActivationTests(unittest.TestCase):
    def setUp(self):
        self.frappe = NS(conf={}, PermissionError=PermissionError)
        self.frappe.throw = Mock(side_effect=ValueError)
        self.ns = {'frappe': self.frappe}
        self.independent = load_function('services/employee_activation.py', 'independent_status', self.ns)
        self.access = ModuleType('sr_hrms.services.employee_access')
        self.access.enabled = lambda: False
        self.access.system_admin = lambda: False
        self.identity = ModuleType('sr_hrms.services.employee_identity')
        self.identity.eligible_user = Mock()
        self.activation = ModuleType('sr_hrms.services.employee_activation')
        self.activation.independent_status = self.independent
        self.modules = patch.dict(sys.modules, {'sr_hrms.services.employee_access': self.access,
            'sr_hrms.services.employee_identity': self.identity,
            'sr_hrms.services.employee_activation': self.activation})
        self.modules.start(); self.addCleanup(self.modules.stop)

    def test_default_independent_even_without_owned_access_migration(self):
        self.assertTrue(self.independent())

    def test_legacy_mode_can_be_explicitly_retained(self):
        self.frappe.conf['employee_status_independent'] = 0
        self.assertFalse(self.independent())

    def test_status_save_does_not_queue_mail_or_access_user(self):
        fn = load_function('services/employee_activation.py', 'invite_on_activation', self.ns)
        fn(NS())  # No document, User or mail access needed.

    def test_enabling_login_does_not_send_mail(self):
        fn = load_function('services/employee_activation.py', 'invite_on_login_enabled', self.ns)
        fn(NS())

    def test_managed_disabled_login_does_not_block_employment(self):
        fn = load_function('services/native_employee_controller.py', 'validate_for_enabled_user_id', self.ns, 'NativeEmployee')
        fn(NS(get=lambda k: 'Active'), 0)

    def test_managed_save_does_not_write_shared_user(self):
        fn = load_function('services/native_employee_controller.py', 'update_user', self.ns, 'NativeEmployee')
        fn(NS(get=lambda k: 'Active'))

    def test_hr_cannot_send_password_invitation(self):
        fn = load_function('services/employee_activation.py', 'activate', self.ns)
        with self.assertRaises(ValueError): fn('EMP-1','shared@example.invalid','now')
        self.assertIn('Only System Admin',self.frappe.throw.call_args.args[0])

    def test_shared_account_uses_duplicate_and_privilege_validator(self):
        self.frappe.db = NS(exists=Mock(side_effect=[False,True]))
        self.frappe.get_doc = Mock(return_value=NS(enabled=1,roles=[NS(role='CRM User')]))
        fn = load_function('services/employee_activation.py', 'check_user', self.ns)
        employee=NS(user_id='shared@example.invalid',name='EMP-1')
        fn(employee.user_id,employee)
        self.identity.eligible_user.assert_called_once_with(employee.user_id,employee)

    def test_disabled_account_still_cannot_receive_invitation(self):
        self.frappe.db = NS(exists=Mock(side_effect=[False,True]))
        self.frappe.get_doc = Mock(return_value=NS(enabled=0,roles=[]))
        fn=load_function('services/employee_activation.py','check_user',self.ns)
        with self.assertRaises(ValueError): fn('shared@example.invalid',NS(user_id='shared@example.invalid',name='EMP-1'))
        self.identity.eligible_user.assert_not_called()

if __name__ == '__main__': unittest.main()

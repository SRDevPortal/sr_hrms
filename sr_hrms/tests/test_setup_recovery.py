import unittest
from unittest.mock import patch, MagicMock
import frappe
from sr_hrms.setup import single_company as setup


class TestSetupRecovery(unittest.TestCase):
    def test_unbound_site_resumes_initialization(self):
        with patch.object(setup, 'company', return_value=None), patch.object(setup, 'initialize_single_company') as init:
            setup.recover_company_setup()
            init.assert_called_once()

    def test_pending_site_resumes_initialization(self):
        with patch.object(setup, 'company', return_value='A'), patch.dict(frappe.conf, {'sr_hrms_setup_pending': True}), \
             patch.object(setup, 'initialize_single_company') as init:
            setup.recover_company_setup()
            init.assert_called_once()

    def test_existing_site_does_not_reseed_templates(self):
        with patch.object(setup, 'company', return_value='A'), \
             patch.dict(frappe.conf, {'sr_hrms_setup_pending': False, 'sr_hrms_company': 'A'}), \
             patch.object(setup.employee_gateway, 'exists', return_value='A'), \
             patch.object(setup, 'initialize_single_company') as init, patch.object(setup, 'configure_single_company') as configure:
            setup.recover_company_setup()
            init.assert_not_called();configure.assert_called_once()

    def test_conflicting_company_mapping_fails(self):
        with patch.object(setup, 'company', return_value='A'), patch.dict(frappe.conf, {'sr_hrms_company':'B'}), \
             patch('frappe.installer.update_site_config') as write:
            with self.assertRaises(frappe.ValidationError):setup.initialize_single_company()
            write.assert_not_called()

    def test_multiple_companies_are_not_guessed(self):
        with patch.object(setup, 'company', return_value=None), patch.dict(frappe.conf, {'sr_hrms_company':None}), \
             patch.object(setup.employee_gateway, 'get_all', return_value=['A','B']), \
             patch('frappe.installer.update_site_config') as write:
            with self.assertRaises(frappe.ValidationError):setup.initialize_single_company()
            write.assert_not_called()

    def run_initializer(self, fail=False):
        callbacks=[];write=MagicMock()
        with patch.object(setup, 'company', return_value='A'), \
             patch.dict(frappe.conf, {'sr_hrms_company':'A','sr_hrms_setup_pending':False}), \
             patch.object(setup.employee_gateway, 'exists', return_value='A'), \
             patch.object(setup, 'configure_single_company'), patch.object(setup, 'bind_setup_salary_components'), \
             patch('sr_hrms.setup.starter_policies.ensure_starter_templates', side_effect=RuntimeError('interrupted') if fail else None), \
             patch('frappe.installer.update_site_config', write), \
             patch.object(type(frappe.db.after_commit), 'add', side_effect=callbacks.append), \
             patch.object(frappe.db, 'commit') as commit:
            if fail:
                with self.assertRaises(RuntimeError):setup.initialize_single_company()
            else:setup.initialize_single_company()
            self.assertTrue(frappe.conf.sr_hrms_setup_pending)
            commit.assert_not_called()
            if fail:self.assertEqual(callbacks, [])
            else:
                self.assertEqual(len(callbacks),1)
                callbacks[0]()
                self.assertFalse(frappe.conf.sr_hrms_setup_pending)

    def test_marker_clears_only_after_commit(self):self.run_initializer()
    def test_failed_templates_keep_recovery_marker(self):self.run_initializer(fail=True)

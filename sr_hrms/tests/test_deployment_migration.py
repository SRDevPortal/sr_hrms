"""Deployment preflight must be independent of a developer's site name."""
import unittest
from unittest.mock import patch, MagicMock

import frappe
from sr_hrms.setup import deployment_migration as migration


class DeploymentPreflightTests(unittest.TestCase):
    def setUp(self):
        def fail(message, *args, **kwargs):
            raise ValueError(message)
        self.db = MagicMock()
        self.db.exists.side_effect = lambda dt, name: dt == 'Company' or (dt == 'DocType' and name == 'Company HRO')
        self.db.get_value.side_effect = lambda dt, filters, fields, **kw: (
            'BUOPSO' if fields == 'name' else frappe._dict(country='India', default_currency='INR'))
        self.source = frappe._dict(name='Buopso', company_name='Buopso', country='India', default_currency='INR')
        self.patches = [patch.object(migration, 'acquire_migration_lock'), patch.object(frappe, 'db', self.db, create=True),
                        patch.object(frappe, 'conf', frappe._dict(hro_company='Buopso'), create=True),
                        patch.object(frappe, 'get_all', return_value=[self.source]),
                        patch.object(frappe, 'throw', side_effect=fail),
                        patch.object(migration, '_targets', return_value={}),
                        patch('frappe.model.rename_doc.get_link_fields', return_value=[]),
                        patch('frappe.installer.update_site_config')]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_case_insensitive_db_match_uses_actual_accounting_id(self):
        migration.before_migrate()
        self.assertEqual(frappe.conf.sr_hrms_company, 'BUOPSO')
        self.assertEqual(frappe.conf.hro_company, 'Buopso')

    def test_fresh_or_migrated_site_needs_no_legacy_setup(self):
        self.db.exists.return_value = False
        self.db.exists.side_effect = None
        migration.before_migrate()
        frappe.get_all.assert_not_called()

    def test_company_mismatch_stops_before_writing_config(self):
        frappe.conf.hro_company = 'Another company'
        with self.assertRaises(ValueError):
            migration.before_migrate()
        from frappe.installer import update_site_config
        update_site_config.assert_not_called()


    def test_currency_mismatch_stops_before_writing_config(self):
        self.db.get_value.side_effect = lambda dt, filters, fields, **kw: (
            'BUOPSO' if fields == 'name' else frappe._dict(country='India', default_currency='USD'))
        with self.assertRaises(ValueError):
            migration.before_migrate()
        from frappe.installer import update_site_config
        update_site_config.assert_not_called()

    def test_ambiguous_company_is_not_guessed(self):
        self.db.exists.side_effect = lambda dt, name: dt == 'DocType' and name == 'Company HRO'
        frappe.get_all.side_effect = lambda dt, **kw: [self.source] if dt == 'Company HRO' else [
            frappe._dict(name='First legal company', company_name='First legal company'),
            frappe._dict(name='Second legal company', company_name='Second legal company')]
        with self.assertRaises(ValueError):
            migration.before_migrate()
        from frappe.installer import update_site_config
        update_site_config.assert_not_called()

    def test_single_legal_company_can_have_a_different_brand_name(self):
        legal = 'Example Legal Company Private Limited'
        self.source.company_name = 'Example Brand'
        self.db.exists.side_effect = lambda dt, name: (dt == 'DocType' and name == 'Company HRO') or (
            dt == 'Company' and name == legal)
        self.db.get_value.side_effect = lambda dt, filters, fields, **kw: (
            legal if fields == 'name' else frappe._dict(country='India', default_currency='INR'))
        frappe.get_all.side_effect = lambda dt, **kw: [self.source] if dt == 'Company HRO' else [
            frappe._dict(name=legal, company_name=legal)]
        migration.before_migrate()
        self.assertEqual(frappe.conf.sr_hrms_company, legal)

    def test_duplicate_legacy_employee_identity_fails_before_config_write(self):
        employees = [frappe._dict(name='first', employee_code='EMP-1', user_id=None),
                     frappe._dict(name='second', employee_code='emp-1', user_id=None)]
        self.db.exists.side_effect = lambda dt, name: dt == 'Company' or (
            dt == 'DocType' and name in ('Company HRO', 'Employee HRO'))
        frappe.get_all.side_effect = lambda dt, **kwargs: employees if dt == 'Employee HRO' else [self.source]
        with self.assertRaisesRegex(ValueError, 'duplicate legacy employee_number'):
            migration.before_migrate()
        from frappe.installer import update_site_config
        update_site_config.assert_not_called()

    def test_existing_native_login_is_accepted_for_automatic_reuse(self):
        self.db.exists.side_effect = lambda dt, name: dt == 'Company' or (
            dt == 'DocType' and name in ('Company HRO', 'Employee HRO'))
        def rows(dt, **kwargs):
            if dt == 'Employee HRO':
                return [frappe._dict(name='old', employee_code='OLD-1', user_id='same@example.test')]
            if dt == 'Employee':
                return [frappe._dict(name='native', employee_number='NATIVE-1', user_id='same@example.test', company='BUOPSO')]
            return [self.source]
        frappe.get_all.side_effect = rows
        migration.before_migrate()
        self.assertEqual(frappe.conf.sr_hrms_company, 'BUOPSO')


class TransactionMigrationStateTests(unittest.TestCase):
    def test_migration_does_not_change_runtime_draft_cancellation(self):
        from sr_hrms.services.native_transactions import state
        draft = frappe._dict(doctype='Salary Slip', status='Cancelled', docstatus=0)
        draft.is_new = lambda: True
        self.assertEqual(state(draft), 0)

    def test_cancelled_legacy_records_become_cancelled_native_documents(self):
        from sr_hrms.patches.v1_0.migrate_native_transactions import native_docstatus
        for status in ('Cancelled', 'Reversed'):
            self.assertEqual(native_docstatus(frappe._dict(doctype='Salary Slip', status=status, docstatus=0)), 2)

    def test_submitted_salary_slip_keeps_native_submitted_state(self):
        from sr_hrms.patches.v1_0.migrate_native_transactions import native_docstatus
        self.assertEqual(native_docstatus(frappe._dict(doctype='Salary Slip', status='Submitted', docstatus=0)), 1)



if __name__ == '__main__':
    unittest.main()

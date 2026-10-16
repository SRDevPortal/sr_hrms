import unittest
from unittest.mock import MagicMock, patch

from sr_hrms.setup.employee_identity_mapping import plan_employee_mapping


class EmployeeMappingTests(unittest.TestCase):
    def source(self, **kw):
        return dict(name='old', employee_code='EMP-1', user_id='person@example.test', **kw)

    def native(self, **kw):
        values = dict(name='native', employee_number='EMP-1', user_id='person@example.test', company='Company')
        values.update(kw)
        return values

    def test_missing_employee_is_created_with_source_id(self):
        self.assertEqual(plan_employee_mapping([self.source()], [], 'Company'), ({'old':'old'}, []))

    def test_existing_user_is_reused_even_with_different_native_number(self):
        mapping, errors = plan_employee_mapping([self.source()], [self.native(employee_number='HR-99')], 'Company')
        self.assertEqual(mapping, {'old':'native'})
        self.assertEqual(errors, [])

    def test_code_matches_when_native_login_is_empty(self):
        mapping, errors = plan_employee_mapping([self.source()], [self.native(user_id=None)], 'Company')
        self.assertEqual(mapping, {'old':'native'})
        self.assertEqual(errors, [])

    def test_different_login_on_code_match_is_rejected(self):
        _, errors = plan_employee_mapping([self.source()], [self.native(user_id='other@example.test')], 'Company')
        self.assertTrue(any('different login' in e for e in errors))

    def test_keys_pointing_to_two_people_are_rejected(self):
        _, errors = plan_employee_mapping([self.source()], [self.native(user_id=None),
            self.native(name='second', employee_number='OTHER')], 'Company')
        self.assertTrue(any('different native employees' in e for e in errors))

    def test_other_company_is_rejected(self):
        _, errors = plan_employee_mapping([self.source()], [self.native(company='Other')], 'Company')
        self.assertTrue(any('another company' in e for e in errors))

    def test_two_sources_cannot_claim_one_target(self):
        second = dict(name='other-old', employee_code='OTHER', user_id='person@example.test')
        _, errors = plan_employee_mapping([self.source(), second], [self.native()], 'Company')
        self.assertTrue(any('same Employee' in e for e in errors))

    def test_blank_logins_do_not_match(self):
        source = self.source(); source['user_id'] = ''
        mapping, errors = plan_employee_mapping([source], [self.native(user_id='', employee_number='OTHER')], 'Company')
        self.assertEqual(mapping, {'old':'old'})
        self.assertEqual(errors, [])

    def test_matching_is_case_insensitive_and_repeatable(self):
        native = self.native(user_id='PERSON@example.test', employee_number='emp-1')
        for _ in range(2):
            self.assertEqual(plan_employee_mapping([self.source()], [native], 'Company'), ({'old':'native'}, []))

    def test_another_source_name_cannot_be_reused(self):
        second = dict(name='native', employee_code='OTHER', user_id=None)
        _, errors = plan_employee_mapping([self.source(), second], [self.native()], 'Company')
        self.assertTrue(any('another legacy employee identity' in e for e in errors))

    def test_legacy_links_and_attachment_discriminators_are_remapped(self):
        import frappe
        from sr_hrms.setup.employee_identity_mapping import remap_legacy_links
        db = MagicMock()
        db.exists.return_value = True
        link = frappe._dict(parent='Salary Slip HRO', fieldname='employee', issingle=0)
        dynamic = frappe._dict(parent='File', fieldname='attached_to_name', options='attached_to_doctype')
        with patch.object(frappe, 'db', db, create=True), \
             patch.object(frappe, 'flags', frappe._dict(), create=True), \
             patch('frappe.model.rename_doc.get_link_fields', return_value=[link]), \
             patch('frappe.model.dynamic_links.get_dynamic_links', return_value=[dynamic]), \
             patch.object(frappe, 'get_meta', return_value=frappe._dict(issingle=0)), \
             patch.object(frappe, 'get_all', return_value=[frappe._dict(name='file', attached_to_name='old')]):
            remap_legacy_links({'old':'native', 'unchanged':'unchanged'})
        db.set_value.assert_any_call('Salary Slip HRO', {'employee':'old'}, 'employee', 'native', update_modified=False)
        db.set_value.assert_any_call('File', 'file', {'attached_to_name':'native', 'attached_to_doctype':'Employee'}, update_modified=False)
        db.set_value.assert_any_call('File', {'attached_to_doctype':'Employee HRO', 'attached_to_name':'old'},
            {'attached_to_doctype':'Employee', 'attached_to_name':'native'}, update_modified=False)
        db.set_value.assert_any_call('Version', {'ref_doctype':'Employee HRO', 'docname':'old'},
            {'ref_doctype':'Employee', 'docname':'native'}, update_modified=False)
        self.assertEqual(db.set_value.call_count, 6)

    def test_audit_omits_all_sensitive_contract_fields(self):
        import json
        import tempfile
        from pathlib import Path
        import frappe
        from sr_hrms.patches.v1_0.migrate_native_employee import _write_mapping_audit
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(frappe, 'get_site_path', return_value=directory):
            _write_mapping_audit({'old':{'name':'old', 'account_number':'secret', 'password':'secret', 'first_name':'Name'}},
                                 {'old':'native'}, {'native'}, {'mapping':{'account_number':{'sensitive':True}}})
            files = list(Path(directory).glob('*.json'))
            self.assertEqual(len(files), 1)
            content = files[0].read_text()
            self.assertNotIn('secret', content)
            self.assertEqual(json.loads(content)['mapping'], {'old':'native'})

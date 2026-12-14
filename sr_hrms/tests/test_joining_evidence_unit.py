"""Run real evidence policy and transition functions without a Frappe bench."""
import ast
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class JoiningEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.frappe = types.ModuleType('frappe')
        def fail(message, *args): raise ValueError(message)
        self.frappe.throw = fail
        self.frappe.local = Row(response={})
        self.frappe.whitelist = lambda **kwargs: lambda fn: fn
        self.frappe.session = Row(user='hr@example.invalid')
        self.file = Row(name='FILE', is_private=1, attached_to_doctype='Joining Application',
                        attached_to_name='APP', file_url='/private/files/qa.png', file_size=10)
        self.frappe.db = Row(get_value=Mock(side_effect=lambda *a, **k: self.file), exists=Mock(return_value=True))
        self.frappe.get_doc = Mock()
        spec = importlib.util.spec_from_file_location('sr_hrms.services.joining_evidence', ROOT/'services/joining_evidence.py')
        self.policy = importlib.util.module_from_spec(spec)
        self.modules = patch.dict(sys.modules, {'frappe':self.frappe, 'sr_hrms.services.joining_evidence':self.policy})
        self.modules.start(); self.addCleanup(self.modules.stop); spec.loader.exec_module(self.policy)
        self.item = dict(code='relative_aadhaar_back', label='Family Aadhaar back', required=1,
                         waivable=0, stage='Approval', status='Uploaded', versions=[{'file':'FILE','scan':'Clean'}])

    def errors(self, phase='submit', **updates):
        return self.policy.errors('APP', [dict(self.item, **updates)], {}, phase)

    def test_private_current_file_is_valid_at_all_gates(self):
        for phase in ('submit','verify','approve','convert','activate'):
            self.assertEqual(self.errors(phase, status='Verified'), {})

    def test_malformed_document_rows_fail_closed_at_every_gate(self):
        rows = [None, 'invalid', [], {}, {'code': None}, {'code': ''},
                {'code': '  '}, {'code': 42}, {'code': ['photo']},
                {'code': ' photo '}, {'required': 0, 'status': 'Waived'}]
        for phase in ('submit', 'verify', 'approve', 'convert', 'activate'):
            for row in rows:
                with self.subTest(phase=phase, row=row):
                    with self.assertRaisesRegex(ValueError, 'Document row 1:.*code is missing or invalid'):
                        self.policy.enforce('APP', [row], {}, phase)
                    self.assertIn('document.__row_1', self.frappe.local.response['joining_field_errors'])
        self.frappe.db.get_value.assert_not_called()

    def test_invalid_checklist_container_is_validation_error(self):
        for items in (None, {}, 'invalid', 42):
            with self.subTest(items=items), self.assertRaisesRegex(ValueError, 'document checklist is invalid'):
                self.policy.enforce('APP', items, {}, 'activate')
        self.assertEqual(self.policy.errors('APP', [], {}, 'activate'), {})

    def test_bad_row_does_not_hide_other_document_errors_or_modify_rows(self):
        rows = [{}, dict(self.item, versions=[]), {'code': None}]
        original = json.dumps(rows)
        issues = self.policy.errors('APP', rows, {}, 'activate')
        self.assertEqual(set(issues), {'document.__row_1', 'document.relative_aadhaar_back', 'document.__row_3'})
        self.assertEqual(json.dumps(rows), original)

    def test_malformed_row_blocks_transitions_before_writes_or_notifications(self):
        for action, status in [('submit', 'Draft'), ('approve', 'Under Review'), ('convert', 'Approved')]:
            with self.subTest(action=action):
                w = self.workflow(status)
                self.doc.documents = json.dumps([{'required': 1, 'status': 'Verified'}])
                with self.assertRaisesRegex(ValueError, 'Document row 1:'):
                    if action == 'submit': w['submit']('SESSION', 1)
                    elif action == 'approve': w['review']('APP', 1, 'approve')
                    else: w['convert']('APP', 1, employee_code='TEST')
                self.assertEqual(self.doc.status, status)
                self.saved.assert_not_called()
                self.notified.assert_not_called()

    def test_missing_nonwaivable_upload_cannot_be_explained(self):
        self.assertIn('document.relative_aadhaar_back', self.errors(versions=[], candidate_reason='Later'))

    def test_waivable_upload_still_requires_hr_decision(self):
        self.assertTrue(self.errors(versions=[], waivable=1, status='Missing', candidate_reason='Later'))

    def test_complete_relative_text_does_not_replace_the_required_file(self):
        item=dict(self.item,code='relative',versions=[],status='Missing')
        details=dict(relative_name='Test',relative_phone='9999999999',relative_aadhaar='234567890123')
        self.assertTrue(self.policy.errors('APP',[item],details))

    def test_explicit_bank_details_alternative_is_preserved(self):
        item=dict(self.item,code='bank',versions=[],status='Missing')
        details=dict(bank_holder='Test',bank_account_number='12345',ifsc_code='TEST0000001')
        self.assertEqual(self.policy.errors('APP',[item],details),{})
        del details['ifsc_code']
        self.assertTrue(self.policy.errors('APP',[item],details))

    def test_alternative_does_not_hide_a_bad_existing_upload(self):
        self.file.is_private=0
        self.assertTrue(self.policy.errors('APP',[dict(self.item,code='bank')],
            dict(bank_holder='Test',bank_account_number='12345',ifsc_code='TEST0000001')))

    def test_public_foreign_wrong_type_deleted_and_empty_files_are_blocked(self):
        for attr,value in [('is_private',0),('attached_to_name','FOREIGN'),('attached_to_doctype','Employee'),
                           ('file_size',0),('file_url','')]:
            with self.subTest(attr=attr), patch.dict(self.file,{attr:value}):
                self.assertTrue(self.errors())
        self.file=None
        self.assertTrue(self.errors())

    def test_only_current_version_is_validated(self):
        self.assertFalse(self.errors(versions=[{'file':'old-bad'}, {'file':'FILE','scan':'Clean'}]))
        self.assertEqual(self.frappe.db.get_value.call_args.args[1],'FILE')

    def test_unvalidated_scan_and_missing_latest_reference_are_blocked(self):
        for version in ({'file':'FILE','scan':'Pending'}, {}, {'file':'FILE','scan':'Failed'}):
            self.assertTrue(self.errors(versions=[version]))

    def test_rejected_optional_file_cannot_skip_replacement(self):
        self.assertTrue(self.errors(required=0,status='Rejected',candidate_reason='Later'))

    def test_uploaded_or_verified_status_without_file_is_not_evidence(self):
        for status in ('Uploaded','Verified'):
            self.assertTrue(self.errors(required=0,versions=[],status=status))

    def test_missing_optional_file_is_allowed(self):
        self.assertFalse(self.errors(required=0,versions=[],status='Missing'))

    def test_document_due_at_joining_is_deferred_but_checked_at_activation(self):
        for phase in ('submit','approve','convert'):
            self.assertFalse(self.errors(phase,stage='Joining',status='Missing',versions=[]))
        self.assertTrue(self.errors('activate',stage='Joining',status='Missing',versions=[]))

    def test_bad_uploaded_joining_day_file_is_never_deferred(self):
        self.file.is_private=0
        self.assertTrue(self.errors(stage='Joining'))

    def test_hr_verification_required_after_upload(self):
        for phase in ('approve','convert','activate'):
            self.assertTrue(self.errors(phase))

    def test_only_permitted_audited_hr_exceptions_are_accepted(self):
        for status in ('Waived','Not Applicable'):
            valid=dict(status=status,waivable=1,verified_by='hr@example.invalid',reason='Approved exception',versions=[])
            self.assertFalse(self.errors('approve',**valid))
            for field,value in [('waivable',0),('verified_by',None),('reason','')]:
                self.assertTrue(self.errors('approve',**dict(valid,**{field:value})))

    def test_errors_are_document_specific_and_do_not_disclose_foreign_owner(self):
        self.file.attached_to_name='SECRET-FOREIGN'
        with self.assertRaisesRegex(ValueError,'Family Aadhaar back'):
            self.policy.enforce('APP',[self.item],{},'submit')
        errors=self.frappe.local.response['joining_field_errors']
        self.assertNotIn('SECRET-FOREIGN',str(errors))
        self.assertIn('document.relative_aadhaar_back',errors)

    def workflow(self, status='Draft'):
        self.doc=Row(name='APP',status=status,revision=1,documents=json.dumps([self.item]),details='{}',company='COMPANY')
        self.saved=Mock();self.notified=Mock()
        self.frappe.get_doc.return_value=self.doc
        scope=dict(frappe=self.frappe,json=json,APP='Joining Application',EDITABLE={'Draft','Changes Requested'},
            TERMINAL={'Rejected','Withdrawn','Converted'},session_doc=lambda *args:self.doc,
            application=lambda *args:self.doc,parse=lambda value,default=None:json.loads(value) if isinstance(value,str) else value,
            clean_details=lambda value:value,required_candidate_fields=lambda *args:[],FIELDS={},
            save=self.saved,view=lambda doc,*args:doc,notify_reviewer=self.notified,notify_candidate=self.notified,
            require_hr=Mock(),now_datetime=lambda:'2026-12-09',candidate_field_error=lambda key,message:self.frappe.throw(message))
        tree=ast.parse((ROOT/'services/joining.py').read_text(encoding='utf-8'))
        functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in
                   ('submit','review','convert','employee_activation_guard','candidate_exception')]
        exec(compile(ast.Module(body=functions,type_ignores=[]),'joining_transitions','exec'),scope)
        return scope

    def test_submit_blocks_before_status_change_or_notification(self):
        self.file.is_private=0;w=self.workflow()
        with self.assertRaisesRegex(ValueError,'Family Aadhaar back'):w['submit']('SESSION',1)
        self.assertEqual(self.doc.status,'Draft');self.saved.assert_not_called();self.notified.assert_not_called()

    def test_submit_verify_approve_valid_workflow(self):
        w=self.workflow();w['submit']('SESSION',1);self.assertEqual(self.doc.status,'Submitted')
        w['review']('APP',1,'start');w['review']('APP',1,'verify',code=self.item['code'])
        w['review']('APP',1,'approve');self.assertEqual(self.doc.status,'Approved')

    def test_verify_blocks_bad_file_without_marking_verified(self):
        self.file.is_private=0;w=self.workflow('Under Review')
        with self.assertRaisesRegex(ValueError,'Family Aadhaar back'):w['review']('APP',1,'verify',code=self.item['code'])
        self.assertEqual(json.loads(self.doc.documents)[0]['status'],'Uploaded');self.saved.assert_not_called()

    def test_approval_rechecks_previously_verified_file(self):
        self.item['status']='Verified';self.file.is_private=0;w=self.workflow('Under Review')
        with self.assertRaisesRegex(ValueError,'Family Aadhaar back'):w['review']('APP',1,'approve')
        self.assertEqual(self.doc.status,'Under Review');self.saved.assert_not_called()

    def test_conversion_blocks_new_and_existing_employee_before_changes(self):
        self.item['status']='Verified';self.file.is_private=0;w=self.workflow('Approved')
        for existing in (None,'EXISTING'):
            with self.assertRaisesRegex(ValueError,'Family Aadhaar back'):
                w['convert']('APP',1,employee_code='TEST',existing_employee=existing)
        self.assertEqual(self.doc.status,'Approved');self.saved.assert_not_called()
        self.assertEqual(self.frappe.get_doc.call_count,2)  # Company locks only; no Employee read/write.

    def test_activation_checks_due_documents_but_does_not_revalidate_existing_active_staff(self):
        self.file.is_private=0;w=self.workflow('Converted');self.frappe.db.get_value.return_value='APP'
        self.frappe.db.get_value.side_effect=lambda dt,*a,**k:'APP' if dt=='Joining Application' else self.file
        employee=Row(name='EMP',custom_sr_status='Active',get_doc_before_save=lambda:Row(custom_sr_status='Pending Onboarding'))
        with self.assertRaisesRegex(ValueError,'Family Aadhaar back'):w['employee_activation_guard'](employee)
        employee.get_doc_before_save=lambda:Row(custom_sr_status='Active')
        w['employee_activation_guard'](employee)

    def test_candidate_cannot_request_nonwaivable_exception(self):
        self.item.update(status='Missing',versions=[]);w=self.workflow()
        with self.assertRaisesRegex(ValueError,'mandatory document'):w['candidate_exception']('SESSION',1,self.item['code'],'Later')
        self.saved.assert_not_called()

    def test_hr_can_decide_permitted_exception_before_submission(self):
        self.item.update(status='Missing',versions=[],waivable=1,candidate_reason='Unavailable');w=self.workflow()
        with self.assertRaises(ValueError):w['submit']('SESSION',1)
        w['review']('APP',1,'waive',code=self.item['code'],reason='HR reviewed')
        w['submit']('SESSION',1);self.assertEqual(self.doc.status,'Submitted')

    def test_hr_cannot_waive_nonwaivable_draft_item(self):
        self.item.update(status='Missing',versions=[],candidate_reason='Unavailable');w=self.workflow()
        with self.assertRaisesRegex(ValueError,'cannot be waived'):w['review']('APP',1,'waive',code=self.item['code'],reason='HR reviewed')
        self.saved.assert_not_called()

    def test_template_experience_exclusion_is_not_an_unaudited_waiver(self):
        item=dict(self.item,status='Not Applicable',applies='Experienced',reason='Fresher checklist',versions=[])
        self.assertFalse(self.policy.errors('APP',[item],{},'approve',category='Fresher'))
        self.assertTrue(self.policy.errors('APP',[item],{},'approve',category='Experienced'))
        self.assertTrue(self.policy.errors('APP',[dict(item,applies='All')],{},'approve',category='Fresher'))

    def test_template_fields_are_checked_before_submit_approve_and_convert(self):
        self.item['status']='Verified'
        for action,status in [('submit','Draft'),('approve','Under Review'),('convert','Approved')]:
            w=self.workflow(status);w['required_candidate_fields']=lambda doc:['mother_name','permanent_city']
            w['FIELDS']={'mother_name':"Mother's name",'permanent_city':'Permanent city'}
            with self.assertRaisesRegex(ValueError,"Mother's name"):
                if action=='submit':w['submit']('SESSION',1)
                elif action=='approve':w['review']('APP',1,'approve')
                else:w['convert']('APP',1,employee_code='TEST')
            self.saved.assert_not_called()


if __name__ == '__main__': unittest.main()

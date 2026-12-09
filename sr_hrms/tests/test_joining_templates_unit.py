import ast
import importlib.util
import json
from pathlib import Path
import runpy
import sys
import types
import unittest
from contextvars import ContextVar
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
schema=runpy.run_path(str(ROOT/'services/joining_schema.py'))


class JoiningTemplatesTests(unittest.TestCase):
    def test_sales_has_exact_eight_nonwaivable_documents(self):
        rows=schema['bharat_requirements']()
        self.assertEqual({r['code'] for r in rows},{'academic_10','academic_12','aadhaar_front','aadhaar_back','pan','photo','relative_aadhaar_front','relative_aadhaar_back'})
        self.assertTrue(all(r['required']==1 and r['waivable']==0 and r['applies']=='All' and r['stage']=='Approval' for r in rows))

    def test_doctor_adds_only_degree(self):
        sales=schema['bharat_requirements']();doctor=schema['bharat_requirements'](True)
        self.assertEqual(doctor[:-1],sales)
        self.assertEqual(doctor[-1]['code'],'academic_degree')
        self.assertEqual((doctor[-1]['required'],doctor[-1]['waivable']),(1,0))

    def test_both_categories_keep_all_requested_documents(self):
        for doctor in (False,True):
            for category in ('Fresher','Experienced'):
                rows=schema['checklist_snapshot'](schema['bharat_requirements'](doctor),category)
                self.assertTrue(all(r['status']=='Missing' for r in rows))

    def test_required_details_match_requested_contract(self):
        self.assertEqual(set(schema['BHARAT_REQUIRED']),{'first_name','father_name','mother_name','mobile_no','alternate_mobile_no','date_of_birth','aadhaar_number','pan_number','address','city','state','pin_code','permanent_address','permanent_city','permanent_state','permanent_pin_code','bank_account_number','ifsc_code','bank_name'})
        self.assertNotIn('email',schema['FIELDS'])  # Invitation email cannot be overwritten in candidate details.

    def test_legacy_applications_keep_original_required_fields(self):
        for value in (None,''):
            self.assertEqual(schema['configured_required'](value),schema['REQUIRED'])

    def test_snapshot_survives_template_changes(self):
        values=list(schema['BHARAT_REQUIRED'])
        snapshot=json.dumps(schema['configured_required'](values))
        values.remove('mother_name')
        self.assertIn('mother_name',schema['configured_required'](snapshot))
        self.assertNotIn('mother_name',schema['configured_required'](values))

    def test_required_fields_reject_invalid_contracts(self):
        for value in ([],{},'["unknown"]','bad json',['first_name'],['first_name',{}]):
            with self.subTest(value=value),self.assertRaises((ValueError,TypeError)):
                schema['configured_required'](value)

    def test_parents_and_two_addresses_are_preserved_on_conversion(self):
        fake=types.ModuleType('frappe');repo=types.ModuleType('sr_hrms.services.employee_repository')
        services=types.ModuleType('sr_hrms.services');services.employee_repository=repo
        with patch.dict(sys.modules,{'frappe':fake,'sr_hrms.services':services,'sr_hrms.services.employee_repository':repo}):
            spec=importlib.util.spec_from_file_location('joining_employee_test',ROOT/'services/joining_employee.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            result=module.values(dict(father_name='Father',mother_name='Mother',address='Current',city='City',state='State',pin_code='122003',permanent_address='Permanent',permanent_city='Other City',permanent_state='Other State',permanent_pin_code='110001'))
        self.assertEqual((result['father_name'],result['mother_name']),('Father','Mother'))
        self.assertEqual([r['address_type'] for r in result['addresses']],['Current','Permanent'])
        self.assertEqual(result['addresses'][1]['pin_code'],'110001')

    def test_employee_mapping_contains_both_parent_fields(self):
        mapping=json.loads((ROOT/'setup/contracts/employee_mapping.json').read_text())
        self.assertEqual(mapping['mapping']['mother_name']['target'],'custom_sr_mother_name')
        self.assertTrue(any(f['fieldname']=='custom_sr_mother_name' for f in mapping['custom_fields']))

    def installer(self, company='Bharat Homeopathy Private Limited'):
        store={};writes=[]
        class Doc(dict):
            __getattr__=dict.get
            __setattr__=dict.__setitem__
            def save(self,**kwargs):
                store[(self.doctype,self.title or self.patch)]=self;writes.append(self.title or self.patch);return self
            insert=save
        fake=types.ModuleType('frappe')
        def exists(dt,key):return (dt,key.get('patch') if isinstance(key,dict) else key) in store
        fake.db=types.SimpleNamespace(exists=exists)
        fake.new_doc=lambda dt:Doc(doctype=dt)
        fake.get_doc=lambda dt,*args:Doc(dt) if isinstance(dt,dict) else store[(dt,args[0])]
        def fail(message):raise ValueError(message)
        fake.throw=fail
        single=types.ModuleType('sr_hrms.single_company');single.company=lambda:company
        schema_module=types.ModuleType('sr_hrms.services.joining_schema');schema_module.__dict__.update(schema)
        joining=types.ModuleType('sr_hrms.services.joining');joining.WRITE=ContextVar('test_write',default=False)
        modules=patch.dict(sys.modules,{'frappe':fake,'sr_hrms.single_company':single,
            'sr_hrms.services.joining_schema':schema_module,'sr_hrms.services.joining':joining})
        modules.start();self.addCleanup(modules.stop)
        spec=importlib.util.spec_from_file_location('bharat_setup_test',ROOT/'setup/bharat_joining_templates.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module,store,writes,Doc

    def test_installer_is_bharat_only(self):
        module,store,writes,_=self.installer('Other Company');module.install()
        self.assertFalse(store);self.assertFalse(writes)

    def test_installer_is_idempotent_and_enables_complete_templates(self):
        module,store,writes,_=self.installer();module.install();first=list(writes);module.install()
        self.assertEqual(writes,first)
        for role,count in [('Sales',8),('Doctor',9)]:
            doc=store[('Joining Checklist Template','Bharat - '+role+' Joining')]
            self.assertEqual(doc.enabled,1)
            self.assertEqual(len(json.loads(doc.requirements)),count)
            self.assertEqual(json.loads(doc.required_candidate_fields),list(schema['BHARAT_REQUIRED']))

    def test_installer_finishes_prepared_disabled_templates(self):
        module,store,writes,Doc=self.installer()
        doc=Doc(doctype='Joining Checklist Template',title='Bharat - Sales Joining',enabled=0,requirements=json.dumps(schema['bharat_requirements']()))
        store[(doc.doctype,doc.title)]=doc;module.install()
        self.assertEqual(doc.enabled,1)

    def test_installer_does_not_overwrite_conflicting_configuration(self):
        module,store,writes,Doc=self.installer()
        doc=Doc(doctype='Joining Checklist Template',title='Bharat - Sales Joining',enabled=0,requirements='[]')
        store[(doc.doctype,doc.title)]=doc
        with self.assertRaisesRegex(ValueError,'Review existing'):module.install()
        self.assertEqual(doc.requirements,'[]');self.assertFalse(writes)


if __name__=='__main__':unittest.main()

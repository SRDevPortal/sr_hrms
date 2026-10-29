import base64
import io
import json
import unittest
from unittest.mock import patch

import frappe
from PIL import Image
from sr_hrms.services import joining as j, joining_employee as mapping, profile_documents as documents
from sr_hrms.services import employee_repository as employees
from sr_hrms.tests.test_joining import JoiningTests


class JoiningProfileTests(unittest.TestCase):
    def setUp(self):
        self.fixture=JoiningTests();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.app=frappe.get_doc(j.APP,self.fixture.app['name'])
        self.data=dict(first_name='Profile',last_name='Test',date_of_birth='1995-01-01',gender='Male',
            mobile_no='9999999999',address='Synthetic address',city='Delhi',state='Delhi',pin_code='110001',
            emergency_name='Contact',emergency_relationship='Friend',emergency_phone='9999999998',
            pan_number='abcde1234f',aadhaar_number='234567890123',bank_holder='Profile Test',
            uan='123456789012',pf_member_id='ABC/123456',esic_ip_number='1234567890',
            bank_account_number='1234567890',ifsc_code='SBIN0001234',
            education_rows=[dict(qualification='Degree',institution='Test University',from_year='2012',to_year='2015')],
            experience_rows=[dict(employer='Previous Company',designation='Engineer',from_date='2020-01-01',to_date='2024-01-01')])

    def approve(self):
        self.app.details=json.dumps(j.clean_details(self.data));self.app.status='Approved';j.save(self.app,'Synthetic approval')

    def convert(self):
        self.approve()
        result=j.convert(self.app.name,self.app.revision,employee_code='PROFILE-'+frappe.generate_hash(length=8))
        return frappe.get_doc('Employee',result['employee'])

    def user(self):
        from sr_hrms.single_company import _employee_onboarding_user
        user=frappe.get_doc(dict(doctype='User',email='profile-'+frappe.generate_hash(length=8)+'@example.invalid',
            first_name='Profile',enabled=1,user_type='System User',hro_role='Employee HRO',roles=[{'role':'Employee HRO'}],send_welcome_email=0))
        token=_employee_onboarding_user.set(user)
        try:user.insert(ignore_permissions=True)
        finally:_employee_onboarding_user.reset(token)
        return user.name

    def file(self):
        out=io.BytesIO();Image.new('RGB',(2,2),'white').save(out,format='PNG')
        with patch.object(j,'scanning_required',return_value=False):
            j.store_upload(self.app,'pan','PAN card.png',base64.b64encode(out.getvalue()).decode(),candidate=True)
        return out.getvalue()

    def test_create_copies_personal_passwords_and_structured_history(self):
        emp=self.convert();view=employees.EmployeeView(emp)
        self.assertEqual(view.get_password('pan_number'),'ABCDE1234F')
        self.assertEqual(view.get_password('aadhaar_number'),'234567890123')
        self.assertEqual(view.get_password('bank_account_number'),'1234567890')
        self.assertEqual(view.get_password('uan'),'123456789012')
        self.assertEqual(view.get_password('pf_member_id'),'ABC/123456')
        self.assertEqual(view.get_password('esic_ip_number'),'1234567890')
        self.assertEqual(emp.education[0].school_univ,'Test University')
        self.assertEqual(view.previous_experience[0].employer,'Previous Company')
        self.assertEqual(view.addresses[0].city,'Delhi')
        self.assertEqual(len(view.emergency_contacts),1)

    def test_validation_rejects_bad_identity_history_and_unknown_fields(self):
        for change in ({'pan_number':'bad'},{'aadhaar_number':'123'},
            {'education_rows':[{'qualification':'Degree'}]},
            {'experience_rows':[{'employer':'Company','designation':'HR','from_date':'2025-01-01','to_date':'2024-01-01'}]},
            {'education_rows':[{'qualification':'Degree','institution':'School','is_admin':1}]}):
            with self.subTest(change=change),self.assertRaises(frappe.ValidationError):j.clean_details(dict(self.data,**change))

    def test_existing_details_only_replace_after_explicit_review(self):
        emp=self.convert();view=employees.EmployeeView(emp)
        incoming=dict(self.data,pan_number='ZZZZZ1234Z',preferred_name='New preferred name')
        old=view.get_password('pan_number');mapping.apply(view,incoming)
        view.reload();self.assertEqual(view.get_password('pan_number'),old)
        self.assertEqual(view.preferred_name,'New preferred name')
        conflicts=mapping.comparison(view,incoming)
        pan=next(row for row in conflicts if row['field']=='pan_number')
        self.assertNotIn(old,pan['current'])
        with self.assertRaises(frappe.ValidationError):mapping.apply(view,incoming,['pan_number'],'stale')
        mapping.apply(view,incoming,['pan_number'],str(view.modified))
        self.assertEqual(view.reload().get_password('pan_number'),'ZZZZZ1234Z')

    def test_link_endpoint_compares_and_fills_without_new_employee(self):
        emp=self.convert();count=frappe.db.count('Employee')
        self.app.reload();self.app.employee=None;self.app.status='Approved'
        self.data.update(pan_number='ZZZZZ1234Z',preferred_name='Preferred')
        self.app.details=json.dumps(j.clean_details(self.data));j.save(self.app,'Synthetic existing employee link')
        preview=j.conversion_preview(self.app.name,emp.name)
        self.assertTrue(any(row['field']=='pan_number' for row in preview['conflicts']))
        result=j.convert(self.app.name,self.app.revision,existing_employee=emp.name,
            overwrite_fields=['pan_number'],employee_modified=preview['employee_modified'])
        self.assertEqual(result['employee'],emp.name);self.assertEqual(frappe.db.count('Employee'),count)
        view=employees.EmployeeView(emp.reload())
        self.assertEqual(view.preferred_name,'Preferred');self.assertEqual(view.get_password('pan_number'),'ZZZZZ1234Z')
        self.assertEqual(j.convert(self.app.name,self.app.revision,existing_employee=emp.name)['employee'],emp.name)

    def test_foreign_company_and_document_owner_mismatch_are_rejected(self):
        self.file();emp=self.convert()
        with patch.object(documents,'company',return_value='Different Company'):
            with self.assertRaises(frappe.PermissionError):documents.overview(emp.name)
        key=documents.records(emp)[0]['key'];file=documents.records(emp)[0]['file']
        frappe.db.set_value('File',file,'attached_to_name','Different Application')
        self.assertEqual(documents.overview(emp.name)['documents'],[])
        with self.assertRaises(frappe.PermissionError):documents.download(emp.name,key)

    def test_documents_link_automatically_and_only_owner_can_read(self):
        content=self.file();emp=self.convert();owner=self.user();emp.db_set('user_id',owner)
        rows=documents.overview(emp.name)['documents'];self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['filename'],'PAN card.png');self.assertIn('PAN',rows[0]['label'])
        frappe.set_user(owner)
        result=documents.overview(emp.name);self.assertFalse(result['is_hr']);self.assertNotIn('events',result)
        documents.download(emp.name,rows[0]['key'],preview=1)
        self.assertEqual(frappe.local.response.filecontent,content)
        with self.assertRaises(frappe.PermissionError):documents.download(emp.name,'joining:other:pan:0')
        frappe.set_user('Administrator');other=self.user();frappe.set_user(other)
        with self.assertRaises(frappe.PermissionError):documents.overview(emp.name)
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):documents.download(emp.name,rows[0]['key'])

    def test_employee_file_api_cannot_edit_or_delete_document(self):
        self.file();emp=self.convert();owner=self.user();emp.db_set('user_id',owner)
        file=frappe.get_doc('File',documents.records(emp)[0]['file'])
        frappe.set_user(owner)
        file.file_name='changed.png'
        with self.assertRaises(frappe.PermissionError):file.save(ignore_permissions=True)
        file.reload();file.attached_to_doctype='User';file.attached_to_name=owner;file.attached_to_field=None
        with self.assertRaises(frappe.PermissionError):file.save(ignore_permissions=True)
        with self.assertRaises(frappe.PermissionError):documents.protect_file(file,'on_trash')
        self.assertFalse(frappe.has_permission('Employee','write',doc=emp))

    def test_guest_can_upload_only_through_authenticated_candidate_workflow(self):
        session=self.fixture.login()
        out=io.BytesIO();Image.new('RGB',(2,2),'white').save(out,format='PNG')
        frappe.set_user('Guest')
        with patch.object(j,'scanning_required',return_value=False):
            result=j.upload(session,self.fixture.app['revision'],'pan','PAN.png',base64.b64encode(out.getvalue()).decode())
        self.assertEqual(next(i for i in result['documents'] if i['code']=='pan')['status'],'Uploaded')
        with self.assertRaises(frappe.PermissionError):j.upload('wrong-session',result['revision'],'pan','PAN.png','data')

    def test_correction_requires_hr_request_and_retains_versions(self):
        content=self.file();emp=self.convert();owner=self.user();emp.db_set('user_id',owner)
        args=dict(employee=emp.name,application=self.app.name,code='pan',filename='Corrected PAN.png',content=base64.b64encode(content).decode())
        frappe.set_user(owner)
        with self.assertRaises(frappe.PermissionError):documents.upload_correction(**args)
        with self.assertRaises(frappe.PermissionError):documents.request_correction(emp.name,self.app.name,'pan','Replace unclear scan')
        frappe.set_user('Administrator');documents.request_correction(emp.name,self.app.name,'pan','Replace unclear scan')
        frappe.set_user(owner)
        with patch.object(j,'scanning_required',return_value=False):result=documents.upload_correction(**args)
        self.assertEqual(len(result['documents']),2)
        self.assertEqual(result['documents'][0]['status'],'Previous version')
        self.assertEqual(result['documents'][1]['status'],'Uploaded')
        with self.assertRaises(frappe.PermissionError):documents.upload_correction(**args)
        frappe.set_user('Administrator');self.app.reload();j.review(self.app.name,self.app.revision,'verify',code='pan')
        self.assertEqual(documents.overview(emp.name)['documents'][-1]['status'],'Verified')

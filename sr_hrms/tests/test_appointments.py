import json
import unittest
from unittest.mock import patch

import frappe
from frappe.utils import today, add_days
from sr_hrms.services import appointments as a
from sr_hrms.tests.test_performance import PerformanceTests


class AppointmentTests(unittest.TestCase):
    def setUp(self):
        self.fixture=PerformanceTests();self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.employee=self.fixture.employee
        self.user=self.fixture.user
        self.other=self.fixture.other
        self.designation=frappe.get_doc(dict(doctype='Designation',
            designation_name='Appointment Engineer '+frappe.generate_hash(length=8),
            company=self.employee.company)).insert(ignore_permissions=True)
        self.template=a.save_template(dict(title='Synthetic appointment',body='Dear {{employee_name}},\n\nYour appointment as {{designation}} begins {{joining_date}}.\n\nCompensation: {{salary}}.\n\nWelcome to {{company}}.',company_address='Synthetic office\nNew Delhi',signatory='Administrator',signatory_title='Authorized Signatory',accent_color='#166b65',expiry_days=30,approved_wording=1))

    def draft(self,**values):
        v=dict(salary='INR 50,000 per month',designation=self.designation.designation_name,joining_date=today(),issue_date=today())
        v.update(values)
        return a.save_draft(self.employee.name,self.template['name'],v)

    def act(self,c,action,**values):
        return a.act(c['name'],c['revision'],action,**values)

    def issued(self):
        return self.act(self.act(self.draft(),'submit'),'approve',signature='Test Signatory',consent=1)

    def test_issued_terms_update_existing_employee_only(self):
        before=self.employee.reload().as_dict()
        count=frappe.db.count('Employee')
        branch=frappe.get_doc(dict(doctype='Branch', branch='Appointment '+frappe.generate_hash(length=8), company=self.employee.company)).insert(ignore_permissions=True)
        draft=self.draft(work_location=branch.branch,joining_date=add_days(today(),1))
        self.assertEqual(self.employee.reload().designation,before.designation)
        pending=self.act(draft,'submit')
        self.assertEqual(self.employee.reload().designation,before.designation)
        issued=self.act(pending,'approve',signature='HR',consent=1)
        self.employee.reload()
        self.assertEqual(self.employee.designation,self.designation.name)
        self.assertEqual(self.employee.branch,branch.name)
        self.assertEqual(str(self.employee.date_of_joining),str(add_days(today(),1)))
        for key in ('name','user_id','status','custom_sr_status'):
            self.assertEqual(self.employee.get(key),before.get(key))
        self.assertEqual(frappe.db.count('Employee'),count)
        with self.assertRaises(frappe.ValidationError):
            self.act(pending,'approve',signature='HR',consent=1)
        self.assertEqual(a.get(issued['name'])['status'],'Awaiting Employee')

    def test_identical_draft_retry_reuses_letter(self):
        first=self.draft()
        self.assertEqual(self.draft()['name'],first['name'])
        self.assertNotEqual(self.draft(salary='INR 60,000')['name'],first['name'])

    def test_stale_profile_and_invalid_master_block_issue(self):
        pending=self.act(self.draft(),'submit')
        frappe.db.set_value('Employee',self.employee.name,'designation',None)
        with self.assertRaises(frappe.ValidationError):
            self.act(pending,'approve',signature='HR',consent=1)
        self.assertFalse(self.employee.reload().designation)
        invalid=self.act(self.draft(work_location='Missing branch'),'submit')
        with self.assertRaises(frappe.ValidationError):
            self.act(invalid,'approve',signature='HR',consent=1)
        self.assertFalse(self.employee.reload().designation)
        self.assertEqual(a.get(invalid['name'])['status'],'Pending Approval')

    def test_letter_of_intent_does_not_change_employee(self):
        before=self.employee.reload().as_dict()
        self.template=a.save_template(dict(self.template,letter_kind='Letter of Intent'),self.template['name'],self.template['revision'])
        self.issued()
        self.assertEqual(self.employee.reload().designation,before.designation)

    def test_blank_optional_term_preserves_employee(self):
        before=self.employee.reload().department
        draft=self.act(self.draft(department=''),'submit')
        self.act(draft,'approve',signature='HR',consent=1)
        self.assertEqual(self.employee.reload().department,before)

    def test_joining_conversion_blocks_existing_contact_emails(self):
        from sr_hrms.services import joining
        application=self.fixture.fixture.application
        doc=frappe.get_doc(joining.APP,application)
        doc.status='Approved'
        doc.employee=None
        joining.save(doc,'Synthetic duplicate conversion fixture')
        count=frappe.db.count('Employee')
        for field in ('personal_email','company_email','custom_sr_login_email','user_id'):
            with self.subTest(field=field):
                email='duplicate-'+frappe.generate_hash(length=8)+'@example.invalid'
                frappe.db.set_value('Employee',self.employee.name,field,email)
                doc.email=email
                joining.save(doc,'Synthetic contact collision')
                self.assertIn(self.employee.name,[row.name for row in joining.conversion_preview(doc.name)['matches']])
                with self.assertRaises(frappe.ValidationError):
                    joining.convert(doc.name,doc.revision,employee_code='DUP-'+frappe.generate_hash(length=8))
                self.assertEqual(frappe.db.count('Employee'),count)

    def test_salary_annexure_snapshot_and_signing_hash(self):
        salary=dict(currency='INR',rows=[dict(group='Earnings',label='Basic',monthly=50000)])
        first=self.draft(salary_breakup=salary)
        preview=a.preview(first['name'])
        self.assertIn('salary-annexure',preview)
        self.assertIn('600,000.00',preview)
        first=self.act(first,'submit')
        salary['rows'][0]['monthly']=51000
        second=self.act(self.draft(salary_breakup=salary),'submit')
        self.assertNotEqual(first['hash'],second['hash'])
        self.assertEqual(a.get(first['name'])['salary_breakup']['rows'][0]['monthly'],'50000.00')
        with self.assertRaises(frappe.ValidationError):
            a.save_draft(self.employee.name,self.template['name'],dict(salary_breakup=salary),first['name'],first['revision'])

    def test_template_salary_defaults_copy_and_override(self):
        salary=dict(currency='INR',rows=[dict(group='Earnings',label='Basic',monthly=50000)])
        self.template=a.save_template(dict(self.template,salary_breakup=salary),self.template['name'],self.template['revision'])
        self.assertEqual(self.draft()['salary_breakup']['totals']['ctc']['annual'],'600000.00')
        self.assertIsNone(self.draft(salary_breakup=None)['salary_breakup'])
        draft=self.draft(salary_breakup=dict(currency='INR',rows=[]))
        with self.assertRaises(frappe.ValidationError):self.act(draft,'submit')

    def test_complete_and_immutable_with_exact_version_hash(self):
        c=self.issued();h=c['hash']
        frappe.set_user(self.user)
        from sr_hrms.services.profile_documents import overview
        self.assertTrue(any(c['name'] in row['url'] for row in overview(self.employee.name)['letters']))
        c=self.act(c,'acknowledge',signature='Synthetic Employee',consent=1)
        self.assertEqual(c['status'],'Completed');self.assertEqual(c['employee_signature']['document_hash'],h)
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',signature='Again',consent=1)
        frappe.set_user('Administrator')
        with self.assertRaises(frappe.ValidationError):a.save_draft(self.employee.name,self.template['name'],{},c['name'],c['revision'])
        with self.assertRaises(frappe.ValidationError):self.act(c,'cancel',reason='No')

    def test_acknowledgement_evidence_requires_completion_and_permission(self):
        c=self.issued()
        with self.assertRaises(frappe.ValidationError):a.acknowledgement_evidence(c['name'])
        frappe.set_user(self.user)
        c=self.act(c,'acknowledge',signature='Synthetic Employee',consent=1)
        evidence=a.acknowledgement_evidence(c['name'])
        self.assertEqual(evidence['document_hash'],c['hash'])
        self.assertEqual(evidence['employee_signature']['user'],self.user)
        self.assertTrue(evidence['employee_signature']['consent'])
        self.assertEqual(json.loads(frappe.local.response.filecontent)['reference'],c['name'])
        for user in (self.other,'Guest'):
            frappe.set_user(user)
            with self.assertRaises(frappe.PermissionError):a.acknowledgement_evidence(c['name'])
        frappe.set_user('Administrator')
        self.assertEqual(a.acknowledgement_evidence(c['name'])['status'],'Completed')

    def test_own_records_only_and_hr_drafts_hidden(self):
        draft=self.draft(salary='INR 51,000 per month');issued=self.issued()
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):a.get(draft['name'])
        self.assertEqual([r['name'] for r in a.overview()['letters']],[issued['name']])
        with self.assertRaises(frappe.PermissionError):a.get_template(self.template['name'])
        frappe.set_user(self.other)
        for fn in (a.get,a.preview,a.pdf):
            with self.assertRaises(frappe.PermissionError):fn(issued['name'])
        self.assertEqual(a.overview()['letters'],[])
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):a.get(issued['name'])

    def test_missing_placeholders_unapproved_template_and_injection(self):
        c=self.draft(salary='')
        self.assertIn('salary',c['missing'])
        with self.assertRaises(frappe.ValidationError):self.act(c,'submit')
        t=dict(self.template,approved_wording=0)
        a.save_template(t,t['name'],t['revision'])
        with self.assertRaises(frappe.ValidationError):self.act(self.draft(),'submit')
        t.update(body='{{__import__}}')
        with self.assertRaises(frappe.ValidationError):a.save_template(t)
        t.update(body='<script>alert(1)</script> {{employee_name}}')
        safe=a.save_template(t)
        c=a.save_draft(self.employee.name,safe['name'],{})
        self.assertIn('&lt;script&gt;',a.preview(c['name']))
        self.assertNotIn('<script>',a.preview(c['name']))

    def test_stale_revision_and_native_write_blocked(self):
        c=self.draft();self.act(c,'submit')
        with self.assertRaises(frappe.ValidationError):self.act(c,'submit')
        d=frappe.get_doc(a.LETTER,c['name']);d.status='Completed'
        with self.assertRaises(frappe.PermissionError):d.save(ignore_permissions=True)

    def test_signatory_consent_and_employee_consent(self):
        c=self.act(self.draft(),'submit')
        with self.assertRaises(frappe.ValidationError):self.act(c,'approve',signature='Test')
        frappe.set_user(self.fixture.hr)
        with self.assertRaises(frappe.PermissionError):self.act(c,'approve',signature='Test',consent=1)
        frappe.set_user('Administrator');c=self.act(c,'approve',signature='Test',consent=1)
        with self.assertRaises(frappe.PermissionError):self.act(c,'acknowledge',signature='Test',consent=1)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',signature='Test')
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',signature='',consent=1)

    def test_expired_declined_cancelled_returned(self):
        c=self.issued();doc=frappe.get_doc(a.LETTER,c['name']);d=a.data(doc);d['expires']=str(add_days(today(),-1));doc.details=json.dumps(d);a.save(doc)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.ValidationError):self.act(c,'acknowledge',signature='Test',consent=1)
        frappe.set_user('Administrator');c=self.issued();frappe.set_user(self.user)
        c=self.act(c,'decline',reason='Please correct the role');self.assertEqual(c['status'],'Declined')
        frappe.set_user('Administrator');c=self.act(self.draft(),'submit');c=self.act(c,'return',reason='Revise terms');self.assertEqual(c['status'],'Draft')
        c=self.act(c,'cancel',reason='Withdrawn');self.assertEqual(c['status'],'Cancelled')

    def test_template_changes_do_not_change_issued_terms(self):
        c=self.issued();before=a.preview(c['name'])
        t=dict(self.template,body='Completely new terms')
        a.save_template(t,t['name'],t['revision'])
        self.assertEqual(a.preview(c['name']),before)

    def test_email_correct_linked_recipient_only_and_no_duplicate(self):
        t=dict(self.template,email_notifications=1);a.save_template(t,t['name'],t['revision'])
        with patch.object(frappe,'sendmail',wraps=frappe.sendmail) as mail, patch.dict(frappe.conf,{'host_name':'https://portal.example.invalid','webserver_port':8021}):
            c=self.issued();self.assertEqual(mail.call_count,1)
            self.assertEqual(mail.call_args.kwargs['recipients'],[self.user])
            self.assertFalse(mail.call_args.kwargs['now'])
            self.assertNotIn('50,000',mail.call_args.kwargs['message'])
            self.assertIn('https://portal.example.invalid/login?',mail.call_args.kwargs['message'])
            self.assertNotIn(':8021',mail.call_args.kwargs['message'])
            with self.assertRaises(frappe.ValidationError):self.act(c,'approve',signature='Test',consent=1)
            self.assertEqual(mail.call_count,1)

    def test_preview_does_not_persist_and_identity_is_not_spoofable(self):
        count=frappe.db.count(a.LETTER)
        result=a.preview_draft(self.employee.name,self.template['name'],dict(employee_name='Spoofed',salary='Example',designation='Engineer',joining_date=today()))
        self.assertEqual(frappe.db.count(a.LETTER),count)
        self.assertNotIn('Spoofed',result['html'])

    def test_disabled_employee_login_blocks_issue(self):
        c=self.act(self.draft(),'submit');frappe.db.set_value('User',self.user,'enabled',0)
        with self.assertRaises(frappe.ValidationError):self.act(c,'approve',signature='Test',consent=1)

    def test_branding_validation_and_draft_guidance(self):
        for change in (dict(accent_color='red;bad'),dict(expiry_days=0),dict(font_size=100),dict(page_size='Other'),dict(logo_data='data:image/svg+xml;base64,abc'),dict(body=a.SAMPLE,approved_wording=1)):
            with self.assertRaises(frappe.ValidationError):a.save_template(dict(self.template,**change))

    def test_cross_company_and_missing_revision_blocked(self):
        c=self.draft()
        with self.assertRaises(frappe.ValidationError):a.save_draft(self.employee.name,self.template['name'],{},c['name'])
        with self.assertRaises(frappe.ValidationError):a.act(c['name'],None,'submit')
        with patch.object(a,'company',return_value='Another Company'):
            with self.assertRaises(frappe.PermissionError):a.get(c['name'])
            with self.assertRaises(frappe.PermissionError):a.employee_defaults(self.employee.name)

    def test_queue_failure_does_not_issue_letter(self):
        before=self.employee.reload().designation
        t=dict(self.template,email_notifications=1);a.save_template(t,t['name'],t['revision'])
        c=self.act(self.draft(),'submit')
        with patch.object(frappe,'sendmail',side_effect=RuntimeError('Queue unavailable')):
            with self.assertRaises(RuntimeError):self.act(c,'approve',signature='Test',consent=1)
        self.assertEqual(a.get(c['name'])['status'],'Pending Approval')
        self.assertEqual(self.employee.reload().designation,before)

    def test_policy_placeholders_and_frozen_policy_acknowledgement(self):
        t=dict(self.template,policies='Policy for {{work_location}}\nKeep confidential records secure.')
        self.template=a.save_template(t,t['name'],t['revision'])
        c=self.draft(work_location='')
        self.assertIn('work_location',c['missing'])
        if not frappe.db.exists('Branch', {'company':self.employee.company,'branch':'Delhi'}):
            frappe.get_doc(dict(doctype='Branch',branch='Delhi',company=self.employee.company)).insert(ignore_permissions=True)
        c=self.draft(work_location='Delhi');c=self.act(self.act(c,'submit'),'approve',signature='Test',consent=1)
        self.assertIn('Policy for Delhi',a.preview(c['name']))
        self.assertIn('page-break-before:always',a.preview(c['name']))
        self.assertEqual(a.data(frappe.get_doc(a.LETTER,c['name']))['policies'],'Policy for Delhi\nKeep confidential records secure.')
        t=dict(self.template,policies='Changed policy');a.save_template(t,t['name'],t['revision'])
        self.assertNotIn('Changed policy',a.preview(c['name']))

    def test_policy_validation_and_legacy_preview(self):
        for policy in ('{{unsupported}}','[HR: Review policy]'):
            with self.assertRaises(frappe.ValidationError):a.save_template(dict(self.template,policies=policy))
        c=self.draft();doc=frappe.get_doc(a.LETTER,c['name']);d=a.data(doc);d['template_snapshot'].pop('layout_version',None);doc.details=json.dumps(d);doc.status='Completed'
        self.assertEqual(a.html(doc),a.legacy_html(doc))

    def test_pdf_footer_is_at_bottom_of_every_overflow_page(self):
        from io import BytesIO
        from pypdf import PdfReader
        c=self.draft();doc=frappe.get_doc(a.LETTER,c['name']);d=a.data(doc)
        d['body']='\n\n'.join(['A substantial employment paragraph with enough detail to wrap over several lines. '*5]*20)
        d['template_snapshot']['footer_text']='Company footer text'
        doc.details=json.dumps(d)
        reader=PdfReader(BytesIO(a.pdf_bytes(doc)))
        self.assertGreater(len(reader.pages),1)
        for index,page in enumerate(reader.pages,1):
            positions=[]
            def visit(text,cm,tm,font,size):
                if 'Page ' in text:positions.append(tm[5])
            content=page.extract_text(visitor_text=visit)
            self.assertIn('Company footer text',content)
            self.assertIn(f'Page {index} of {len(reader.pages)}',content)
            self.assertTrue(positions)
            branding=d.get('letterhead_snapshot',d['template_snapshot'].get('letterhead_snapshot')) or {}
            expected=(branding['footer_height']+2)*72/25.4 if branding.get('background') else 20
            self.assertAlmostEqual(positions[0],expected,places=1)

    def test_loi_reference_content_and_document_specific_consent(self):
        from sr_hrms.services.letter_templates import LOI_BODY,LOI_CONDITIONS
        from bs4 import BeautifulSoup
        self.template=a.save_template(dict(self.template,letter_kind='Letter of Intent',letter_heading='Letter of Intent',body=LOI_BODY,policies=LOI_CONDITIONS))
        c=self.draft(annual_ctc='INR 312000',monthly_ctc='INR 26000',reporting_time='11:00 AM',work_location='Head Office')
        soup=BeautifulSoup(a.preview(c['name']),'html.parser')
        self.assertEqual(len(soup.select('.document-list li')),10)
        for heading in ('1) Date of Joining','2) Cost to Company','3) PF Deduction','4) ESI','5) Salary Annexure','6) Reference Check & Documents','7) Verification of Documents','8) Training Period','9) Confidentiality of Salary Details','10) Company Guidelines'):
            self.assertIn(heading,soup.get_text())
        self.assertIn('within 24 hours',soup.get_text());self.assertIn('training period of 5 days',soup.get_text())
        self.assertNotIn('ANNEXURE A',soup.get_text())
        self.assertIn('Annexure A',soup.get_text())
        c=self.act(self.act(c,'submit'),'approve',signature='Test HR',consent=1)
        self.assertIn('letter of intent',c['company_signature']['consent'])
        frappe.set_user(self.user);c=self.act(c,'acknowledge',signature='Test Employee',consent=1)
        self.assertIn('letter of intent',c['employee_signature']['consent'])

    def test_loi_requires_ctc_and_reporting_time(self):
        from sr_hrms.services.letter_templates import LOI_BODY,LOI_CONDITIONS
        self.template=a.save_template(dict(self.template,letter_kind='Letter of Intent',body=LOI_BODY,policies=LOI_CONDITIONS))
        c=self.draft()
        for key in ('annual_ctc','monthly_ctc','reporting_time'):self.assertIn(key,c['missing'])
        with self.assertRaises(frappe.ValidationError):self.act(c,'submit')

    def test_later_template_approval_refreshes_identical_draft_on_submit(self):
        self.template=a.save_template(dict(self.template,approved_wording=0))
        c=self.draft()
        self.assertEqual(c['template_approval_state'],'unapproved')
        t=a.save_template(dict(self.template,approved_wording=1),self.template['name'],self.template['revision'])
        self.assertEqual(a.get(c['name'])['template_approval_state'],'approved')
        submitted=self.act(c,'submit')
        self.assertEqual(submitted['status'],'Pending Approval')
        self.assertEqual(submitted['template_snapshot']['revision'],t['revision'])

    def test_changed_or_revoked_template_cannot_silently_approve_draft(self):
        c=self.draft()
        t=a.save_template(dict(self.template,body='Changed terms {{employee_name}}'),self.template['name'],self.template['revision'])
        self.assertEqual(a.get(c['name'])['template_approval_state'],'changed')
        with self.assertRaisesRegex(frappe.ValidationError,'template changed'):self.act(c,'submit')
        a.save_template(dict(t,approved_wording=0),t['name'],t['revision'])
        with self.assertRaisesRegex(frappe.ValidationError,'is not approved'):self.act(c,'submit')

    def test_resend_uses_original_recipient_and_preserves_signed_terms(self):
        c=self.issued()
        with patch.object(frappe,'sendmail',wraps=frappe.sendmail) as mail:
            result=a.resend_invitation(c['name'],c['revision'])
            self.assertEqual(mail.call_args.kwargs['recipients'],[self.user])
            self.assertIn('What to do next',mail.call_args.kwargs['message'])
            self.assertNotIn('50,000',mail.call_args.kwargs['message'])
            self.assertEqual(result['hash'],c['hash']);self.assertEqual(result['company_signature'],c['company_signature'])
            with self.assertRaises(frappe.ValidationError):a.resend_invitation(result['name'],result['revision'])
            self.assertEqual(mail.call_count,1)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):a.resend_invitation(result['name'],result['revision'])

    def test_resend_draft_blocked_and_mail_escapes_employee_text(self):
        c=self.draft()
        with self.assertRaises(frappe.ValidationError):a.resend_invitation(c['name'],c['revision'])
        doc=frappe.get_doc(a.LETTER,c['name']);d=a.data(doc);d['values']['employee_name']='<script>bad</script>'
        d['template_snapshot']['letter_kind']='Letter of Intent'
        subject,message=a.invitation_email(doc,d)
        self.assertIn('Letter of Intent',subject);self.assertNotIn('<script>',message);self.assertIn('&lt;script&gt;',message)


class AppointmentLabelTests(unittest.TestCase):
    def test_master_ids_resolve_but_employee_reference_is_preserved(self):
        labels = {('Company', 'c1', 'company_name'): 'Company Ltd',
                  ('Designation', 'd1', 'designation_name'): 'Doctor',
                  ('Department', 'dp1', 'department_name'): 'Clinical',
                  ('Employment Type', 't1', 'employee_type_name'): 'Full Time',
                  ('Branch', 'b1', 'branch'): 'Gurugram'}
        with patch.object(frappe.db, 'get_value', side_effect=lambda *args: labels.get(args)):
            result = a.readable_letter_values(dict(company='c1', designation='d1',
                department='dp1', employment_type='t1', work_location='b1', employee_id='EMP-1'))
        self.assertEqual(result, dict(company='Company Ltd', designation='Doctor',
            department='Clinical', employment_type='Full Time', work_location='Gurugram', employee_id='EMP-1'))

    def test_free_text_and_blank_values_are_preserved(self):
        values = dict(designation='Senior Consultant', department='', salary='INR 50000')
        with patch.object(frappe.db, 'get_value', return_value=None):
            self.assertEqual(a.readable_letter_values(values), values)
        self.assertEqual(values['designation'], 'Senior Consultant')

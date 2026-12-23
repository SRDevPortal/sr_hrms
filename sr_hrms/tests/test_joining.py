import unittest, re, json, base64
from unittest.mock import patch
import frappe
from sr_hrms.services import joining as j

class JoiningTests(unittest.TestCase):
    def test_template_required_details_are_frozen_per_invitation(self):
        from sr_hrms.services.joining_schema import BHARAT_REQUIRED, bharat_requirements
        title='QA Doctor '+frappe.generate_hash(length=8)
        template=frappe.get_doc(dict(doctype='Joining Checklist Template',title=title,enabled=1,
            requirements=json.dumps(bharat_requirements(True)),required_candidate_fields=json.dumps(BHARAT_REQUIRED))).insert(ignore_permissions=True)
        app=j.create_invitation(dict(candidate_name='Template Test',email='template-'+frappe.generate_hash(length=8)+'@example.invalid',joining_date='2026-12-15',template=title))
        self.assertEqual(set(app['required_fields']),set(BHARAT_REQUIRED))
        self.assertEqual(len(app['documents']),9)
        template.required_candidate_fields=json.dumps([f for f in BHARAT_REQUIRED if f!='mother_name'])
        template.save(ignore_permissions=True)
        self.assertIn('mother_name',j.get_application(app['name'])['required_fields'])
        self.assertFalse(any(d['code']=='academic_degree' for d in bharat_requirements(False)))

    def test_candidate_activity_renews_idle_timeout(self):
        session=self.login();key='joining:session:'+j.digest(session)
        frappe.cache().expire(frappe.cache().make_key(key),2)
        self.assertTrue(j.keep_alive(session)['active'])
        self.assertGreater(frappe.cache().ttl(frappe.cache().make_key(key)),300)

    def test_candidate_absolute_timeout_still_requires_otp(self):
        session=self.login();key='joining:session:'+j.digest(session)
        auth=frappe.cache().get_value(key)
        auth['absolute_expires_on']='2000-01-01 00:00:00'
        frappe.cache().set_value(key,auth,expires_in_sec=3600)
        with self.assertRaises(frappe.PermissionError):j.keep_alive(session)

    def test_expired_link_status_has_clear_message_without_identity(self):
        self.app=j.send_invitation(self.app['name'],self.app['revision'])
        token=re.search('/join#([^"<]+)',self.mail.call_args.kwargs['message']).group(1)
        self.assertTrue(j.invitation_status(token)['available'])
        frappe.db.set_value(j.APP,self.app['name'],'expires_on','2000-01-01')
        result=j.invitation_status(token)
        self.assertFalse(result['available']);self.assertIn('expired',result['message'])
        self.assertNotIn(self.app['email'],str(result))

    def test_suppressed_otp_does_not_replace_previous_code(self):
        self.app=j.send_invitation(self.app['name'],self.app['revision'])
        token=re.search('/join#([^"<]+)',self.mail.call_args.kwargs['message']).group(1)
        j.request_code(token);code=re.search(r'code is (\d{6})',self.mail.call_args.kwargs['message']).group(1)
        with patch.object(frappe,'sendmail',return_value=None):
            with self.assertRaises(frappe.ValidationError):j.request_code(token)
        self.assertTrue(j.verify_code(token,code)['session'])

    def test_identical_save_retry_is_idempotent(self):
        session=self.login();revision=self.app['revision']
        result=j.candidate_save(session,revision,{'first_name':'Retry'})
        again=j.candidate_save(session,revision,{'first_name':'Retry'})
        self.assertEqual(result['revision'],again['revision'])
        with self.assertRaises(frappe.ValidationError):j.candidate_save(session,revision,{'first_name':'Different'})

    def test_submit_retry_does_not_duplicate_reviewer_notification(self):
        session=self.login()
        frappe.db.set_value(j.APP,self.app['name'],'status','Submitted')
        with patch.object(j,'notify_reviewer') as notify:
            self.assertEqual(j.submit(session,0)['status'],'Submitted');notify.assert_not_called()

    def test_suppressed_invitation_does_not_change_token_or_status(self):
        before=frappe.get_doc(j.APP,self.app['name'])
        with patch.object(frappe,'sendmail',return_value=None):
            with self.assertRaises(frappe.ValidationError):
                j.send_invitation(before.name,before.revision)
        after=frappe.get_doc(j.APP,before.name)
        self.assertEqual(after.generation,before.generation)
        self.assertEqual(after.token_hash,before.token_hash)
        self.assertEqual(after.delivery_status,'Not Sent')

    def test_missing_queue_identity_is_not_success(self):
        with patch.object(frappe,'sendmail',return_value=frappe._dict(name='missing-queue')):
            with self.assertRaises(frappe.ValidationError):
                j.send_invitation(self.app['name'],self.app['revision'])

    def test_legacy_queued_without_queue_displays_missing(self):
        doc=frappe.get_doc(j.APP,self.app['name']);doc.delivery_status='Queued'
        self.assertEqual(j.invitation_delivery(doc),'Queue missing')

    def test_invitation_tracks_actual_queue_status(self):
        result=j.send_invitation(self.app['name'],self.app['revision'])
        doc=frappe.get_doc(j.APP,self.app['name'])
        self.assertEqual(result['delivery_status'],'Queued')
        for raw,expected in [('Sent','Sent'),('Error','Failed'),('Not Sent','Queued')]:
            frappe.db.set_value('Email Queue',doc.invitation_email_queue,'status',raw)
            self.assertEqual(j.invitation_delivery(doc),expected)

    def test_reviewer_notification_is_in_app_only_and_replay_safe(self):
        doc = frappe.get_doc('Joining Application', self.app['name'])
        self.mail.reset_mock()
        self.assertTrue(j.notify_reviewer(doc))
        self.assertTrue(j.notify_reviewer(doc))
        self.mail.assert_not_called()
        rows = frappe.get_all('HR Message', filters={
            'reference_doctype': 'Joining Application', 'reference_name': doc.name,
            'recipient': doc.reviewer, 'subject': 'Joining application ready for review',
        }, fields=['name', 'email_status'])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].email_status, 'Skipped')
        self.assertTrue(frappe.db.exists('Notification Log', rows[0].name))


    def test_template_controls_doctor_documents(self):
        from sr_hrms.services.joining_schema import checklist_snapshot, starter_requirements
        general = checklist_snapshot(starter_requirements(), 'Fresher')
        codes = {i['code'] for i in general}
        self.assertNotIn('physical_photos', codes)
        self.assertNotIn('doctor_internship', codes)
        self.assertTrue({'photo', 'relative_aadhaar_front', 'relative_aadhaar_back'} <= codes)
        rows = starter_requirements() + [dict(code='bams_marksheets', label='BAMS Marksheets',
            applies='All', required=1, stage='Approval', waivable=1)]
        self.assertIn('bams_marksheets', {i['code'] for i in checklist_snapshot(rows, 'Fresher')})

    def test_overview_does_not_wait_for_antivirus(self):
        with patch.object(j, 'scanner_ready', side_effect=AssertionError('Blocking scan in overview')):
            result = j.overview()
        self.assertIsNone(result['scanner_ready'])
        self.assertIn('rows', result)

    @patch.object(j, 'scanning_required', return_value=True)
    def test_scanner_status_caches_health_and_rechecks_after_expiry(self, required):
        key = 'joining:scanner-health:v2'
        cache = frappe.cache()
        cache.delete_value(key)
        try:
            with patch.object(j, 'scanner_ready', return_value=True) as probe:
                self.assertTrue(j.scanner_status()['ready'])
                self.assertTrue(j.scanner_status()['ready'])
                probe.assert_called_once()
            cache.delete_value(key)
            with patch.object(j, 'scanner_ready', return_value=False) as probe:
                self.assertFalse(j.scanner_status()['ready'])
                self.assertFalse(j.scanner_status()['ready'])
                probe.assert_called_once()
        finally:
            cache.delete_value(key)

    def test_guest_cannot_probe_scanner_status(self):
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):
            j.scanner_status()

    def test_invitation_uses_public_host_without_internal_port(self):
        with patch.dict(frappe.conf, {'host_name':'https://example.invalid', 'webserver_port':8021}):
            j.send_invitation(self.app['name'], self.app['revision'])
        body = self.mail.call_args.kwargs['message']
        self.assertIn('https://example.invalid/join#', body)
        self.assertNotIn('example.invalid:8021', body)

    def test_invitation_email_escapes_names_and_includes_steps(self):
        from sr_hrms.services.joining_email import invitation, verification
        doc = frappe._dict(company='Example & Co', candidate_name='<script>alert(1)</script>', joining_date='2026-11-01', expires_on='2026-11-02')
        body = invitation(doc, 'https://example.invalid/join#synthetic-token')
        self.assertIn('https://example.invalid/join#synthetic-token', body)
        self.assertNotIn('<script>', body)
        self.assertIn('Example &amp; Co', body)
        self.assertIn('01 Nov 2026', body)
        self.assertIn('02 Nov 2026', body)
        self.assertIn('save your progress', body)
        self.assertIn('code is 123456', verification('123456'))

    def test_wrong_otp_attempts_are_exhausted(self):
        self.app = j.send_invitation(self.app['name'], self.app['revision'])
        token = re.search('/join#([^"<]+)', self.mail.call_args.kwargs['message']).group(1)
        j.request_code(token)
        code = re.search(r'code is (\d{6})', self.mail.call_args.kwargs['message']).group(1)
        wrong = '111111' if code != '111111' else '222222'
        for _ in range(5):
            with self.assertRaises(frappe.PermissionError):
                j.verify_code(token, wrong)
        with self.assertRaises(frappe.RateLimitExceededError):
            j.verify_code(token, code)

    def test_expired_candidate_session_denies_read_and_write(self):
        session = self.login()
        frappe.cache().delete_value('joining:session:' + j.digest(session))
        with self.assertRaises(frappe.PermissionError):
            j.candidate_view(session)
        with self.assertRaises(frappe.PermissionError):
            j.candidate_save(session, self.app['revision'], {'first_name':'Changed'})

    def test_upload_encoding_size_and_item_guards(self):
        session = self.login()
        for code, content in [('aadhaar', ''), ('aadhaar', '%%%'), ('unknown', 'YQ=='), ('physical_photos', 'YQ==')]:
            with self.subTest(code=code, content=content), self.assertRaises(frappe.ValidationError):
                j.upload(session, self.app['revision'], code, 'test.png', content)
        with patch.object(j, 'settings', return_value=frappe._dict(upload_limit_mb=1)):
            with self.assertRaises(frappe.ValidationError):
                j.upload(session, self.app['revision'], 'aadhaar', 'test.png', 'A' * 1500000)

    def test_invalid_document_versions(self):
        session = self.login()
        with patch.object(j, 'scan_content'):
            self.app = j.upload(session, self.app['revision'], 'aadhaar', 'test.png', base64.b64encode(b'version guard fixture').decode())
        for version in ('wrong', '1.5', -2, 999, None):
            with self.subTest(version=version), self.assertRaises(frappe.ValidationError):
                j.download(self.app['name'], 'aadhaar', version=version, session=session)

    def test_invalid_physical_photo_counts(self):
        doc = frappe.get_doc(j.APP, self.app['name'])
        doc.status = 'Under Review'
        j.save(doc, 'Synthetic review fixture')
        for value in (-1, 5, 'abc', 1.5, '', None):
            with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
                j.review(doc.name, doc.revision, 'photos', code='physical_photos', value=value)

    def test_review_requires_evidence_and_reason(self):
        doc = frappe.get_doc(j.APP, self.app['name'])
        for action in ('approve', 'start'):
            with self.assertRaises(frappe.ValidationError):
                j.review(doc.name, doc.revision, action)
        doc.status = 'Under Review'
        j.save(doc, 'Synthetic review fixture')
        for action, code in [('verify', 'aadhaar'), ('reject_item', 'aadhaar'), ('waive', 'pan'), ('corrections', None), ('reject', None)]:
            with self.subTest(action=action), self.assertRaises(frappe.ValidationError):
                j.review(doc.name, doc.revision, action, code=code)

    def test_experienced_full_checklist_to_employee(self):
        self.app = j.create_invitation(dict(candidate_name='Experienced Test', email='experienced-' + frappe.generate_hash(length=8) + '@example.invalid', joining_date='2026-11-01', category='Experienced', template='Standard Joining'))
        session = self.login()
        self.assertEqual(len(self.app['documents']), 18)
        self.app = j.candidate_save(session, self.app['revision'], dict(first_name='Experienced', date_of_birth='1990-01-01', gender='Male', mobile_no='9999999999', address='Synthetic address', emergency_name='Friend', emergency_relationship='Friend', emergency_phone='9999999998',pan_number='ABCDE1234F',aadhaar_number='234567890123'))
        required = [i['code'] for i in self.app['documents'] if i['required'] and i['stage'] != 'Joining']
        self.assertTrue({'salary_1','salary_2','salary_3','statement_1','statement_2','statement_3','experience'} <= set(required))
        # File validation/ClamAV has separate real integration coverage.
        with patch.object(j, 'scan_content'):
            for code in required:
                self.app = j.upload(session, self.app['revision'], code, 'synthetic.png', base64.b64encode(('synthetic-' + code + frappe.generate_hash(length=8)).encode()).decode())
        self.app = j.submit(session, self.app['revision'])
        self.app = j.review(self.app['name'], self.app['revision'], 'start')
        for code in required:
            self.app = j.review(self.app['name'], self.app['revision'], 'verify', code=code)
        self.app = j.review(self.app['name'], self.app['revision'], 'approve')
        self.app = j.convert(self.app['name'], self.app['revision'], employee_code='JOIN-' + frappe.generate_hash(length=6))
        self.assertEqual(self.app['status'], 'Converted')
        employee = frappe.get_doc('Employee', self.app['employee'])
        self.assertFalse(employee.user_id)
        self.assertEqual(employee.custom_sr_status, 'Pending Onboarding')

    def test_scanner_readiness_requires_successful_scan(self):
        with patch.object(j.shutil, 'which', return_value=None):
            self.assertFalse(j.scanner_ready())
        with patch.object(j.shutil, 'which', return_value='/usr/bin/clamscan'), patch.object(j.subprocess, 'run') as scan:
            for code in (1, 2):
                scan.return_value.returncode = code
                self.assertFalse(j.scanner_ready())
            scan.return_value.returncode = 0
            self.assertTrue(j.scanner_ready())
            scan.side_effect = j.subprocess.TimeoutExpired('clamscan', 15)
            self.assertFalse(j.scanner_ready())
            scan.side_effect = OSError('Scanner unavailable')
            self.assertFalse(j.scanner_ready())

    def test_disabled_delivery_still_allows_hr_drafts(self):
        self.config.enabled = 0
        self.config.save(ignore_permissions=True)
        result = j.create_invitation(dict(candidate_name='Draft only', email='draft-' + frappe.generate_hash(length=8) + '@example.invalid', joining_date='2026-11-01', template='Standard Joining'))
        self.assertEqual(result['status'], 'Draft')
        self.assertEqual(result['delivery_status'], 'Not Sent')
        with self.assertRaises(frappe.ValidationError):
            j.send_invitation(result['name'], result['revision'])

    def test_verification_is_single_use_and_rate_limited(self):
        self.app = j.send_invitation(self.app['name'], self.app['revision'])
        token = re.search('/join#([^"<]+)', self.mail.call_args.kwargs['message']).group(1)
        j.request_code(token)
        code = re.search('code is (\\d{6})', self.mail.call_args.kwargs['message']).group(1)
        j.verify_code(token, code)
        with self.assertRaises(frappe.PermissionError):
            j.verify_code(token, code)
        key = 'synthetic-limit-' + frappe.generate_hash(length=16)
        j.limited(key, 1, 60)
        with self.assertRaises(frappe.RateLimitExceededError):
            j.limited(key, 1, 60)

    def test_otp_queue_failure_preserves_previous_code_and_has_reference(self):
        self.app = j.send_invitation(self.app['name'], self.app['revision'])
        token = re.search('/join#([^"<]+)', self.mail.call_args.kwargs['message']).group(1)
        j.request_code(token)
        code = re.search(r'code is (\d{6})', self.mail.call_args.kwargs['message']).group(1)
        self.assertEqual(self.mail.call_args.kwargs['reference_doctype'], j.APP)
        self.assertEqual(self.mail.call_args.kwargs['reference_name'], self.app['name'])
        with patch.object(frappe, 'sendmail', side_effect=RuntimeError('Synthetic queue failure')):
            with self.assertRaises(RuntimeError):
                j.request_code(token)
        self.assertTrue(j.verify_code(token, code)['session'])

    def test_company_hr_access_and_disabled_settings(self):
        with patch.object(j, 'is_admin', return_value=False), patch.object(frappe, 'get_roles', return_value=['HR HRO']):
            frappe.session.user = 'unassigned@example.invalid'
            self.assertEqual(j.get_application(self.app['name'])['name'], self.app['name'])
            self.assertNotIn('reviewer=', j.query())
            foreign = frappe._dict(company='Different company', reviewer=frappe.session.user)
            self.assertFalse(j.permitted(foreign))
        frappe.set_user('Administrator')
        self.config.enabled = 0
        self.config.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            j.request_code('invalid')

    def test_deferred_document_collect_and_review_after_conversion(self):
        doc = frappe.get_doc(j.APP, self.app['name'])
        items = json.loads(doc.documents)
        item = next(i for i in items if i['code'] == 'experience')
        item.update(stage='Joining', status='Missing')
        doc.documents = json.dumps(items)
        doc.status = 'Converted'
        j.save(doc, 'Synthetic deferred fixture')
        with patch.object(j, 'scan_content'):
            result = j.hr_upload(doc.name, doc.revision, 'experience', 'synthetic.png', base64.b64encode(b'synthetic deferred evidence').decode())
        result = j.review(doc.name, result['revision'], 'verify', code='experience')
        self.assertEqual(next(i for i in result['documents'] if i['code'] == 'experience')['status'], 'Verified')
        with self.assertRaises(frappe.ValidationError):
            j.review(doc.name, result['revision'], 'reject_item', code='aadhaar', reason='Not a deferred item')

    def test_otp_resend_revokes_previous_session(self):
        session = self.login()
        j.send_invitation(self.app['name'], self.app['revision'])
        with self.assertRaises(frappe.PermissionError):
            j.candidate_view(session)

    def setUp(self):
        frappe.set_user('Administrator')
        self.previous_test_flag = frappe.flags.in_test
        self.previous_ip = getattr(frappe.local, 'request_ip', None)
        frappe.local.request_ip = 'joining-test-' + frappe.generate_hash(length=16)
        frappe.flags.in_test = True
        self.mail_patch = patch.object(frappe, 'sendmail')
        self.mail = self.mail_patch.start()
        def queue_fixture(**kwargs):
            # Persist queue identity without any transport or recipient delivery.
            queue=frappe.get_doc(dict(doctype='Email Queue', status='Not Sent',
                reference_doctype=kwargs.get('reference_doctype'),
                reference_name=kwargs.get('reference_name'), message=kwargs.get('message')))
            queue.db_insert()
            return queue
        self.mail.side_effect = queue_fixture
        from sr_hrms.tests.shared.email import outgoing_account
        outgoing_account()
        self.config = j.settings()
        self.config.enabled = 1
        self.config.policy_reviewed = 1
        self.config.save(ignore_permissions=True)
        self.app = j.create_invitation(dict(candidate_name='Joining Test', email='joining-' + frappe.generate_hash(length=8) + '@example.invalid', joining_date='2026-11-01', category='Fresher', template='Standard Joining'))

    def tearDown(self):
        self.mail_patch.stop()
        frappe.db.rollback()
        frappe.clear_cache()
        frappe.flags.in_test = self.previous_test_flag
        frappe.local.request_ip = self.previous_ip

    def login(self):
        self.app = j.send_invitation(self.app['name'], self.app['revision'])
        token = re.search('/join#([^"<]+)', self.mail.call_args.kwargs['message']).group(1)
        j.request_code(token)
        code = re.search('code is (\\d{6})', self.mail.call_args.kwargs['message']).group(1)
        result = j.verify_code(token, code)
        self.app = result['application']
        return result['session']

    def test_form_submit_review_and_exception_guards(self):
        session = self.login()
        data = dict(first_name='Joining', last_name='Test', date_of_birth='2000-01-01', gender='Male', mobile_no='9999999999', address='Synthetic address', emergency_name='Test Contact', emergency_relationship='Friend', emergency_phone='9999999998',pan_number='ABCDE1234F',aadhaar_number='234567890123')
        self.app = j.candidate_save(session, self.app['revision'], data)
        with self.assertRaises(frappe.ValidationError):
            j.submit(session, self.app['revision'])
        for row in self.app['documents']:
            if row['required'] and row['status'] == 'Missing' and (row['stage'] != 'Joining'):
                if row.get('waivable'):
                    self.app = j.candidate_exception(session, self.app['revision'], row['code'], 'Pending evidence')
                else:
                    with self.assertRaises(frappe.ValidationError):
                        j.candidate_exception(session, self.app['revision'], row['code'], 'Pending evidence')
        with self.assertRaises(frappe.ValidationError):
            j.submit(session, self.app['revision'])
        with patch.object(j, 'scan_content'):
            for row in self.app['documents']:
                if row['required'] and row['stage'] != 'Joining' and row['status'] != 'Not Applicable':
                    self.app = j.upload(session, self.app['revision'], row['code'], 'synthetic.png',
                        base64.b64encode(('evidence-' + row['code']).encode()).decode())
        self.app = j.submit(session, self.app['revision'])
        self.assertEqual(self.app['status'], 'Submitted')
        with self.assertRaises(frappe.ValidationError):
            j.candidate_save(session, self.app['revision'], data)
        self.app = j.review(self.app['name'], self.app['revision'], 'start')
        with self.assertRaises(frappe.ValidationError):
            j.review(self.app['name'], self.app['revision'], 'approve')
        with self.assertRaises(frappe.ValidationError):
            j.review(self.app['name'], self.app['revision'], 'waive', code='aadhaar', reason='Testing')
        self.app = j.review(self.app['name'], self.app['revision'], 'corrections', reason='Please upload missing evidence')
        self.assertEqual(j.candidate_view(session)['status'], 'Changes Requested')

    def test_revocation_and_direct_write(self):
        session = self.login()
        doc = frappe.get_doc(j.APP, self.app['name'])
        with self.assertRaises(frappe.PermissionError):
            doc.save(ignore_permissions=True)
        self.app = j.review(self.app['name'], self.app['revision'], 'revoke', reason='Test')
        with self.assertRaises(frappe.PermissionError):
            j.candidate_view(session)

    def test_conversion_has_no_login_and_is_idempotent(self):
        session = self.login()
        self.app = j.candidate_save(session, self.app['revision'], dict(first_name='Joining', date_of_birth='2000-01-01', gender='Male', mobile_no='9999999999', address='Test address', emergency_name='Friend', emergency_relationship='Friend', emergency_phone='9999999998',pan_number='ABCDE1234F',aadhaar_number='234567890123'))
        doc = frappe.get_doc(j.APP, self.app['name'])
        # This test isolates login/idempotency; full evidence conversion is below.
        doc.documents = '[]'
        doc.status = 'Approved'
        j.save(doc, 'Test fixture approval')
        result = j.convert(doc.name, doc.revision, employee_code='JOIN-' + frappe.generate_hash(length=6))
        self.assertEqual(result['status'], 'Converted')
        employee = frappe.get_doc('Employee', result['employee'])
        self.assertFalse(employee.user_id)
        self.assertEqual(employee.custom_sr_status, 'Pending Onboarding')
        self.assertEqual(j.convert(doc.name, doc.revision)['employee'], employee.name)

    @patch.object(j, 'scanning_required', return_value=False)
    def test_repeated_private_evidence_survives_conversion(self, required):
        import io
        from PIL import Image
        stream = io.BytesIO()
        Image.new('RGB', (4, 4), 'blue').save(stream, format='PNG')
        session = self.login()
        self.app = j.candidate_save(session, self.app['revision'], dict(first_name='Joining',
            date_of_birth='2000-01-01', gender='Male', mobile_no='9999999999',
            address='QA address', emergency_name='Friend', emergency_relationship='Friend',
            emergency_phone='9999999998', pan_number='ABCDE1234F', aadhaar_number='234567890123'))
        for code in [i['code'] for i in self.app['documents'] if i['required'] and i['stage'] != 'Joining' and i['status'] != 'Not Applicable']:
            self.app = j.upload(session, self.app['revision'], code, 'fixture.png',
                base64.b64encode(stream.getvalue()).decode())
        doc = frappe.get_doc(j.APP, self.app['name'])
        items = json.loads(doc.documents)
        for item in items:
            if item.get('versions'):
                item['status'] = 'Verified'
                file = frappe.get_doc('File', item['versions'][-1]['file'])
                self.assertEqual(file.is_private, 1)
                self.assertEqual(file.attached_to_name, doc.name)
        doc.documents = json.dumps(items)
        doc.status = 'Approved'
        j.save(doc, 'QA fixture approval')
        converted = j.convert(doc.name, doc.revision, employee_code='JOIN-' + frappe.generate_hash(length=6))
        employee = frappe.get_doc('Employee', converted['employee'])
        self.assertFalse(employee.user_id)
        files = frappe.get_all('File', filters={'attached_to_doctype':'Employee',
            'attached_to_name':employee.name}, fields=['name', 'is_private', 'file_url'])
        self.assertTrue(files)
        self.assertTrue(all(file.is_private for file in files))
        for file in files:
            self.assertEqual(frappe.get_doc('File', file.name).get_content(), stream.getvalue())
        self.assertEqual(j.convert(doc.name, doc.revision)['employee'], employee.name)

    def test_guest_cannot_read_hr_records(self):
        session = self.login()
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError):
            j.get_application(self.app['name'])
        self.assertEqual(j.candidate_view(session)['name'], self.app['name'])
        with self.assertRaises(frappe.ValidationError):
            j.candidate_save(session, self.app['revision'], {'status': 'Approved'})

    def test_duplicate_invitation_and_snapshot(self):
        with self.assertRaises(frappe.ValidationError):
            j.create_invitation(dict(candidate_name='Duplicate', email=self.app['email'], joining_date='2026-11-01', template='Standard Joining'))
        template = frappe.get_doc('Joining Checklist Template', 'Standard Joining')
        rows = json.loads(template.requirements)
        rows[0]['label'] = 'Changed template'
        template.requirements = json.dumps(rows)
        template.save(ignore_permissions=True)
        self.assertNotEqual(j.get_application(self.app['name'])['documents'][0]['label'], 'Changed template')

    def test_stale_revision_and_bad_details(self):
        session = self.login()
        with self.assertRaises(frappe.ValidationError):
            j.candidate_save(session, self.app['revision'] - 1, {'first_name':'Stale edit'})
        with self.assertRaises(frappe.ValidationError):
            j.candidate_save(session, self.app['revision'], {'date_of_birth': '2099-01-01'})
        with self.assertRaises(frappe.ValidationError):
            j.candidate_save(session, self.app['revision'], {'ifsc_code': 'invalid'})

    @patch.object(j, 'scanning_required', return_value=True)
    def test_upload_validation_and_fail_closed_scanner(self, required):
        with self.assertRaises(frappe.ValidationError):
            j.scan_content(b'not a pdf', 'test.pdf')
        with self.assertRaises(frappe.ValidationError):
            j.scan_content(b'anything', 'test.exe')
        from PIL import Image
        import io
        stream = io.BytesIO()
        Image.new('RGB', (4, 4)).save(stream, format='PNG')
        with patch.object(j.shutil, 'which', return_value=None):
            with self.assertRaises(frappe.ValidationError):
                j.scan_content(stream.getvalue(), 'photo.png')

    @patch.object(j, 'scanning_required', return_value=False)
    def test_optional_scanning_preserves_file_validation(self, required):
        from PIL import Image
        import io
        stream = io.BytesIO()
        Image.new('RGB', (4, 4)).save(stream, format='PNG')
        with patch.object(j.subprocess, 'run', side_effect=AssertionError('Scanner should not run')):
            j.scan_content(stream.getvalue(), 'photo.png')
            self.assertFalse(j.scanner_status()['scanning_enabled'])
            self.assertFalse(j.scanner_status()['required'])
            for raw, filename in [(b'bad', 'photo.png'), (b'bad', 'document.pdf'), (b'bad', 'run.exe')]:
                with self.assertRaises(frappe.ValidationError):
                    j.scan_content(raw, filename)

    @patch.object(j, 'scanning_required', return_value=False)
    def test_candidate_upload_without_scanner_is_private(self, required):
        from PIL import Image
        import io
        stream = io.BytesIO()
        Image.new('RGB', (4, 4)).save(stream, format='PNG')
        session = self.login()
        with patch.object(j.subprocess, 'run', side_effect=AssertionError('Scanner should not run')):
            result = j.upload(session, self.app['revision'], 'aadhaar', 'photo.png', base64.b64encode(stream.getvalue()).decode())
        self.assertEqual(next(i for i in result['documents'] if i['code']=='aadhaar')['status'], 'Uploaded')
        files = frappe.get_all('File', filters={'attached_to_doctype':j.APP, 'attached_to_name':self.app['name']}, fields=['is_private'])
        self.assertTrue(files)
        self.assertTrue(all(f.is_private for f in files))
        with self.assertRaises(frappe.PermissionError):
            j.download('another-application', 'aadhaar', session=session)

    def test_upload_replace_and_foreign_download(self):
        session = self.login()
        with patch.object(j, 'scan_content'):
            self.app = j.upload(session, self.app['revision'], 'aadhaar', 'test.png', base64.b64encode(b'synthetic scan fixture').decode())
        self.assertEqual(next((i for i in self.app['documents'] if i['code'] == 'aadhaar'))['status'], 'Uploaded')
        refreshed=j.candidate_view(session)
        item=next(i for i in refreshed['documents'] if i['code']=='aadhaar')
        self.assertEqual(item['status'],'Uploaded')
        self.assertEqual(len(item['versions']),1)
        self.assertTrue(frappe.db.exists('File',item['versions'][0]['file']))
        self.assertEqual(next(i for i in refreshed['documents'] if i['code']=='pan')['status'],'Missing')
        with self.assertRaises(frappe.PermissionError):
            j.download('another-application', 'aadhaar', session=session)
        doc = frappe.get_doc(j.APP, self.app['name'])
        doc.status = 'Under Review'
        j.save(doc, 'Test review fixture')
        self.app = j.review(doc.name, doc.revision, 'verify', code='aadhaar')
        self.app = j.review(doc.name, self.app['revision'], 'corrections', reason='Please correct details')
        with patch.object(j, 'scan_content'):
            with self.assertRaises(frappe.ValidationError):
                j.upload(session, self.app['revision'], 'aadhaar', 'test.png', base64.b64encode(b'other').decode())

    def test_template_rejects_duplicate_codes(self):
        template = frappe.get_doc('Joining Checklist Template', 'Standard Joining')
        rows = json.loads(template.requirements)
        rows.append(dict(rows[0]))
        template.requirements = json.dumps(rows)
        with self.assertRaises(frappe.ValidationError):
            template.save(ignore_permissions=True)

    def test_expired_link_and_wrong_otp(self):
        session = self.login()
        with self.assertRaises(frappe.PermissionError):
            j.verify_code('invalid', '000000')
        frappe.db.set_value(j.APP, self.app['name'], 'expires_on', '2000-01-01')
        with self.assertRaises(frappe.PermissionError):
            j.candidate_view(session)

    def test_sensitive_alternative_change_resets_verification(self):
        session = self.login()
        doc = frappe.get_doc(j.APP, self.app['name'])
        items = json.loads(doc.documents)
        next((i for i in items if i['code'] == 'bank'))['status'] = 'Verified'
        doc.documents = json.dumps(items)
        j.save(doc, 'Test fixture')
        result = j.candidate_save(session, doc.revision, {'bank_account_number': '12345678'})
        self.assertEqual(next((i for i in result['documents'] if i['code'] == 'bank'))['status'], 'Under Review')

    def test_new_employee_activation_waits_for_joining_tasks(self):
        employee = frappe._dict(name='SYNTHETIC', custom_sr_status='Active')
        app=frappe._dict(documents=json.dumps([{'code':'bank','label':'Bank details','required':1,'status':'Missing'}]), details='{}')
        with patch.object(frappe.db, 'exists', return_value=True), patch.object(frappe.db, 'get_value', return_value='application'), patch.object(frappe, 'get_doc', return_value=app):
            with self.assertRaises(frappe.ValidationError):
                j.employee_activation_guard(employee)

    def test_public_upload_is_rejected_at_each_transition(self):
        session=self.login()
        self.app=j.candidate_save(session,self.app['revision'],dict(first_name='Evidence',date_of_birth='2000-01-01',gender='Male',mobile_no='9999999999',address='Synthetic address',emergency_name='Friend',emergency_relationship='Friend',emergency_phone='9999999998',pan_number='ABCDE1234F',aadhaar_number='234567890123'))
        with patch.object(j,'scan_content'):
            self.app=j.upload(session,self.app['revision'],'aadhaar','synthetic.png',base64.b64encode(b'isolated evidence test').decode())
        doc=frappe.get_doc(j.APP,self.app['name'])
        item=next(i for i in json.loads(doc.documents) if i['code']=='aadhaar')
        doc.documents=json.dumps([item]);j.save(doc,'Isolated evidence test')
        frappe.db.set_value('File',item['versions'][-1]['file'],'is_private',0)
        with self.assertRaisesRegex(frappe.ValidationError,'Aadhaar'):
            j.submit(session,doc.revision)
        self.assertEqual(frappe.db.get_value(j.APP,doc.name,'status'),'Draft')
        doc.status='Under Review';j.save(doc,'Isolated review fixture')
        with self.assertRaisesRegex(frappe.ValidationError,'Aadhaar'):
            j.review(doc.name,doc.revision,'verify',code='aadhaar')
        item['status']='Verified';doc.documents=json.dumps([item]);j.save(doc,'Legacy verified fixture')
        with self.assertRaisesRegex(frappe.ValidationError,'Aadhaar'):
            j.review(doc.name,doc.revision,'approve')
        doc.status='Approved';j.save(doc,'Legacy approved fixture')
        with self.assertRaisesRegex(frappe.ValidationError,'Aadhaar'):
            j.convert(doc.name,doc.revision,employee_code='JOIN-BLOCKED')
        self.assertFalse(frappe.db.get_value(j.APP,doc.name,'employee'))

    def test_full_bank_alternative_review_and_conversion(self):
        session = self.login()
        doc = frappe.get_doc(j.APP, self.app['name'])
        items = json.loads(doc.documents)
        doc.documents = json.dumps([i for i in items if i['code'] in ('bank', 'physical_photos')])
        j.save(doc, 'Synthetic small checklist')
        self.app = j.candidate_save(session, doc.revision, dict(first_name='Joining', date_of_birth='2000-01-01', gender='Male', mobile_no='9999999999', address='Test address', emergency_name='Friend', emergency_relationship='Friend', emergency_phone='9999999998',pan_number='ABCDE1234F',aadhaar_number='234567890123', bank_holder='Joining', bank_account_number='123456789', ifsc_code='SBIN0001234'))
        self.app = j.submit(session, self.app['revision'])
        self.app = j.review(doc.name, self.app['revision'], 'start')
        self.app = j.review(doc.name, self.app['revision'], 'verify', code='bank')
        self.app = j.review(doc.name, self.app['revision'], 'approve')
        self.app = j.convert(doc.name, self.app['revision'], employee_code='JOIN-' + frappe.generate_hash(length=6))
        employee = frappe.get_doc('Employee', self.app['employee'])
        self.assertEqual(employee.custom_sr_ifsc, 'SBIN0001234')
        self.assertTrue(employee.custom_sr_emergency_contacts)
        # Missing physical photographs must not prevent activation.
        j.employee_activation_guard(frappe._dict(name=employee.name, custom_sr_status='Active'))
        j.employee_activation_guard(frappe._dict(name=employee.name, custom_sr_status='Active'))

    def test_pagination_reaches_records_beyond_500(self):
        source=frappe.get_doc(j.APP,self.app['name'])
        for i in range(501):
            doc=frappe.copy_doc(source)
            doc.name='AUDIT-PAGE-'+frappe.generate_hash(length=15)
            doc.candidate_name='Pagination candidate '+str(i)
            doc.db_insert()
        first=j.overview(search='Pagination candidate',page_length=100)
        last=j.overview(search='Pagination candidate',start=500,page_length=100)
        self.assertEqual(first['total'],501)
        self.assertEqual(len(last['rows']),1)
        self.assertGreaterEqual(first['stats']['total'],502)

    def test_invitation_delivery_tracks_specific_queue(self):
        doc=frappe._dict(name='TEST',invitation_email_queue='INVITE-QUEUE',delivery_status='Queued')
        with patch.object(frappe.db,'get_value',return_value='Sent') as query:
            self.assertEqual(j.invitation_delivery(doc),'Sent')
            self.assertEqual(query.call_args.args,('Email Queue','INVITE-QUEUE','status'))
        with patch.object(frappe.db,'get_value',return_value='Error'):
            self.assertEqual(j.invitation_delivery(doc),'Failed')
        with patch.object(frappe.db,'get_value',return_value=None):
            self.assertEqual(j.invitation_delivery(doc),'Queue missing')

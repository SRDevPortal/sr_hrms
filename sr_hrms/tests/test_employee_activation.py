import json
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

import frappe
from frappe.utils import today, add_days
from sr_hrms.services import joining as joining
from sr_hrms.services import employee_activation as activation


class ActivationTests(unittest.TestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        # Legacy User-created fixtures; employee-owned mode has separate UAT.
        self.access_mode = patch.dict(frappe.conf, {'employee_owned_hrms_access': 0, 'employee_status_independent': 0})
        self.access_mode.start()
        self.addCleanup(self.access_mode.stop)
        self.old_test = frappe.flags.in_test
        frappe.flags.in_test = True
        self.mail_patch = patch.object(frappe, 'sendmail', wraps=frappe.sendmail)
        self.mail = self.mail_patch.start()
        from sr_hrms.tests.shared.email import outgoing_account
        outgoing_account()
        self.email = 'activation-' + frappe.generate_hash(length=10) + '@example.invalid'
        app = joining.create_invitation(dict(candidate_name='Activation Test', email=self.email,
            joining_date=today(), category='Fresher', template='Standard Joining'))
        doc = frappe.get_doc(joining.APP, app['name'])
        doc.details = json.dumps(dict(first_name='Activation', last_name='Test',date_of_birth='1995-01-01',gender='Male',
            mobile_no='9999999999',address='Synthetic address',emergency_name='Test Contact',
            emergency_relationship='Friend',emergency_phone='9999999998',
            pan_number='ABCDE1234F', aadhaar_number='234567890123'))
        doc.documents = '[]'
        doc.status = 'Approved'
        joining.save(doc, 'Synthetic activation fixture')
        result = joining.convert(doc.name, doc.revision, employee_code='ACT-' + frappe.generate_hash(length=8))
        self.application = doc.name
        self.employee = frappe.get_doc('Employee', result['employee'])
        self.employee.department = frappe.db.get_value('Department', {'company':self.employee.company,'is_group':0}, 'name')
        self.employee.designation = frappe.db.get_value('Designation', {}, 'name')
        self.employee.employment_type = frappe.db.get_value('Employment Type', {}, 'name')
        self.employee.save()
        self.mail.reset_mock()

    def tearDown(self):
        self.mail_patch.stop()
        frappe.db.rollback()
        frappe.clear_cache(user=self.email)
        frappe.flags.in_test = self.old_test
        frappe.set_user('Administrator')

    def activate(self, **kwargs):
        return activation.activate(self.employee.name, self.email, str(self.employee.modified), **kwargs)

    def test_independent_status_preserves_disabled_shared_user_and_sends_no_mail(self):
        with patch.dict(frappe.conf, {'employee_status_independent': 0}):
            user = frappe.get_doc(dict(doctype='User', email=self.email,
                first_name='Shared Account', enabled=0, user_type='System User',
                hro_role='Employee HRO', roles=[dict(role='Employee HRO')],
                send_welcome_email=0)).insert(ignore_permissions=True)
            self.employee.user_id = user.name
            self.employee.custom_sr_login_email = user.name
            self.employee.save()
            before = frappe.get_doc('User', user.name).as_dict()
            frappe.conf.employee_status_independent = 1
            self.mail.reset_mock()
            self.employee.custom_sr_status = 'Active'
            self.employee.save()
            self.employee.reload()
            after = frappe.get_doc('User', user.name).as_dict()
            self.assertEqual(self.employee.custom_sr_status, 'Active')
            self.assertEqual(self.employee.status, 'Active')
            self.assertEqual(before, after)
            self.assertFalse(after['enabled'])
            self.mail.assert_not_called()

    def test_suppressed_transport_does_not_record_invitation(self):
        self.mail.side_effect = lambda *args, **kwargs: None
        with self.assertRaises(frappe.ValidationError):
            self.activate()
        self.employee.reload()
        self.assertFalse(self.employee.custom_sr_login_invited_on)
        self.assertFalse(self.employee.custom_sr_login_invite_queue)
        self.assertFalse(frappe.flags.employee_login_invitation)

    def test_missing_queue_is_not_reported_as_queued(self):
        self.employee.custom_sr_login_invited_on = frappe.utils.now_datetime()
        self.assertEqual(activation.delivery(self.employee)['delivery'], 'Queue missing')

    def test_manual_user_creation_does_not_send_welcome_email(self):
        from frappe.core.doctype.user.user import User
        email = 'manual-' + frappe.generate_hash(length=10) + '@example.invalid'
        with patch.object(User, 'send_welcome_mail_to_user', side_effect=AssertionError('Unexpected welcome email')):
            user = frappe.get_doc(dict(doctype='User', email=email, first_name='Manual Test',
                enabled=1, user_type='System User', hro_role='Employee HRO',
                roles=[dict(role='Employee HRO')], send_welcome_email=1)).insert(ignore_permissions=True)
        self.assertFalse(user.reload().send_welcome_email)
        self.mail.assert_not_called()

    def test_activation_creates_employee_only_login_and_queues_invitation(self):
        with patch.dict(frappe.conf, {'host_name':'https://portal.example.invalid','webserver_port':8021}):
            result = self.activate()
        self.employee.reload()
        self.assertEqual(self.employee.custom_sr_status, 'Active')
        self.assertEqual(self.employee.user_id, self.email)
        user = frappe.get_doc('User', self.email)
        self.assertEqual(user.hro_role, 'Employee HRO')
        self.assertTrue(user.enabled)
        self.assertFalse(user.send_welcome_email)
        self.assertEqual({r.role for r in user.roles}, {'Employee HRO'})
        self.assertEqual(result['delivery'], 'Queued')
        args = self.mail.call_args.kwargs
        self.assertEqual(args['recipients'], [self.email])
        self.assertFalse(args['now'])
        self.assertIn('https://portal.example.invalid/update-password?key=', args['message'])
        self.assertNotIn(':8021', args['message'])
        key = parse_qs(urlsplit(args['message'].split('href="')[1].split('"')[0]).query)['key'][0]
        self.assertNotEqual(user.reset_password_key, key)
        previous_key = user.reset_password_key
        count = self.mail.call_count
        again = self.activate()
        self.assertEqual(again['delivery'], 'Queued')
        self.assertEqual(self.mail.call_count, count)
        self.assertEqual(frappe.db.get_value('User',self.email,'reset_password_key'),previous_key)

    def test_incomplete_profile_does_not_create_user(self):
        self.assertEqual(activation.status(self.employee.name)['delivery'], 'Not Sent')
        self.employee.department = None
        self.employee.save()
        with self.assertRaises(frappe.MandatoryError): self.activate()
        self.assertFalse(frappe.db.exists('User', self.email))
        self.employee.reload()
        self.assertEqual(self.employee.custom_sr_status,'Pending Onboarding')

    def test_missing_joining_evidence_blocks_activation(self):
        frappe.db.set_value(joining.APP,self.application,'documents',json.dumps([dict(required=1,label='Physical photos',status='Missing')]))
        with self.assertRaises(frappe.ValidationError): self.activate()
        self.assertFalse(frappe.db.exists('User',self.email))

    def test_future_joining_date_and_stale_form_block(self):
        with self.assertRaises(frappe.ValidationError):
            activation.activate(self.employee.name,self.email,'2000-01-01')
        self.employee.date_of_joining=add_days(today(),1);self.employee.save()
        with self.assertRaises(frappe.ValidationError): self.activate()
        self.mail.assert_not_called()

    def test_employee_role_cannot_activate(self):
        frappe.set_user('Guest')
        with self.assertRaises(frappe.PermissionError): self.activate()
        self.mail.assert_not_called()

    def test_queue_failure_rolls_back_activation_and_user(self):
        self.mail.side_effect=RuntimeError('Synthetic mail queue failure')
        with self.assertRaises(RuntimeError): self.activate()
        self.employee.reload()
        self.assertEqual(self.employee.custom_sr_status,'Pending Onboarding')
        self.assertFalse(self.employee.user_id)
        self.assertFalse(frappe.db.exists('User',self.email))

    def test_resend_rotates_token_and_is_throttled(self):
        self.activate();self.employee.reload()
        with self.assertRaises(frappe.ValidationError): self.activate(resend=1)
        old = frappe.db.get_value('User',self.email,'reset_password_key')
        frappe.db.set_value('Employee',self.employee.name,'custom_sr_login_invited_on','2000-01-01')
        self.employee.reload();self.activate(resend=1)
        self.assertNotEqual(frappe.db.get_value('User',self.email,'reset_password_key'),old)

    def test_privileged_existing_account_cannot_be_linked(self):
        email = 'privileged-' + frappe.generate_hash(length=10) + '@example.invalid'
        frappe.get_doc(dict(doctype='User', email=email, first_name='Privileged Test',
            enabled=1, user_type='System User', hro_role='Admin HRO',
            roles=[dict(role='Admin HRO')], send_welcome_email=0)).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            activation.activate(self.employee.name,email,str(self.employee.modified))
        self.mail.assert_not_called()

    def test_hr_can_activate_without_admin_privileges(self):
        hr=frappe.get_doc(dict(doctype='User',email='activation-hr-'+frappe.generate_hash(length=8)+'@example.invalid',
            first_name='Synthetic HR',user_type='System User',enabled=1,hro_role='HR HRO',
            roles=[dict(role='HR HRO')],send_welcome_email=0)).insert(ignore_permissions=True)
        frappe.set_user(hr.name)
        self.activate()
        self.employee.reload()
        self.assertEqual(self.employee.user_id,self.email)
        self.assertEqual(self.employee.custom_sr_status,'Active')

    def test_existing_employee_user_is_reused_and_receives_reset_link(self):
        from sr_hrms.single_company import _employee_onboarding_user
        user=frappe.get_doc(dict(doctype='User',email=self.email,first_name='Existing Employee',enabled=1,
            hro_role='Employee HRO',roles=[dict(role='Employee HRO')],user_type='System User',send_welcome_email=0))
        flag=_employee_onboarding_user.set(user)
        try:user.insert(ignore_permissions=True)
        finally:_employee_onboarding_user.reset(flag)
        user.db_set('last_login','2026-01-01 10:00:00')
        self.activate()
        self.assertEqual(frappe.db.count('User',{'name':self.email}),1)
        self.assertIn('/update-password?key=',self.mail.call_args.kwargs['message'])

    def test_disabled_existing_user_remains_disabled(self):
        user=frappe.get_doc(dict(doctype='User',email=self.email,first_name='Disabled Employee',enabled=0,
            hro_role='Employee HRO',roles=[dict(role='Employee HRO')],user_type='System User',send_welcome_email=0)).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):self.activate()
        self.assertFalse(frappe.db.get_value('User',user.name,'enabled'))

    def test_normal_active_save_invites_once_and_explicit_activate_is_idempotent(self):
        self.employee.custom_sr_login_email = self.email
        self.employee.custom_sr_status = 'Active'
        self.employee.save()
        self.mail.assert_called_once()
        self.assertIn('/update-password?key=', self.mail.call_args.kwargs['message'])
        self.assertEqual(self.mail.call_args.kwargs['recipients'], [self.email])
        self.employee.reload().save()
        self.activate()
        self.mail.assert_called_once()

    def test_existing_active_record_is_not_backfilled_on_save(self):
        self.employee.custom_sr_login_email = self.email
        self.employee.custom_sr_status = 'Active'
        self.employee.flags.skip_activation_invitation = True
        self.employee.save()
        self.employee.flags.skip_activation_invitation = False
        self.employee.reload().save()
        self.mail.assert_not_called()

    def test_migration_does_not_send_activation_invitation(self):
        self.employee.custom_sr_login_email = self.email
        self.employee.custom_sr_status = 'Active'
        with patch.dict(frappe.flags, {'in_migrate': True}):
            self.employee.save()
        self.mail.assert_not_called()

    def test_auto_queue_failure_rolls_back_with_request_transaction(self):
        frappe.db.savepoint('automatic_activation_request')
        self.employee.custom_sr_login_email = self.email
        self.employee.custom_sr_status = 'Active'
        self.mail.side_effect = RuntimeError('Synthetic queue failure')
        with self.assertRaises(RuntimeError):
            self.employee.save()
        # Frappe rolls back failed HTTP saves; emulate that boundary here.
        frappe.db.rollback(save_point='automatic_activation_request')
        self.employee.reload()
        self.assertEqual(self.employee.custom_sr_status, 'Pending Onboarding')
        self.assertFalse(self.employee.user_id)
        self.assertFalse(frappe.db.exists('User', self.email))

    def test_enabling_active_employee_login_invites_only_once(self):
        self.employee.custom_sr_login_email = self.email
        self.employee.custom_sr_status = 'Active'
        self.employee.flags.skip_activation_invitation = True
        self.employee.save()
        user = frappe.get_doc('User', self.email)
        user.enabled = 0
        user.save(ignore_permissions=True)
        self.mail.assert_not_called()
        user.enabled = 1
        user.save(ignore_permissions=True)
        self.mail.assert_called_once()
        self.assertTrue(self.employee.reload().custom_sr_login_invited_on)
        user.enabled = 0
        user.save(ignore_permissions=True)
        user.enabled = 1
        user.save(ignore_permissions=True)
        self.mail.assert_called_once()

    def test_enabled_login_waits_for_employee_activation(self):
        self.employee.custom_sr_login_email = self.email
        self.employee.save()
        user = frappe.get_doc('User', self.employee.user_id)
        user.enabled = 1
        user.save(ignore_permissions=True)
        self.mail.assert_not_called()
        self.employee.reload()
        self.employee.custom_sr_status = 'Active'
        self.employee.save()
        self.mail.assert_called_once()

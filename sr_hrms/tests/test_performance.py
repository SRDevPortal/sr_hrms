import json
import unittest
from unittest.mock import patch

import frappe
from frappe.utils import today, add_days
from sr_hrms.services import performance as p
from sr_hrms.tests.test_employee_activation import ActivationTests
from sr_hrms.single_company import _employee_onboarding_user


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=ActivationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        frappe.db.set_single_value('Performance Settings','email_notifications',0)
        frappe.db.set_single_value('Performance Settings','reminders',1)
        self.employee=self.fixture.employee
        self.user=self.make_user('Employee HRO')
        self.other=self.make_user('Employee HRO')
        self.hr=self.make_user('HR HRO')
        self.employee.db_set('user_id',self.user)

    def make_user(self,role):
        doc=frappe.get_doc(dict(doctype='User',email='pip-'+frappe.generate_hash(length=10)+'@example.invalid',
            first_name='Synthetic PIP',enabled=1,user_type='System User',hro_role=role,
            roles=[dict(role=role)],send_welcome_email=0))
        flag=_employee_onboarding_user.set(doc)
        try:doc.insert(ignore_permissions=True)
        finally:_employee_onboarding_user.reset(flag)
        return doc.name

    def warning(self,**changes):
        values=dict(employee=self.employee.name,kind='Warning',title='Synthetic warning',reason='Repeated missed deadlines',
            internal_notes='PRIVATE HR NOTE',level='Written warning',category='Performance',incident_date=today())
        values.update(changes)
        return p.save_draft(values)

    def plan(self,**changes):
        values=dict(employee=self.employee.name,kind='PIP',title='Synthetic plan',reason='Improve delivery',internal_notes='PRIVATE HR NOTE',
            manager=self.hr,start_date=today(),end_date=add_days(today(),30),next_review=add_days(today(),7),
            support='Weekly coaching',goals=[dict(goal='On-time completion',target='95% completed on deadline')])
        values.update(changes)
        return p.save_draft(values)

    def act(self,c,action,**values):
        return p.act(c['name'],c['revision'],action,values)

    def active(self):
        return self.act(self.act(self.plan(),'submit'),'approve')

    def review(self,c,status='Achieved'):
        return self.act(c,'review',note='Documented progress',review_date=today(),progress=[dict(id='1',status=status,evidence='Completed 20 of 20 tasks')])

    def test_warning_employee_acknowledgement_response_and_close(self):
        c=self.warning()
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):p.get(c['name'])
        frappe.set_user('Administrator');c=self.act(c,'issue')
        frappe.set_user(self.user);visible=p.get(c['name'])
        self.assertNotIn('PRIVATE HR NOTE',json.dumps(visible))
        self.assertFalse(frappe.has_permission(p.CASE,'read',doc=frappe.get_doc(p.CASE,c['name'])))
        c=self.act(c,'acknowledge');self.assertEqual(c['status'],'Acknowledged')
        c=self.act(c,'respond',note='I disagree with this assessment.')
        with self.assertRaises(frappe.PermissionError):self.act(c,'close',note='Cannot close own warning')
        frappe.set_user('Administrator');c=self.act(c,'close',note='Improvement verified')
        self.assertEqual(c['status'],'Closed')
        self.assertEqual(c['details']['responses'][0]['note'],'I disagree with this assessment.')

    def test_pip_approval_review_completion_does_not_change_employee(self):
        before=self.employee.status;c=self.active()
        with self.assertRaises(frappe.ValidationError):self.act(c,'complete',note='No review yet')
        c=self.review(c,'In progress')
        with self.assertRaises(frappe.ValidationError):self.act(c,'complete',note='Not achieved')
        c=self.review(c);c=self.act(c,'complete',note='All agreed targets met')
        self.assertEqual(c['status'],'Completed');self.employee.reload();self.assertEqual(self.employee.status,before)

    def test_extension_reason_dates_and_acknowledgement(self):
        c=self.active();frappe.set_user(self.user);c=self.act(c,'acknowledge');frappe.set_user('Administrator')
        with self.assertRaises(frappe.ValidationError):self.act(c,'extend',note='',end_date=add_days(today(),40),next_review=add_days(today(),10))
        c=self.act(c,'extend',note='Allow more observation',end_date=add_days(today(),40),next_review=add_days(today(),10))
        self.assertNotIn('acknowledged_on',c['details'])
        self.assertEqual(c['status'],'Active')

    def test_permissions_other_employee_guest_and_manager(self):
        c=self.active()
        for user in (self.other,'Guest'):
            frappe.set_user(user)
            with self.assertRaises(frappe.PermissionError):p.get(c['name'])
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):self.review(c)
        with self.assertRaises(frappe.PermissionError):self.act(c,'note',note='Forbidden')
        self.assertTrue(any(x['name']==c['name'] for x in p.overview()['rows']))

    def test_stale_actions_and_direct_write_blocked(self):
        c=self.warning();self.act(c,'issue')
        with self.assertRaises(frappe.ValidationError):self.act(c,'issue')
        doc=frappe.get_doc(p.CASE,c['name']);doc.title='Tampered'
        with self.assertRaises(frappe.PermissionError):doc.save(ignore_permissions=True)
        with self.assertRaises(frappe.PermissionError):frappe.delete_doc(p.CASE,c['name'],ignore_permissions=True)

    def test_assigned_non_hr_reviewer_can_review_but_not_close(self):
        c=self.active();doc=frappe.get_doc(p.CASE,c['name']);doc.manager=self.other
        p.persist(doc,p.payload(doc),'Synthetic reviewer assignment')
        frappe.set_user(self.other);c=p.get(c['name'])
        self.assertEqual(c['role'],'manager')
        self.assertNotIn('PRIVATE HR NOTE',json.dumps(c,default=str))
        c=self.review(c)
        with self.assertRaises(frappe.PermissionError):self.act(c,'complete',note='Not HR')

    def test_review_requires_all_goals_and_valid_schedule(self):
        c=self.active()
        with self.assertRaises(frappe.ValidationError):self.act(c,'review',note='Missing goals',review_date=today(),progress=[])
        with self.assertRaises(frappe.ValidationError):self.act(c,'review',note='Future',review_date=add_days(today(),1),progress=[dict(id='1',status='Achieved',evidence='Evidence')])
        with self.assertRaises(frappe.ValidationError):self.act(c,'review',note='Invalid next review',review_date=today(),next_review=add_days(today(),40),progress=[dict(id='1',status='Achieved',evidence='Evidence')])

    def test_invalid_plan_dates_goals_and_self_review(self):
        for changes in (dict(end_date=add_days(today(),-1)),dict(goals=[]),dict(next_review=add_days(today(),40)),dict(manager=self.user)):
            with self.assertRaises(frappe.ValidationError):self.plan(**changes)

    def test_duplicate_active_plan_and_warning_link(self):
        self.active();c=self.act(self.plan(),'submit')
        with self.assertRaises(frappe.ValidationError):self.act(c,'approve')
        warning=self.warning()
        with self.assertRaises(frappe.ValidationError):self.plan(warning=warning['name'])

    def test_cancellation_withdrawal_and_terminal_state(self):
        c=self.act(self.warning(),'issue');c=self.act(c,'withdraw',note='Issued in error')
        with self.assertRaises(frappe.ValidationError):self.act(c,'issue')
        c=self.act(self.plan(),'cancel',note='Plan no longer needed');self.assertEqual(c['status'],'Cancelled')
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):p.get(c['name'])

    def test_not_met_is_not_employee_exit(self):
        c=self.review(self.active(),'Not met');c=self.act(c,'not_met',note='Targets not achieved; HR to assess next steps')
        self.assertEqual(c['status'],'Not Met');self.employee.reload();self.assertNotEqual(self.employee.status,'Left')

    def test_internal_notes_not_visible_to_employee(self):
        c=self.act(self.warning(),'issue');c=self.act(c,'note',note='CONFIDENTIAL NOTE')
        frappe.set_user(self.user);self.assertNotIn('CONFIDENTIAL NOTE',json.dumps(p.get(c['name'])))

    def test_foreign_company_record_denied(self):
        c=self.warning();doc=frappe.get_doc(p.CASE,c['name']);doc.company='Other Company'
        with self.assertRaises(frappe.PermissionError):p.access(doc)
        self.assertFalse(p.permitted(doc))

    def test_supporting_document_scope_and_scanner_failure(self):
        c=self.warning()
        with patch('sr_hrms.services.joining.scan_content',side_effect=frappe.ValidationError('Scanner unavailable')):
            with self.assertRaises(frappe.ValidationError):p.upload(c['name'],c['revision'],'test.pdf','JVBERi0x')
        self.assertFalse(p.get(c['name'])['details'].get('files'))
        with self.assertRaises(frappe.PermissionError):p.download(c['name'],'foreign-file')

    def test_reminder_deduplicates_without_email(self):
        c=self.active();doc=frappe.get_doc(p.CASE,c['name']);data=p.payload(doc);data['next_review']=today();p.persist(doc,data,'Fixture')
        with patch.object(p,'notify') as notify:
            p.reminders();p.reminders();self.assertEqual(notify.call_count,1)
        self.fixture.mail.assert_not_called()

    def test_alerts_stay_in_app_even_with_email_notifications_enabled(self):
        with patch('frappe.desk.doctype.notification_log.notification_log.is_email_notifications_enabled_for_type',return_value=True):
            c=self.act(self.warning(),'issue')
        self.fixture.mail.assert_not_called()
        self.assertTrue(frappe.db.exists('Notification Log',{'document_type':p.CASE,'document_name':c['name'],'for_user':self.user}))

    def test_private_evidence_download_checks_record_scope(self):
        c=self.warning()
        with patch('sr_hrms.services.joining.scan_content'):
            c=p.upload(c['name'],c['revision'],'evidence.pdf','JVBERi0xLjQKJUVPRg==')
        item=c['details']['files'][0];self.assertNotIn('file',item)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):p.download(c['name'],item['id'])
        frappe.set_user('Administrator');c=self.act(c,'issue')
        frappe.set_user(self.user);p.download(c['name'],item['id'])
        content=frappe.local.response.filecontent
        self.assertTrue(content.startswith(b'%PDF-') if isinstance(content,bytes) else content.startswith('%PDF-'))
        frappe.set_user(self.other)
        with self.assertRaises(frappe.PermissionError):p.download(c['name'],item['id'])

    def test_event_email_recipients_privacy_and_duplicate_protection(self):
        frappe.db.set_single_value('Performance Settings','email_notifications',1)
        c=self.warning()
        self.fixture.mail.reset_mock()
        with patch.dict(frappe.conf,{'host_name':'https://portal.example.invalid'}):
            issued=self.act(c,'issue')
        args=self.fixture.mail.call_args.kwargs
        self.assertEqual(args['recipients'],[self.user])
        self.assertFalse(args['now'])
        self.assertIn('https://portal.example.invalid/login?redirect-to=',args['message'])
        self.assertNotIn('PRIVATE HR NOTE',args['message'])
        self.assertNotIn('Repeated missed deadlines',args['message'])
        self.assertNotIn('attachments',args)
        with self.assertRaises(frappe.ValidationError):self.act(c,'issue')
        self.assertEqual(self.fixture.mail.call_count,1)
        self.assertEqual(issued['details']['last_email']['status'],'Queued / pending delivery')
        c=self.act(self.plan(),'submit');self.fixture.mail.reset_mock()
        self.act(c,'approve')
        recipients={c.kwargs['recipients'][0] for c in self.fixture.mail.call_args_list}
        self.assertEqual(recipients,{self.user,self.hr})

    def test_email_reminder_once_per_day_only_to_reviewer(self):
        c=self.active();doc=frappe.get_doc(p.CASE,c['name']);data=p.payload(doc);data['next_review']=today();p.persist(doc,data,'Fixture')
        frappe.db.set_single_value('Performance Settings','email_notifications',1)
        self.fixture.mail.reset_mock();p.reminders();p.reminders()
        self.assertEqual(self.fixture.mail.call_count,1)
        self.assertEqual(self.fixture.mail.call_args.kwargs['recipients'],[self.hr])

    def test_cancelled_draft_and_internal_notes_never_email(self):
        frappe.db.set_single_value('Performance Settings','email_notifications',1)
        c=self.plan();self.act(c,'cancel',note='PRIVATE cancellation')
        c=self.warning();self.act(c,'note',note='PRIVATE note')
        self.fixture.mail.assert_not_called()

    def test_queue_error_does_not_persist_issued_status(self):
        frappe.db.set_single_value('Performance Settings','email_notifications',1)
        c=self.warning();self.fixture.mail.side_effect=RuntimeError('Queue unavailable')
        with self.assertRaises(RuntimeError):self.act(c,'issue')
        self.assertEqual(p.get(c['name'])['status'],'Draft')

    def test_suppressed_email_does_not_issue_warning(self):
        frappe.db.set_single_value('Performance Settings','email_notifications',1)
        case=self.warning()
        self.fixture.mail.side_effect=lambda *args, **kwargs: None
        with self.assertRaises(frappe.ValidationError): self.act(case,'issue')
        self.assertEqual(p.get(case['name'])['status'],'Draft')
        self.assertFalse(frappe.flags.performance_notification)

    def test_external_reminder_schedule_status(self):
        with patch.dict(frappe.conf, {'pause_scheduler': 1, 'performance_reminder_external_scheduler': 0}):
            self.assertTrue(p.overview()['settings']['scheduler_paused'])
        with patch.dict(frappe.conf, {'pause_scheduler': 1, 'performance_reminder_external_scheduler': 1}):
            self.assertFalse(p.overview()['settings']['scheduler_paused'])

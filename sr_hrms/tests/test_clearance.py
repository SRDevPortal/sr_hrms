import unittest
from unittest.mock import patch
import frappe
from frappe.utils import today
from sr_hrms.services import clearance as c
from sr_hrms.services import assets
from sr_hrms.tests.test_assets import AssetTests


class ClearanceTests(unittest.TestCase):
    def setUp(self):
        dates=patch('sr_hrms.services.people_notifications.notify_employee_dates')
        dates.start();self.addCleanup(dates.stop)
        self.fixture=AssetTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.employee=self.fixture.employee;self.user=self.fixture.user
        self.reviewer_fixture=AssetTests();self.reviewer_fixture.setUp();self.addCleanup(self.reviewer_fixture.doCleanups)
        self.hr=self.reviewer_fixture.user;self.other=self.fixture.fixture.other
        cfg=dict(c.DEFAULTS,four_authority=0,email_notifications=0,departments=[dict(department='IT',kind='Assets',mandatory=1,approver=self.hr,checklist='Equipment returned'),
            dict(department='Finance',kind='Finance',mandatory=1,approver='Administrator',checklist='Dues checked')])
        c.save_settings(cfg,c.settings()['revision'])

    def create(self):return c.create(self.employee.name,today(),'Synthetic exit')
    def act(self,doc,action,task=None,**v):
        return c.act(doc['name'],doc['revision'],action,task,dict(note='Synthetic evidence',**v))
    def cleared(self):
        doc=self.create();frappe.set_user(self.hr)
        doc=self.act(doc,'clear','0',checks=['Equipment returned'])
        frappe.set_user('Administrator');return self.act(doc,'clear','1',checks=['Dues checked'])

    def test_native_exit_finalization_reopen_and_new_asset_gate(self):
        doc=self.cleared();self.assertEqual(doc['status'],'Ready for HR review')
        doc=self.act(doc,'finalize');self.assertEqual(doc['status'],'Completed')
        self.assertEqual(frappe.db.get_value('Employee Separation',doc['separation'],'status'),'Cleared')
        with self.assertRaises(frappe.ValidationError):self.fixture.assign()
        doc=self.act(doc,'reopen','0');self.assertEqual(doc['status'],'In progress')
        self.fixture.assign()
        self.assertEqual(frappe.db.get_value('Employee Separation',doc['separation'],'status'),'Clearance In Progress')

    def test_permissions_privacy_and_employee_response(self):
        doc=self.create()
        doc=self.act(doc,'request','1')
        frappe.set_user(self.hr);visible=c.get(doc['name'])
        self.assertNotIn('remarks',visible['tasks'][1])
        with self.assertRaises(frappe.PermissionError):self.act(doc,'clear','1',checks=['Dues checked'])
        frappe.set_user(self.user);doc=c.get(doc['name'])
        with self.assertRaises(frappe.PermissionError):self.act(doc,'clear','0',checks=['Equipment returned'])
        doc=self.act(doc,'respond','1');self.assertEqual(doc['tasks'][1]['status'],'In review')
        frappe.set_user(self.other)
        with self.assertRaises(frappe.PermissionError):c.get(doc['name'])
        self.assertEqual(c.overview()['cases'],[])

    def test_live_assets_and_missing_accessories_block_clearance(self):
        asset=self.fixture.assign();doc=self.create();frappe.set_user(self.hr)
        with self.assertRaises(frappe.ValidationError):self.act(doc,'clear','0',checks=['Equipment returned'])
        frappe.set_user('Administrator')
        self.fixture.act(asset,'return',return_date=today(),condition='Good',location='Store',missing_accessories='Charger',note='Missing')
        frappe.set_user(self.hr)
        with self.assertRaises(frappe.ValidationError):self.act(doc,'clear','0',checks=['Equipment returned'])

    def test_new_asset_after_department_approval_blocks_final_review(self):
        doc=self.cleared();self.fixture.assign()
        with self.assertRaises(frappe.ValidationError):self.act(doc,'finalize')

    def test_duplicate_stale_revision_and_snapshot(self):
        doc=self.create()
        with self.assertRaises(frappe.ValidationError):self.create()
        cfg=c.settings();cfg['departments'][0]['checklist']='Different checklist'
        c.save_settings(cfg,cfg['revision'])
        self.assertEqual(c.get(doc['name'])['tasks'][0]['checklist'],'Equipment returned')
        updated=self.act(doc,'replace','0',approver='Administrator')
        with self.assertRaises(frappe.ValidationError):self.act(doc,'replace','0',approver='Administrator')
        with self.assertRaises(frappe.ValidationError):c.act(updated['name'],None,'finalize',values={'note':'Missing revision'})

    def test_native_bypass_and_self_approval_blocked(self):
        doc=self.create()
        sep=frappe.get_doc('Employee Separation',doc['separation'])
        for task in sep.clearance_tasks:task.completed=1
        with self.assertRaises(frappe.ValidationError):sep.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):self.act(doc,'replace','0',approver=self.user)
        record=frappe.get_doc(c.CASE,doc['name']);record.status='Completed'
        with self.assertRaises(frappe.PermissionError):record.save(ignore_permissions=True)

    def test_replacement_revokes_access_and_reopening_requires_reapproval(self):
        doc=self.create();doc=self.act(doc,'replace','0',approver='Administrator')
        frappe.set_user(self.hr)
        with self.assertRaises(frappe.PermissionError):self.act(doc,'clear','0',checks=['Equipment returned'])
        frappe.set_user('Administrator');doc=self.act(doc,'clear','0',checks=['Equipment returned'])
        frappe.set_user('Administrator');doc=self.act(doc,'reopen','0')
        self.assertEqual(doc['tasks'][0]['checks'],[])

    def test_evidence_unauthorized_and_scan_failure(self):
        doc=self.create();frappe.set_user(self.other)
        with self.assertRaises(frappe.PermissionError):c.upload(doc['name'],doc['revision'],'1','x.pdf','YQ==')
        frappe.set_user(self.hr)
        with self.assertRaises(frappe.PermissionError):c.upload(doc['name'],doc['revision'],'1','x.pdf','YQ==')
        with patch('sr_hrms.services.joining.scan_content',side_effect=frappe.ValidationError('Scanner unavailable')):
            with self.assertRaises(frappe.ValidationError):c.upload(doc['name'],doc['revision'],'0','x.pdf','YQ==')
        self.assertEqual(c.get(doc['name'])['tasks'][0]['files'],[])

    def test_notifications_failure_and_daily_reminder_deduplication(self):
        cfg=c.settings();cfg['email_notifications']=1;c.save_settings(cfg,cfg['revision'])
        with patch.object(frappe,'sendmail',side_effect=RuntimeError('Synthetic SMTP outage')):
            doc=self.create()
        self.assertEqual(doc['status'],'In progress')
        self.assertTrue(any('failed' in r['status'] for r in doc['delivery']))
        raw=frappe.get_doc(c.CASE,doc['name']);d=c.data(raw)
        for t in d['tasks']:t['due_date']=today()
        c.persist(raw,d,'Synthetic due date')
        with patch.object(c,'notify') as notify:
            c.reminders();c.reminders();self.assertEqual(notify.call_count,1)

    def test_cancel_restores_employee_date_and_off_means_no_email(self):
        from sr_hrms.services import employee_gateway
        before=employee_gateway.get_doc('Employee HRO',self.employee.name).last_working_date
        with patch.object(frappe,'sendmail') as mail:
            doc=self.create();mail.assert_not_called()
        self.act(doc,'cancel')
        self.assertEqual(employee_gateway.get_doc('Employee HRO',self.employee.name).last_working_date,before)
        self.assertEqual(frappe.db.get_value('Employee Separation',doc['separation'],'status'),'Cancelled')


class ExitApprovalTests(ClearanceTests):
    def configure_four(self, count=4):
        self.authorities=[self.fixture.fixture.make_user('HR HRO') for _ in range(count)]
        cfg=dict(c.DEFAULTS,final_reviewer='Administrator',settlement_approver=self.authorities[-1],
            letter_signatory='Synthetic HR',letter_designation='HR Manager',letter_after='Clearance',
            letter_wording='{{employee_name}} is relieved from {{company}} effective {{last_working_date}}.',
            departments=[dict(department='Authority '+str(i),kind='Assets' if i==1 else 'Finance' if i==3 else 'General',
                mandatory=1,approver=u,checklist='Handover checked') for i,u in enumerate(self.authorities)])
        c.save_settings(cfg,c.settings()['revision'])
        return cfg

    def check_configurable_authorities(self, count):
        self.configure_four(count)
        with patch.object(frappe,'sendmail') as mail:
            doc=self.create()
            self.assertEqual(len(doc['tasks']),count)
            mail.assert_not_called()
            # Changing settings must not rewrite an existing case's approvals.
            original=list(self.authorities)
            self.configure_four(3)
            self.authorities=original
            self.assertEqual(len(c.get(doc['name'])['tasks']),count)
            frappe.set_user(self.user)
            doc=self.act(doc,'handover')
            self.assertEqual(mail.call_count,count)
            self.assertEqual({call.kwargs['recipients'][0] for call in mail.call_args_list},set(original))
            mail.reset_mock()
            for i,user in enumerate(original):
                frappe.set_user('Administrator')
                with self.assertRaises(frappe.ValidationError):
                    self.act(doc,'finalize',formalities=[True]*4)
                frappe.set_user(user)
                doc=self.act(doc,'clear',str(i),checks=['Handover checked'])
                if i<count-1:
                    mail.assert_not_called()
                    self.assertNotEqual(doc['status'],'Ready for HR review')
            self.assertEqual(doc['status'],'Ready for HR review')
            self.assertEqual(sum(call.kwargs['recipients']==[self.user] for call in mail.call_args_list),1)
            frappe.set_user('Administrator')
            doc=self.act(doc,'finalize',formalities=[True]*4)
            self.assertEqual(doc['status'],'Completed')

    def test_two_authorities_then_hr(self):
        self.check_configurable_authorities(2)

    def test_five_authorities_then_hr(self):
        self.check_configurable_authorities(5)

    def test_configurable_authority_validation(self):
        cfg=self.configure_four(2)
        for rows in ([],cfg['departments']*11):
            with self.assertRaises(frappe.ValidationError):
                c.save_settings(dict(cfg,departments=rows),c.settings()['revision'])
        cfg['departments'][0]['mandatory']=0
        with self.assertRaises(frappe.ValidationError):
            c.save_settings(cfg,c.settings()['revision'])
        cfg['departments'][0]['mandatory']=1
        cfg['departments'][1]['approver']=cfg['departments'][0]['approver']
        with self.assertRaises(frappe.ValidationError):
            c.save_settings(cfg,c.settings()['revision'])

    def test_four_emails_final_hr_and_letter(self):
        from sr_hrms.services import exit_completion as e
        from frappe.utils import add_days
        self.configure_four()
        with patch.object(frappe,'sendmail') as mail:
            doc=self.create();mail.assert_not_called()
            frappe.set_user(self.authorities[0])
            with self.assertRaises(frappe.ValidationError):self.act(doc,'clear','0',checks=['Handover checked'])
            frappe.set_user(self.user)
            doc=self.act(doc,'handover')
            self.assertEqual(mail.call_count,4)
            self.assertEqual({call.kwargs['recipients'][0] for call in mail.call_args_list},set(self.authorities))
            self.assertTrue(all('%3Fcase%3D'+doc['name'] in call.kwargs['message'] for call in mail.call_args_list))
            mail.reset_mock()
            frappe.set_user(self.authorities[0])
            doc=self.act(doc,'review','0');mail.assert_not_called()
            for i,user in enumerate(self.authorities):
                frappe.set_user(user);doc=self.act(doc,'clear',str(i),checks=['Handover checked'])
                if i<3:mail.assert_not_called()
            self.assertEqual(mail.call_count,2)
            employee_mails=[call for call in mail.call_args_list if call.kwargs['recipients']==[self.user]]
            self.assertEqual(len(employee_mails),1)
            self.assertIn('final HR review pending',employee_mails[0].kwargs['subject'])
            self.assertEqual(doc['status'],'Ready for HR review')
            with self.assertRaises(frappe.PermissionError):self.act(doc,'finalize',formalities=[True]*4)
            frappe.set_user('Administrator')
            with self.assertRaises(frappe.ValidationError):self.act(doc,'finalize')
            doc=self.act(doc,'finalize',formalities=[True]*4)
            doc=e.act(doc['name'],doc['revision'],'save_letter',dict(note='Approved draft',letter_wording='{{employee_name}} relieved on {{last_working_date}}.',letter_signatory='Synthetic HR',letter_designation='HR Manager'))
            with patch.object(e,'today',return_value=add_days(today(),1)):
                with self.assertRaises(frappe.ValidationError):e.act(doc['name'],doc['revision'],'issue_letter',dict(note='Test',signature='Wrong',consent=1))
                doc=e.act(doc['name'],doc['revision'],'issue_letter',dict(note='Reviewed',signature='Synthetic HR',consent=1))
            self.assertEqual(doc['exit_completion']['letter_status'],'Issued')
            with self.assertRaises(frappe.ValidationError):self.act(doc,'reopen','0')
            frappe.set_user(self.user);e.letter(doc['name'])
            self.assertIn('SHA-256',frappe.local.response['filecontent'])
            frappe.set_user(self.authorities[0])
            # HR authorities may read preview but cannot issue on behalf of final HR.
            with self.assertRaises(frappe.PermissionError):e.act(doc['name'],doc['revision'],'issue_letter',dict(note='Test',signature='Synthetic HR',consent=1))
            frappe.set_user('Administrator');doc=e.act(doc['name'],doc['revision'],'revoke_letter',dict(note='Correction required'))
            self.assertEqual(doc['exit_completion']['letter_status'],'Revoked')

    def test_duplicate_authorities_and_self_reviewer_rejected(self):
        cfg=self.configure_four();cfg['departments'][1]['approver']=cfg['departments'][0]['approver']
        with self.assertRaises(frappe.ValidationError):c.save_settings(cfg,c.settings()['revision'])
        cfg=self.configure_four();cfg['final_reviewer']=self.authorities[0]
        with self.assertRaises(frappe.ValidationError):c.save_settings(cfg,c.settings()['revision'])

    def test_payment_stage_letter_and_settlement_guards(self):
        from sr_hrms.services import exit_completion as e
        doc=self.cleared();doc=self.act(doc,'finalize')
        with self.assertRaises(frappe.ValidationError):e.act(doc['name'],doc['revision'],'issue_letter',dict(note='Test',signature='Synthetic HR',consent=1))
        # Administrator may approve, but a settlement must first be prepared.
        with self.assertRaisesRegex(frappe.ValidationError, 'Prepare the settlement'):
            e.act(doc['name'],doc['revision'],'approve_settlement',dict(note='Test'))
        frappe.set_user(self.hr)
        with self.assertRaises(frappe.PermissionError):
            e.act(doc['name'],doc['revision'],'approve_settlement',dict(note='Test'))
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):e.act(doc['name'],doc['revision'],'save_settlement',dict(note='Test'))

    def test_reviewer_routing_and_letter_configuration(self):
        from sr_hrms.services import exit_completion as e
        self.configure_four()
        with patch.object(frappe,'sendmail'):
            doc=self.create()
            with self.assertRaises(frappe.ValidationError):self.act(doc,'routing',final_reviewer=self.authorities[0],settlement_approver=self.authorities[3])
            replacement=self.fixture.fixture.make_user('HR HRO')
            doc=self.act(doc,'routing',final_reviewer=replacement,settlement_approver=self.authorities[3])
            self.assertEqual(doc['final_reviewer'],replacement)
            with self.assertRaises(frappe.ValidationError):e.act(doc['name'],None,'save_letter',dict(note='test'))
            # Letter and settlement actions are blocked before final HR clearance.
            with self.assertRaises(frappe.ValidationError):e.act(doc['name'],doc['revision'],'save_letter',dict(note='test'))

    def test_email_snapshot_and_global_optout(self):
        cfg=self.configure_four()
        with patch.object(frappe,'sendmail') as mail:
            result=self.create();doc=frappe.get_doc(c.CASE,result['name']);d=c.data(doc)
            d['settings_snapshot']['email_notifications']=0
            c.notify(doc,d,[self.authorities[0]],'Synthetic opt-out check');mail.assert_not_called()
            d['settings_snapshot']['email_notifications']=1
            cfg['email_notifications']=0;c.save_settings(cfg,c.settings()['revision'])
            c.notify(doc,d,[self.authorities[0]],'Synthetic global opt-out check');mail.assert_not_called()

    def test_create_accepts_case_reviewers_without_changing_defaults(self):
        cfg=c.settings()
        cfg.update(four_authority=1,final_reviewer='',settlement_approver='',departments=[cfg['departments'][0]])
        c.save_settings(cfg,cfg['revision'])
        result=c.create(self.employee.name,today(),'Synthetic exit',final_reviewer='Administrator',settlement_approver='Administrator')
        snapshot=c.data(frappe.get_doc(c.CASE,result['name']))['settings_snapshot']
        self.assertEqual(snapshot['final_reviewer'],'Administrator')
        self.assertEqual(snapshot['settlement_approver'],'Administrator')
        self.assertEqual(c.settings()['final_reviewer'],'')

    def test_missing_approver_message_names_the_field(self):
        with self.assertRaisesRegex(frappe.ValidationError,'Final HR reviewer'):
            c.valid_approver('', 'Final HR reviewer')

    def test_direct_hr_clearance_and_late_added_approver(self):
        doc=c.create(self.employee.name,today(),'Synthetic direct exit',direct_hr=1)
        self.assertFalse(doc['four_authority'])
        self.assertEqual(len(doc['tasks']),1)
        self.assertEqual(doc['tasks'][0]['approver'],'Administrator')
        doc=self.act(doc,'clear','0',checks=['Handover reviewed','Company assets and dues reviewed'])
        doc=self.act(doc,'add_approver',department='Additional review',approver=self.hr,checklist='Review handover')
        self.assertEqual(doc['status'],'In progress')
        self.assertEqual(len(doc['tasks']),2)
        with self.assertRaises(frappe.ValidationError):self.act(doc,'finalize')
        with self.assertRaises(frappe.ValidationError):self.act(doc,'add_approver',department='Additional review',approver=self.hr,checklist='Review handover')
        frappe.set_user(self.hr)
        doc=self.act(doc,'clear','1',checks=['Review handover'])
        frappe.set_user('Administrator')
        doc=self.act(doc,'finalize')
        self.assertEqual(doc['status'],'Completed')
        with self.assertRaises(frappe.ValidationError):self.act(doc,'add_approver',department='Too late',approver=self.hr,checklist='Check')

    def test_direct_hr_can_finalize_without_extra_approver(self):
        doc=c.create(self.employee.name,today(),'Synthetic direct exit',direct_hr=1)
        doc=self.act(doc,'clear','0',checks=['Handover reviewed','Company assets and dues reviewed'])
        doc=self.act(doc,'finalize')
        self.assertEqual(doc['status'],'Completed')

    def test_employee_cannot_add_approver(self):
        doc=c.create(self.employee.name,today(),'Synthetic direct exit',direct_hr=1)
        frappe.set_user(self.user)
        with self.assertRaises(frappe.PermissionError):self.act(doc,'add_approver',department='Unauthorized',approver=self.hr,checklist='Check')

    def test_clearance_notification_requires_real_queue(self):
        case=c.create(self.employee.name,today(),'Synthetic notification',direct_hr=1)
        doc=frappe.get_doc(c.CASE,case['name'])
        details=c.data(doc)
        details['settings_snapshot']['email_notifications']=1
        cfg=c.settings()
        cfg['email_notifications']=1
        c.save_settings(cfg,cfg['revision'])
        c.notify(doc,details,[self.hr],'Approval requested')
        self.assertEqual(details['delivery'][-1]['status'],'Queued')
        self.assertTrue(frappe.db.exists('Email Queue',details['delivery'][-1]['queue']))
        with patch.object(frappe,'sendmail',return_value=None):
            c.notify(doc,details,[self.hr],'Approval requested')
        self.assertIn('Email failed',details['delivery'][-1]['status'])
        self.assertFalse(frappe.flags.clearance_notification)

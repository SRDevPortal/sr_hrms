import json
import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import request_notifications as notifications
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave import test_overtime_approval_chain as chain_fixture


class RequestNotificationIntegrationTests(FrappeTestCase):
    setUp = chain_fixture.TestOvertimeApprovalChain.setUp
    setup_chain = chain_fixture.TestOvertimeApprovalChain.setup_chain

    def test_actual_frozen_ot_chain_notifies_only_current_stage(self):
        frappe.db.set_single_value('HR Email Settings', 'request_notification_mode', 'Relevant reviewers')
        frappe.db.set_single_value('HR Email Settings', 'request_pending_email', 1)
        frappe.db.set_single_value('HR Email Settings', 'request_notify_backup', 0)
        frappe.clear_document_cache('HR Email Settings', 'HR Email Settings')
        with patch('sr_hrms.services.people_notifications.send_once') as send:
            manager, hr, request, attendance, policy = self.setup_chain()
            self.assertEqual([call.args[1] for call in send.call_args_list], [manager.name])
            send.reset_mock()
            frappe.set_user(manager.name)
            request.approve('Manager approved', expected_stage=0)
            self.assertEqual([call.args[1] for call in send.call_args_list], [hr.name])
            self.assertEqual(request.reload().status, 'Pending Approval')
            send.reset_mock()
            with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
                request.approve('Stale manager replay', expected_stage=0)
            send.assert_not_called()


class RequestNotificationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = frappe._dict(request_notification_mode='Relevant reviewers',
            request_notify_backup=0, request_pending_email=1, request_outcome_email=1,
            request_reminder_email=0, request_hr_recipients='')
        self.doc = frappe._dict(doctype='Overtime Approval', name='request-1', employee='employee-1',
            company='company-1', status='Pending Approval', approver='manager', fallback_approver='backup',
            rules_snapshot=json.dumps(dict(mode='Named', allow_self=False, stage_index=0)))
        self.enabled = {'manager', 'backup', 'hr-a', 'hr-b'}
        mocks = [patch.object(notifications, 'settings', return_value=self.cfg),
            patch('sr_hrms.services.policy_approvals.valid_user', side_effect=lambda u,c: c=='company-1' and u in self.enabled),
            patch('sr_hrms.services.employee_gateway.get_value', return_value='employee-login'),
            patch('sr_hrms.services.employee_gateway.get_all', return_value=['hr-a','hr-b','other-company']),
            patch.object(frappe, 'get_roles', side_effect=lambda u:['HR HRO'] if u.startswith('hr-') else ['Employee HRO'])]
        for mock in mocks:mock.start();self.addCleanup(mock.stop)

    def test_named_stage_only_current_manager(self):
        self.assertEqual(notifications.recipients(self.doc,['hr-a','hr-b']), ['manager'])
        self.doc.approver='hr-a';self.doc.fallback_approver=None
        self.assertEqual(notifications.recipients(self.doc,['hr-b']), ['hr-a'])

    def test_disabled_manager_uses_backup_without_broadcast(self):
        self.enabled.remove('manager')
        self.assertEqual(notifications.recipients(self.doc,['hr-a']), ['backup'])
        self.enabled.remove('backup')
        self.assertEqual(notifications.recipients(self.doc,['hr-a']), [])

    def test_backup_copy_is_explicit_and_deduplicated(self):
        self.cfg.request_notify_backup=1
        self.assertEqual(notifications.recipients(self.doc,[]), ['manager','backup'])
        self.doc.fallback_approver='manager'
        self.assertEqual(notifications.recipients(self.doc,[]), ['manager'])

    def test_hr_stage_respects_selected_hr_and_company(self):
        self.doc.rules_snapshot='{"mode":"HR"}'
        self.assertEqual(notifications.recipients(self.doc,[]), ['hr-a','hr-b'])
        self.cfg.request_hr_recipients='hr-b\nhr-b\nother-company\nmanager'
        self.assertEqual(notifications.recipients(self.doc,[]), ['hr-b'])

    def test_configured_admin_reviewer_is_allowed_but_employee_is_not(self):
        self.doc.rules_snapshot='{"mode":"HR"}'
        self.cfg.request_hr_recipients='admin-reviewer\nmanager'
        self.enabled.add('admin-reviewer')
        with patch.object(frappe, 'get_roles', side_effect=lambda u: ['Admin HRO'] if u=='admin-reviewer' else ['Employee HRO']):
            self.assertEqual(notifications.recipients(self.doc, []), ['admin-reviewer'])
        self.enabled.remove('admin-reviewer')
        self.assertEqual(notifications.recipients(self.doc, []), [])

    def test_self_approval_suppressed(self):
        self.doc.approver='employee-login';self.enabled.add('employee-login')
        self.assertEqual(notifications.recipients(self.doc,[]), ['backup'])

    def test_frozen_leave_route_uses_same_rules(self):
        self.doc.custom_sr_approval_policy='policy-a'
        self.doc.custom_sr_policy_approver='manager';self.doc.custom_sr_policy_fallback='backup'
        self.assertEqual(notifications.recipients(self.doc,['hr-a']), ['manager'])

    def test_legacy_site_preserves_existing_recipients_and_emails(self):
        self.cfg.request_notification_mode='Existing recipients'
        self.assertEqual(notifications.recipients(self.doc,['hr-a','hr-b']), ['hr-a','hr-b'])
        self.cfg.request_pending_email=0
        self.assertTrue(notifications.email_enabled(self.doc))

    def test_email_off_retains_in_app_and_separate_outcome_toggle(self):
        self.cfg.request_pending_email=0
        with patch('sr_hrms.services.people_notifications.send_once') as send:
            notifications.notify(self.doc,'request:stage:0',['hr-a'],'Pending','Review')
            self.assertEqual(send.call_count,1)
            self.assertEqual(send.call_args.args[1],'manager')
            self.assertFalse(send.call_args.kwargs['send_email'])
        self.doc.status='Approved'
        self.assertTrue(notifications.email_enabled(self.doc))
        self.assertFalse(notifications.email_enabled(self.doc,reminder=True))

    def test_request_retries_respect_disabled_pending_email(self):
        from sr_hrms.services.people_notifications import queue_email
        self.cfg.request_pending_email=0
        row=frappe._dict(name='message',subject='Pending request',email_status='Failed',
            recipient='manager',reference_doctype='Overtime Approval',reference_name='request-1')
        with patch('sr_hrms.services.employee_gateway.get_doc',return_value=self.doc), \
             patch.object(frappe.db,'set_value') as update, patch.object(frappe,'sendmail') as send:
            queue_email(row)
            send.assert_not_called()
            self.assertEqual(update.call_args.args[2]['email_status'],'Skipped')

    def test_opt_in_ot_reminder_uses_current_stage_and_in_app_toggle(self):
        from sr_hrms.services.people_notifications import overdue_approval_reminders
        from frappe.utils import today, add_days
        row=frappe._dict(name=self.doc.name,employee=self.doc.employee,modified=add_days(today(),-4))
        def listing(dt, **kwargs):
            if dt=='Overtime Approval':return [row]
            if dt=='User' and kwargs.get('filters',{}).get('hro_role')=='HR HRO':return ['hr-a','hr-b']
            return []
        with patch('sr_hrms.single_company.company',return_value='company-1'), \
             patch('sr_hrms.services.employee_gateway.get_all',side_effect=listing), \
             patch('sr_hrms.services.employee_gateway.get_doc',return_value=self.doc), \
             patch('sr_hrms.services.people_notifications.send_once') as send:
            overdue_approval_reminders()
            self.assertEqual(send.call_count,1)
            self.assertEqual(send.call_args.args[1],'manager')
            self.assertFalse(send.call_args.kwargs['send_email'])

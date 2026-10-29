import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services.self_service_boot import configure
from sr_hrms.services import people_notifications as notifications


class SelfServiceBootTests(unittest.TestCase):
    def test_candidate_submission_alerts_reviewer_without_email_or_smtp(self):
        from sr_hrms.services.joining import notify_reviewer
        doc = frappe._dict(name='APP', revision=5, reviewer='hr@example.test', doctype='Joining Application')
        with patch.object(frappe.db, 'savepoint'), \
                patch.object(notifications, 'send_once') as send, \
                patch.object(frappe, 'sendmail') as email, \
                patch.object(frappe.db, 'exists', return_value=False):
            self.assertTrue(notify_reviewer(doc))
            self.assertEqual(send.call_args.args[0:2], ('joining-review:APP:5', 'hr@example.test'))
            self.assertFalse(send.call_args.kwargs['send_email'])
            email.assert_not_called()

    def test_employee_list_does_not_fetch_unreadable_master_metadata(self):
        boot = frappe._dict(hro_user_type='Employee HRO', hro_company='Buopso',
                            link_title_doctypes=['Employee', 'Designation', 'Department'])
        with patch.object(frappe, 'has_permission', side_effect=lambda dt, p: dt == 'Employee'), \
                patch.object(frappe.db, 'get_value', return_value='EMP-OWN') as lookup:
            configure(boot)
            self.assertEqual(boot.link_title_doctypes, ['Employee'])
            self.assertEqual(boot.hro_employee, 'EMP-OWN')
            self.assertEqual(lookup.call_args.args[1], {'company': 'Buopso', 'user_id': frappe.session.user})

    def test_hr_master_titles_unchanged(self):
        boot = frappe._dict(hro_user_type='HR HRO', link_title_doctypes=['Designation'])
        with patch.object(frappe.db, 'get_value') as lookup:
            configure(boot)
            self.assertEqual(boot.link_title_doctypes, ['Designation'])
            lookup.assert_not_called()

    def test_joining_today_stays_in_app_for_hr_and_employee(self):
        person = frappe._dict(name='EMP', doctype='Employee', status='Active',
                             full_name='Synthetic', user_id='employee@example.test',
                             current_company_joining_date='2026-10-29')
        with patch.object(notifications, 'today', return_value='2026-10-29'), \
                patch.object(notifications, 'hr_users', return_value=['hr@example.test']), \
                patch.object(notifications, 'send_once') as send:
            notifications.notify_employee_dates(person)
            self.assertEqual({c.args[1] for c in send.call_args_list},
                             {'hr@example.test', 'employee@example.test'})
            self.assertTrue(all(c.kwargs['send_email'] is False for c in send.call_args_list))

    def test_legacy_joining_notice_cannot_be_retried_as_email(self):
        row = frappe._dict(name='legacy', subject='Joining today',
                           reference_doctype='Employee', email_status='Failed')
        with patch.object(frappe.db, 'set_value') as update, \
                patch.object(frappe, 'sendmail') as send:
            notifications.queue_email(row)
            send.assert_not_called()
            self.assertEqual(update.call_args.args[2]['email_status'], 'Skipped')

    def test_migration_retires_only_unclaimed_joining_notice(self):
        from unittest.mock import MagicMock
        from sr_hrms.setup.joining_notifications import install
        pending, claimed = MagicMock(status='Not Sent'), MagicMock(status='Sending')
        with patch.object(frappe.db, 'exists', return_value=True), \
                patch.object(frappe, 'get_all', side_effect=[
                    [frappe._dict(name='notice', email_status='Queued')], ['pending', 'claimed'], []]) as rows, \
                patch.object(frappe, 'get_doc', side_effect=[pending, claimed]), \
                patch.object(frappe.db, 'set_value') as update:
            install()
            self.assertEqual(rows.call_args_list[0].kwargs['filters']['subject'], 'Joining today')
            self.assertEqual(rows.call_args_list[1].kwargs['filters']['reference_doctype'], 'HR Message')
            pending.db_set.assert_called_once()
            claimed.db_set.assert_not_called()
            self.assertEqual(update.call_args.args[2]['email_status'], 'Skipped')

    def test_legacy_review_queue_cleanup_preserves_candidate_email(self):
        from unittest.mock import MagicMock
        from sr_hrms.setup.joining_notifications import install
        reviewer = MagicMock(status='Not Sent', reference_doctype=None,
                             message='Subject: Joining application ready for review\n\nReview it.')
        candidate = MagicMock(status='Not Sent', reference_doctype=None,
                              message='Subject: Your joining verification code\n\nSubject: Joining application ready for review')
        with patch.object(frappe.db, 'exists', return_value=True), \
                patch.object(frappe, 'get_all', side_effect=[[], ['reviewer', 'candidate']]), \
                patch.object(frappe, 'get_doc', side_effect=[reviewer, candidate]):
            install()
            reviewer.db_set.assert_called_once()
            candidate.db_set.assert_not_called()

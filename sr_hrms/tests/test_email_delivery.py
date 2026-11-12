import unittest
from unittest.mock import patch, MagicMock
import frappe
from sr_hrms.services import people_notifications as notifications


class EmailDeliveryTests(unittest.TestCase):
    def test_daily_reminders_never_drain_historical_email_backlog(self):
        with patch('sr_hrms.single_company.company', return_value='Synthetic'), \
                patch.object(notifications.employee_gateway, 'get_all', return_value=['EMP-1']), \
                patch.object(notifications.employee_gateway, 'get_doc', return_value='employee'), \
                patch.object(notifications, 'notify_employee_dates') as dates, \
                patch.object(notifications, 'overdue_approval_reminders') as approvals, \
                patch.object(notifications, 'queue_email') as queue, \
                patch.object(frappe.db, 'sql') as sql:
            notifications.daily_reminders()
            dates.assert_called_once_with('employee')
            approvals.assert_called_once_with()
            queue.assert_not_called()
            sql.assert_not_called()

    def test_unconfigured_asset_and_request_email_defaults_are_on(self):
        from sr_hrms.services import assets, employee_requests
        with patch.object(frappe.db, 'get_value', return_value=None), \
                patch.object(assets, 'company', return_value='Synthetic'), \
                patch.object(employee_requests, 'company', return_value='Synthetic'):
            self.assertEqual(assets.settings()['email_notifications'], 1)
            self.assertEqual(employee_requests.settings()['email_notifications'], 1)
            self.assertEqual(employee_requests.settings()['loan_approver'], '')

    def test_retry_skips_disabled_or_missing_recipients(self):
        for account in [None, frappe._dict(enabled=0, email='old@company.com'),
                        frappe._dict(enabled=1, email='')]:
            row = frappe._dict(name='synthetic', recipient='login@company.com', email_status='Failed')
            with patch.object(notifications.employee_gateway, 'get_value', return_value=account), \
                    patch.object(frappe.db, 'set_value') as update, patch.object(frappe, 'sendmail') as send:
                notifications.queue_email(row)
                send.assert_not_called()
                self.assertEqual(update.call_args.args[2]['email_status'], 'Skipped')

    def test_queue_uses_enabled_users_current_email_and_does_not_requeue(self):
        row = MagicMock()
        row.name='synthetic';row.recipient='login-id';row.email_status='Failed'
        row.subject='Synthetic notice'
        account=frappe._dict(enabled=1, email='current@company.com')
        with patch.object(notifications.employee_gateway, 'get_value', return_value=account), \
                patch.object(notifications.employee_gateway, 'exists', return_value=True), \
                patch.object(frappe.db, 'savepoint'), patch.object(frappe, 'sendmail') as send, \
                patch('sr_hrms.services.email_template.notification_html', return_value='Synthetic'):
            notifications.queue_email(row)
            self.assertEqual(send.call_args.kwargs['recipients'], ['current@company.com'])
            self.assertEqual(row.email_status, 'Queued')
            notifications.queue_email(row)
            self.assertEqual(send.call_count, 1)

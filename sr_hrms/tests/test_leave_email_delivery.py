import unittest
from unittest.mock import patch,Mock
import frappe
from sr_hrms.services import people_notifications as p

class LeaveEmailDeliveryTests(unittest.TestCase):
    def attempt(self,result,status='Pending',queue_exists=False):
        row=frappe._dict(name='LEAVE-NOTICE',subject='Leave approved',reference_doctype='Leave Application',reference_name='LEAVE-TEST',recipient='recipient',email_status=status,email_error=None)
        row.save=Mock()
        with patch('sr_hrms.services.request_notifications.settings',return_value={}),patch('sr_hrms.services.request_notifications.relevant',return_value=False),patch.object(p.employee_gateway,'get_value',return_value=frappe._dict(enabled=1,email='leave@company.example')),patch.object(p.employee_gateway,'exists',return_value=True),patch.object(frappe.db,'exists',side_effect=lambda dt,filters: bool(getattr(result,'name',None)) if filters.get('name') else queue_exists),patch.object(frappe.db,'savepoint'),patch.object(frappe.db,'rollback'),patch('sr_hrms.services.email_template.notification_html',return_value='Notification'),patch.object(frappe,'sendmail',return_value=result) as mail:
            p.queue_email(row)
        return row,mail

    def test_suppressed_send_is_failed(self):
        row,mail=self.attempt(None)
        self.assertEqual(row.email_status,'Failed')
        self.assertIn('not queued',row.email_error)
        self.assertFalse(frappe.flags.hr_message_notification)

    def test_missing_historical_queue_can_retry(self):
        row,mail=self.attempt(frappe._dict(name='QUEUE'),'Queued')
        self.assertEqual(row.email_status,'Queued')
        mail.assert_called_once()

    def test_existing_queue_is_not_duplicated(self):
        row,mail=self.attempt(None,'Queued',True)
        mail.assert_not_called()

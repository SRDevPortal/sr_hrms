import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import frappe
from sr_hrms.services.company_branding import display_name
from sr_hrms.services.joining_email import invitation
from sr_hrms.services.employee_activation import queue_invitation


class TestCompanyEmailBranding(unittest.TestCase):
    def test_display_name_uses_requested_company_and_falls_back(self):
        with patch('frappe.db.get_value',return_value='Bharat Homeopathy') as lookup:
            self.assertEqual(display_name('internal-company'),'Bharat Homeopathy')
            lookup.assert_called_once_with('Company','internal-company','company_name')
        with patch('frappe.db.get_value',return_value=None):
            self.assertEqual(display_name('other-company'),'other-company')
        self.assertEqual(display_name(None),'HR Team')

    def test_joining_email_escapes_configured_display_name(self):
        doc=frappe._dict(company='internal-company',candidate_name='Test Candidate',
            joining_date='2026-11-01',expires_on='2026-11-30')
        with patch('sr_hrms.services.company_branding.display_name',return_value='Bharat & Care'):
            body=invitation(doc,'https://example.invalid/join')
        self.assertIn('Bharat &amp; Care',body)
        self.assertNotIn('internal-company',body)

    def test_employee_invitation_subject_body_and_link(self):
        doc=SimpleNamespace(company='internal-company',employee_name='Test Employee',name='test-employee',
            db_set=Mock(),add_comment=Mock())
        user=SimpleNamespace(reset_password=Mock(return_value='https://internal.invalid/update-password?key=synthetic'))
        with patch('frappe.get_doc',return_value=user), patch('sr_hrms.services.company_branding.display_name',return_value='Bharat Homeopathy'), \
             patch('sr_hrms.services.public_links.public_url',return_value='https://example.invalid'), \
             patch('frappe.sendmail',return_value=frappe._dict(name='test-queue')) as send:
            queue_invitation(doc,'test@example.invalid')
        kwargs=send.call_args.kwargs
        self.assertEqual(kwargs['subject'],'Bharat Homeopathy | Employee portal access')
        self.assertIn('Welcome to Bharat Homeopathy',kwargs['message'])
        self.assertIn('https://example.invalid/update-password?key=synthetic',kwargs['message'])
        self.assertNotIn('internal-company',kwargs['message'])
        user.reset_password.assert_called_once_with(send_email=False)

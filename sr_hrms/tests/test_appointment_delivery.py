import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import appointments as a

class AppointmentQueueTests(unittest.TestCase):
    def attempt(self, queued, exists=True):
        doc=frappe._dict(name='LETTER-TEST')
        details={'recipient':'employee@example.invalid'}
        with patch.object(frappe.db,'get_value',return_value='employee@example.invalid'),patch.object(frappe.db,'exists',return_value=exists),patch.object(a,'invitation_email',return_value=('Subject','Body')),patch.object(frappe,'sendmail',return_value=queued):
            a.queue_invitation(doc,details)
        return details

    def test_suppressed_queue_fails(self):
        with self.assertRaises(frappe.ValidationError): self.attempt(None)
        self.assertFalse(frappe.flags.appointment_invitation)

    def test_real_queue_is_recorded(self):
        d=self.attempt(frappe._dict(name='QUEUE-TEST'))
        self.assertEqual(d['email_queue'],'QUEUE-TEST')
        self.assertEqual(len(d['email_history']),1)
        self.assertFalse(frappe.flags.appointment_invitation)

import unittest
from unittest.mock import patch
import frappe
from frappe.utils import get_datetime, add_days, today
from sr_hrms.services import appointments as a
from sr_hrms.tests.test_appointments import AppointmentTests

class LOIDeadlineTests(AppointmentTests):
    def loi(self):
        values=dict(self.template,letter_kind='Letter of Intent')
        values.pop('expiry_days',None)  # Hidden appointment-only field is not required for LOI.
        self.template=a.save_template(values,self.template['name'],self.template['revision'])
        self.assertEqual(self.template['expiry_days'],1)
        with patch.object(a,'now',return_value='2026-11-17 15:30:00'):
            return self.issued()

    def test_exact_24_hours_and_accept_one_second_before(self):
        c=self.loi()
        self.assertEqual(c['expires_at'],'2026-11-18 15:30:00')
        self.assertEqual(c['acceptance_window_hours'],24)
        self.assertTrue(c['deadline_timezone'])
        frappe.set_user(self.user)
        with patch.object(a,'now',return_value='2026-11-18 15:29:59'):
            c=self.act(c,'acknowledge',signature='Employee',consent=1)
        self.assertEqual(c['status'],'Completed')
        with patch.object(a,'now',return_value='2026-11-20 15:30:00'):
            self.assertFalse(a.get(c['name'])['expired'])

    def test_exact_boundary_blocks_accept_decline_and_resend(self):
        c=self.loi()
        with patch.object(a,'now',return_value='2026-11-18 15:30:00'):
            frappe.set_user(self.user)
            self.assertTrue(a.get(c['name'])['expired'])
            self.assertTrue(next(r for r in a.overview()['letters'] if r['name']==c['name'])['expired'])
            for action in ['acknowledge','decline']:
                with self.assertRaises(frappe.ValidationError):self.act(c,action,signature='Employee',consent=1,reason='Test')
            frappe.set_user('Administrator')
            with self.assertRaises(frappe.ValidationError):a.resend_invitation(c['name'],c['revision'])
        self.assertEqual(a.get(c['name'])['status'],'Awaiting Employee')

    def test_resend_preserves_deadline_and_document_hash(self):
        c=self.loi()
        with patch.object(a,'now',return_value='2026-11-18 10:00:00'),patch.object(a,'queue_invitation'):
            updated=a.resend_invitation(c['name'],c['revision'])
        for key in ['expires_at','expires','issued_at','hash','recipient']:
            self.assertEqual(updated[key],c[key])

    def test_appointment_keeps_existing_days_window(self):
        c=self.issued()
        self.assertNotIn('expires_at',c)
        self.assertEqual(c['expires'],str(add_days(today(),30)))

class DeadlineBoundaryTests(unittest.TestCase):
    def test_timestamp_month_year_and_leap_boundaries(self):
        for deadline in ['2027-01-01 00:00:00','2024-02-29 18:10:00','2024-03-01 18:10:00']:
            with self.subTest(deadline=deadline),patch.object(a,'now',return_value=deadline):
                self.assertTrue(a.invitation_expired({'expires_at':deadline}))

    def test_legacy_date_deadlines_remain_valid_through_expiry_day(self):
        with patch.object(a,'today',return_value='2026-11-18'):
            self.assertFalse(a.invitation_expired({'expires':'2026-11-18'}))
            self.assertTrue(a.invitation_expired({'expires':'2026-11-17'}))

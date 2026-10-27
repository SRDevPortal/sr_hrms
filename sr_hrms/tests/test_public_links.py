import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services.public_links import public_url,record_path,login_url

class PublicLinkTests(unittest.TestCase):
    def test_public_origin_never_inherits_internal_port(self):
        for origin in ['https://portal.example.com','https://test.ngrok-free.dev','http://localhost:8022']:
            with patch.dict(frappe.conf,{'host_name':origin,'webserver_port':8021}):
                self.assertEqual(public_url('/app/hrms'),origin+'/app/hrms')
                self.assertNotIn(':8021',login_url('/app/employee-requests?request=TEST'))
    def test_notification_routes_and_encoded_ids(self):
        self.assertEqual(record_path('HR Employee Request','A&B'),'/app/employee-requests?request=A%26B')
    def test_invalid_origin_and_external_path_rejected(self):
        with patch.dict(frappe.conf,{'host_name':'javascript:bad'}):
            with self.assertRaises(frappe.ValidationError):public_url('/app')
        with patch.dict(frappe.conf,{'host_name':'https://portal.example.com'}):
            with self.assertRaises(frappe.ValidationError):public_url('//external.example')

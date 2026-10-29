import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services.public_links import public_url,record_path,login_url

class PublicLinkTests(unittest.TestCase):
    def test_identical_proxy_hosts_are_normalized_only_in_request_fallback(self):
        for origin in ['http://portal.example.com,portal.example.com',
                       'https://portal.example.com, portal.example.com']:
            with self.subTest(origin=origin), patch.dict(frappe.conf, {'host_name':None}), \
                    patch('sr_hrms.services.public_links.get_url', return_value=origin):
                expected = origin.split(',')[0]
                self.assertEqual(public_url('/join'), expected+'/join')

    def test_conflicting_or_malformed_proxy_hosts_still_fail(self):
        for origin in ['https://portal.example.com,evil.example.com',
                       'https://portal.example.com,',
                       'https://user@portal.example.com,user@portal.example.com',
                       'https://portal.example.com:bad,portal.example.com:bad']:
            with self.subTest(origin=origin), patch.dict(frappe.conf, {'host_name':None}), \
                    patch('sr_hrms.services.public_links.get_url', return_value=origin):
                with self.assertRaises(frappe.ValidationError):
                    public_url('/join')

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

    def test_malformed_email_origins_rejected(self):
        for origin in ['https://[invalid', 'https://dev.example.com,dev.example.com',
                       'https://dev.example.com/app/joining',
                       'https://dev.example.com?redirect=bad',
                       'https://dev.example.com#fragment',
                       'https://dev.example.com:bad',
                       'https://dev.example.com\\evil',
                       'https://dev. example.com']:
            with self.subTest(origin=origin), patch.dict(frappe.conf, {'host_name':origin}):
                with self.assertRaises(frappe.ValidationError):
                    public_url('/join')

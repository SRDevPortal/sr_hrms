import unittest
from unittest.mock import patch

import frappe
from frappe.auth import HTTPRequest
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request
from sr_hrms.www.join import get_context


class JoiningCsrfTests(unittest.TestCase):
    def test_existing_session_requires_rendered_token(self):
        previous_user = frappe.session.user
        try:
            for user in ['Administrator', 'Guest']:
                frappe.set_user(user)
                with patch.dict(frappe.session.data, {'csrf_token': 'synthetic-session-token'}), \
                        patch.dict(frappe.conf, {'ignore_csrf': False}):
                    context = frappe._dict()
                    get_context(context)
                    self.assertEqual(context.no_cache, 1)
                    self.assertEqual(context.joining_csrf_token, 'synthetic-session-token')
                    for supplied in [None, 'wrong-token', context.joining_csrf_token]:
                        headers = {'X-Frappe-CSRF-Token': supplied} if supplied else {}
                        request = Request(EnvironBuilder(path='/api/method/sr_hrms.services.joining.request_code',
                            method='POST', headers=headers).get_environ())
                        with patch.object(frappe.local, 'request', request, create=True), \
                                patch.object(frappe.local, 'form_dict', frappe._dict(), create=True):
                            if supplied == context.joining_csrf_token:
                                HTTPRequest.validate_csrf_token(None)
                            else:
                                with self.assertRaises(frappe.CSRFTokenError):
                                    HTTPRequest.validate_csrf_token(None)
        finally:
            frappe.set_user(previous_user)

"""Attendance-history visibility is independent from normal attendance editing."""
import json
import unittest
from unittest.mock import patch
import frappe
from werkzeug.wrappers import Request, Response
from sr_hrms.services import attendance_audit as audit


class TestAttendanceAuditAccess(unittest.TestCase):
    def setUp(self):
        # Response hooks run inside an HTTP request; CLI unit tests need its form data.
        request_data = patch.object(frappe.local, 'form_dict', frappe._dict(), create=True)
        request_data.start()
        self.addCleanup(request_data.stop)

    def access_case(self, *, granted=False, enabled=True, roles=None, company='UAT Company'):
        with patch.object(audit,'current_company',return_value='UAT Company'), \
             patch.object(audit,'is_admin',return_value=False), \
             patch.object(audit,'effective_roles',return_value=roles or {'HR HRO'}), \
             patch.object(frappe.db,'get_value',return_value=int(enabled)), \
             patch.object(frappe.db,'table_exists',return_value=True), \
             patch.object(frappe.db,'exists',return_value=granted):
            return audit.can_view(company,'uat@example.invalid')

    def test_hr_default_denied(self):
        self.assertFalse(self.access_case())

    def test_author_expressions_and_aliases_are_denied(self):
        request = Request.from_values('/api/method/frappe.client.get_list')
        with patch.object(frappe.local, 'request', request, create=True), patch.object(audit, 'can_view', return_value=False):
            for field in ['max(owner)', 'min(modified_by)', 'owner as label', '`tabAttendance`.`owner`', 'OWNER']:
                with self.subTest(field=field):
                    frappe.local.form_dict = frappe._dict(doctype='Attendance', fields=json.dumps([field]))
                    with self.assertRaises(frappe.PermissionError): audit.guard_read_request()

    def test_plain_author_columns_are_allowed_for_response_redaction(self):
        frappe.local.form_dict = frappe._dict(doctype='Attendance', fields='["name", "owner", "modified_by"]')
        with patch.object(frappe.local, 'request', Request.from_values('/api/resource/Attendance'), create=True), patch.object(audit, 'can_view', return_value=False):
            audit.guard_read_request()

    def test_uppercase_author_filter_is_denied(self):
        frappe.local.form_dict = frappe._dict(doctype='Attendance', filters='[["OWNER", "=", "private@example.invalid"]]')
        with patch.object(frappe.local, 'request', Request.from_values('/api/resource/Attendance'), create=True), patch.object(audit, 'can_view', return_value=False):
            with self.assertRaises(frappe.PermissionError): audit.guard_read_request()

    def test_selected_hr_allowed(self):
        self.assertTrue(self.access_case(granted=True))

    def test_disabled_hr_denied_even_with_grant(self):
        self.assertFalse(self.access_case(granted=True,enabled=False))

    def test_employee_denied_even_with_stale_grant(self):
        self.assertFalse(self.access_case(granted=True,roles={'Employee HRO'}))

    def test_other_company_denied(self):
        self.assertFalse(self.access_case(granted=True,company='Other Company'))

    def test_native_document_and_timeline_hide_authors(self):
        response=Response(json.dumps({'data':{'doctype':'Attendance','owner':'private@example.invalid',
            'modified_by':'private@example.invalid','attendance_status':'Present'},
            'docinfo':{'comments':[{'owner':'private@example.invalid'}]}}),content_type='application/json')
        request=Request.from_values('/api/resource/Attendance/ATT-UAT')
        with patch.object(audit,'can_view',return_value=False):audit.redact_response(request,response)
        self.assertNotIn('private@example.invalid',response.get_data(as_text=True))
        self.assertEqual(response.get_json()['data']['attendance_status'],'Present')

    def test_granted_response_is_not_redacted(self):
        response=Response(json.dumps({'data':{'doctype':'Attendance','owner':'visible@example.invalid'}}),content_type='application/json')
        with patch.object(audit,'can_view',return_value=True):audit.redact_response(Request.from_values('/api/resource/Attendance/ATT-UAT'),response)
        self.assertEqual(response.get_json()['data']['owner'],'visible@example.invalid')

    def test_positional_list_hides_authors_keeps_attendance(self):
        response=Response(json.dumps({'message':{'keys':['name','owner','modified_by','status'],
            'values':[['ATT-UAT','private@example.invalid','private@example.invalid','Present']]}}),content_type='application/json')
        with patch.object(audit,'can_view',return_value=False):audit.redact_response(Request.from_values('/api/resource/Attendance'),response)
        self.assertEqual(response.get_json()['message']['values'],[['ATT-UAT',None,None,'Present']])

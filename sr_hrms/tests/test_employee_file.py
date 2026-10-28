import json
import unittest
from unittest.mock import patch, Mock

import frappe
from sr_hrms.services import employee_file as archive


class EmployeeFileTests(unittest.TestCase):
    def test_asset_history_matches_stable_identity_only(self):
        rows = [{'employee': 'EMP-1'}, {'employee': 'EMP-2', 'employee_name': 'Same name'}]
        self.assertEqual(archive.historical_assignments(json.dumps({'assignments': rows}), 'EMP-1'), rows[:1])
        self.assertEqual(archive.historical_assignments('{}', 'EMP-1'), [])

    def test_record_url_encodes_ids(self):
        self.assertEqual(archive.record_url('Employee Performance Case', 'a&case=other', 'warnings-pip', 'case'),
                         '/app/warnings-pip?case=a%26case%3Dother')

    def test_non_hr_denied_before_record_lookup(self):
        with patch.object(archive, 'require_hr', side_effect=frappe.PermissionError), patch.object(frappe, 'get_doc') as get:
            with self.assertRaises(frappe.PermissionError): archive.get_file('EMP-1')
            get.assert_not_called()

    def test_other_company_denied(self):
        with patch.object(archive, 'require_hr'), patch.object(archive, 'company', return_value='A'), \
                patch.object(frappe, 'get_doc', return_value=frappe._dict(company='B')):
            with self.assertRaises(frappe.PermissionError): archive.get_file('EMP-1')

    def test_exited_employee_history_uses_employee_id_and_permissions(self):
        emp = Mock(name='Employee'); emp.name = 'EMP-1'; emp.company = 'A'; emp.employee_name = 'Changed name'
        emp.date_of_joining = '2020-01-01'; emp.get.side_effect = lambda k: {'custom_sr_status': 'Exited', 'relieving_date': '2026-01-01'}.get(k)
        meta = Mock(); meta.has_field.side_effect = lambda k: k in ('employee', 'company', 'status', 'title')
        row = frappe._dict(name='WARN-1', status='Closed', title='Warning', docstatus=0, modified='2026-01-01', creation='2025-01-01')
        with patch.object(archive, 'require_hr'), patch.object(archive, 'company', return_value='A'), \
                patch.object(archive, 'SOURCES', (archive.SOURCES[2],)), \
                patch.object(frappe, 'get_doc', return_value=emp), \
                patch.object(frappe.db, 'exists', side_effect=lambda dt, n: n != 'HR Asset Record'), \
                patch.object(frappe, 'get_meta', return_value=meta), patch.object(frappe, 'has_permission', return_value=True), \
                patch.object(frappe, 'get_list', return_value=[row]) as listing:
            result = archive.get_file('EMP-1')
            self.assertEqual(result['employee']['status'], 'Exited')
            self.assertEqual(result['records'][0]['status'], 'Closed')
            self.assertEqual(listing.call_args.kwargs['filters'], {'employee': 'EMP-1', 'company': 'A'})
            emp.check_permission.assert_called_once_with('read')
            self.assertNotIn('details', result['records'][0])

    def test_employee_with_linked_history_cannot_be_deleted(self):
        meta = Mock(); meta.has_field.return_value = True
        with patch.object(frappe.db, 'exists', return_value=True), patch.object(frappe, 'get_meta', return_value=meta):
            with self.assertRaises(frappe.ValidationError): archive.protect_employee_archive(frappe._dict(name='EMP-1'))

    def test_returned_asset_history_blocks_deletion(self):
        with patch.object(archive, 'SOURCES', ()), patch.object(frappe.db, 'exists', return_value=True), \
                patch.object(frappe, 'get_all', return_value=[frappe._dict(employee='EMP-2', details=json.dumps({'assignments': [{'employee': 'EMP-1'}]}))]):
            with self.assertRaises(frappe.ValidationError): archive.protect_employee_archive(frappe._dict(name='EMP-1', company='A'))

import unittest
from unittest.mock import patch
import frappe
from sr_hrms.services import appointments

class AppointmentEmployeeSearchTests(unittest.TestCase):
    def test_search_uses_permissions_company_and_email(self):
        rows=[frappe._dict(name='E1',employee_name='Same Name',custom_sr_login_email='one@example.invalid',company_email='',personal_email=''),frappe._dict(name='E2',employee_name='Same Name',custom_sr_login_email='',company_email='',personal_email='two@example.invalid')]
        with patch.object(appointments,'require_hr'),patch.object(appointments,'company',return_value='Scoped Company'),patch.object(frappe,'get_list',return_value=rows) as query:
            results=appointments.search_employees('example.invalid')
        self.assertEqual(results[0]['value'],'E1')
        self.assertEqual(results[1]['email'],'two@example.invalid')
        self.assertEqual(query.call_args.kwargs['filters']['company'],'Scoped Company')
        self.assertIn('custom_sr_login_email',query.call_args.kwargs['or_filters'])
        self.assertEqual(query.call_args.kwargs['page_length'],25)

    def test_preselected_employee_is_scoped(self):
        with patch.object(appointments,'require_hr'),patch.object(appointments,'company',return_value='Scoped Company'),patch.object(frappe,'get_list',return_value=[]) as query:
            self.assertEqual(appointments.search_employees(employee='OTHER'),[])
        self.assertEqual(query.call_args.kwargs['filters']['name'],'OTHER')
        self.assertEqual(query.call_args.kwargs['filters']['company'],'Scoped Company')

    def test_search_requires_hr(self):
        with patch.object(appointments,'require_hr',side_effect=frappe.PermissionError),patch.object(frappe,'get_list') as query:
            with self.assertRaises(frappe.PermissionError):appointments.search_employees('name')
        query.assert_not_called()

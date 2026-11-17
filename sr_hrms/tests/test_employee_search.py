import inspect
import unittest
from unittest.mock import patch

import frappe
from sr_hrms.api import employee_search


class EmployeeSearchTests(unittest.TestCase):
    def setUp(self):
        self.search = inspect.unwrap(employee_search.search)
        self.company = patch.object(employee_search, 'company', return_value='Buopso').start()
        patch.object(frappe, 'session', frappe._dict(user='hr@example.com')).start()
        self.query = patch.object(frappe, 'get_list', return_value=[]).start()
        patch.object(frappe, 'throw', side_effect=frappe.PermissionError).start()
        self.addCleanup(patch.stopall)

    def test_letter_search_includes_pending_and_searches_name_and_code(self):
        self.query.return_value = [frappe._dict(name='HR-EMP-1', employee_name='Akriti',
            employee_number='EMP-123', status='Inactive', custom_sr_status='Pending Onboarding')]
        result = self.search('Employee', 'Akriti', 'name', 0, 20)
        self.assertEqual(result, [('HR-EMP-1', 'Akriti', 'EMP-123', 'Pending Onboarding')])
        args = self.query.call_args.kwargs
        self.assertEqual(args['filters'], {'company':'Buopso', 'docstatus':['<', 2]})
        self.assertEqual(set(args['or_filters']), {'name', 'employee_name', 'employee_number'})
        self.assertTrue(all(value == ['like', '%Akriti%'] for value in args['or_filters'].values()))
        self.assertNotIn('ignore_permissions', args)

    def test_clearance_and_assets_only_search_active_employees(self):
        self.search('Employee', '', 'name', 0, 20, {'active_only':1})
        filters = self.query.call_args.kwargs['filters']
        self.assertEqual(filters['status'], 'Active')
        self.assertIn('Pending Onboarding', filters['custom_sr_status'][1])

    def test_schedule_search_does_not_require_login_and_preserves_pagination(self):
        self.search('Employee', 'BH', 'name', 20, 20)
        args = self.query.call_args.kwargs
        self.assertEqual(args['start'], 20)
        self.assertEqual(args['page_length'], 20)
        self.assertNotIn('status', args['filters'])
        self.assertNotIn('user_id', args['filters'])
        self.assertNotIn('custom_sr_login_email', args['filters'])
        self.assertEqual(args['order_by'], 'employee_name asc, name asc')

    def test_cannot_override_company_or_request_another_doctype(self):
        with self.assertRaises(frappe.PermissionError):
            self.search('Employee', '', 'name', 0, 20, {'company':'Other'})
        self.query.assert_not_called()
        self.search('User', '', 'email', 0, 20)
        self.assertEqual(self.query.call_args.args[0], 'Employee')

    def test_guest_cannot_search(self):
        with patch.object(frappe, 'session', frappe._dict(user='Guest')):
            with self.assertRaises(frappe.PermissionError):
                self.search('Employee', '', 'name', 0, 20)
        self.query.assert_not_called()

    def test_permission_denials_are_not_bypassed(self):
        self.query.side_effect = frappe.PermissionError
        with self.assertRaises(frappe.PermissionError):
            self.search('Employee', '', 'name', 0, 20)

    def test_pagination_is_bounded_and_no_company_returns_nothing(self):
        self.search('Employee', '', 'name', -10, 10000)
        self.assertEqual(self.query.call_args.kwargs['start'], 0)
        self.assertEqual(self.query.call_args.kwargs['page_length'], 50)
        self.query.reset_mock()
        self.company.return_value = None
        self.assertEqual(self.search('Employee', '', 'name', 0, 20), [])
        self.query.assert_not_called()

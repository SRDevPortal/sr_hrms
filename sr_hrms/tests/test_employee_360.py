import unittest
from datetime import date
from unittest.mock import patch

import frappe
from sr_hrms.services import employee_360 as overview


class EmployeeOverviewTests(unittest.TestCase):
    def test_boundary_dates(self):
        rows = [dict(from_date='2026-12-01', to_date='2026-12-31'),
                dict(from_date='2027-01-01', to_date=None)]
        self.assertEqual(overview.effective(rows, date(2026, 12, 31)), rows[:1])
        self.assertEqual(overview.effective(rows, date(2027, 1, 1)), rows[1:])
        self.assertFalse(overview.effective(rows, date(2026, 11, 30)))

    def test_denied_is_not_missing(self):
        with patch('frappe.has_permission', return_value=False), patch('frappe.get_list') as query:
            self.assertIsNone(overview._rows(None, 'Salary Slip', 'net_pay'))
            query.assert_not_called()
            self.assertIsNone(overview.effective(None, date.today()))

    def test_role_before_lookup(self):
        with patch.object(overview, 'require_hr', side_effect=frappe.PermissionError), patch('frappe.get_list') as query:
            with self.assertRaises(frappe.PermissionError):
                overview.profile('A', '2026-12')
            query.assert_not_called()

    def test_invalid_inputs(self):
        with patch.object(overview, 'require_hr'), patch('frappe.get_list', wraps=frappe.get_list) as query:
            for employee, month in [({},'2026-12'), ('','2026-12'), ('A','2026-13'), ('A','2026-1'), ('A',None)]:
                with self.assertRaises(frappe.ValidationError):
                    overview.profile(employee, month)
            self.assertFalse(any(call.args[0] == 'Employee' for call in query.call_args_list))

    def test_payment_inputs(self):
        for values in [dict(payment_mode='Cash', pf_method='Percentage', pf_amount=101),
                       dict(payment_mode='Cash', pf_method='Fixed Amount', pf_amount=-1),
                       dict(payment_mode='Cash', pf_method='Off', tds=-1)]:
            with self.assertRaises(frappe.ValidationError):
                overview._payment(values)
        fields = overview._payment(dict(payment_mode='Cash', pf_method='Percentage',
                                        pf_amount=12, pf_limit=15000, tds=200, esi=1))
        self.assertEqual(fields['pf_percent'], 12)
        self.assertEqual(fields['pf_wage_limit'], 15000)
        self.assertEqual(fields['tds_monthly_amount'], 200)
        self.assertEqual(fields['esi_applicable'], 1)

    def test_invalid_amounts(self):
        for n in (None, 'NaN', 'inf', -1, 0):
            with self.assertRaises(frappe.ValidationError):
                overview._number(n, 'days', True)
        self.assertEqual(overview._number('0.5', 'days', True), .5)

    def test_manual_allocation_eligibility(self):
        person = frappe._dict(company='QA')
        policy = [frappe._dict(leave_policy='P')]
        master = frappe._dict(company='QA', disabled=0, docstatus=1, has_permission=lambda op: True,
            enable_monthly_accrual=True, leave_policy_details=[frappe._dict(leave_type='EL', monthly_earned_leave=1)])
        def state(balances):
            return overview._allocation_state(person, date.today(), policy, balances)
        with patch('frappe.has_permission', return_value=True), patch('frappe.get_doc', return_value=master), \
                patch('frappe.get_list', side_effect=lambda dt, **kw: kw['filters']['name'][1]):
            self.assertEqual(state([]), 'No manual allocation due')
            master.leave_policy_details.append(frappe._dict(leave_type='SL'))
            self.assertEqual(state([]), 'Missing')
            self.assertEqual(state([frappe._dict(leave_type='SL')]), 'Set')
            self.assertEqual(state([frappe._dict(leave_type='EL')]), 'Missing')
            master.disabled = 1
            self.assertEqual(state([]), 'Review')
            policy.clear()
            self.assertEqual(state([]), 'Review')

    def test_allocation_race_returns_empty_choices(self):
        with patch.object(overview, '_editor', return_value=frappe._dict(company='QA')), \
                patch.object(overview, '_policy', return_value=(object(), None)), \
                patch.object(overview, '_leave_options', return_value=[]):
            self.assertEqual(overview.choices('E', overview.ALLOCATION, '2026-12-04'), [])

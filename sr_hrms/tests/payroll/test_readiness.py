from datetime import date
from unittest import TestCase
from unittest.mock import patch

import frappe

from sr_hrms.services import payroll_readiness as checks
from sr_hrms.tests.payroll import test_payroll
from sr_hrms.tests.shared.base import FrappeTestCase


class ReadinessUnits(TestCase):
    def test_bank(self):
        self.assertEqual(checks.bank_errors('00112233', 'icic0000001'), [])
        for account in ('', '00000', '****', 'XXXX1234', 'abc'):
            self.assertTrue(checks.bank_errors(account, 'ICIC0000001'))
        for code in ('', 'ICIC1000000', '12340ABCDEF', 'ICIC0'):
            self.assertTrue(checks.bank_errors('112233', code))
        self.assertFalse(checks.bank_errors('112233', '', False))

    def test_coverage(self):
        a, b, c = (date(2024, 2, n) for n in (1, 28, 29))
        first = frappe._dict(from_date=a, to_date=b)
        second = frappe._dict(from_date=c, to_date=None)
        self.assertIsNone(checks.coverage([second, first], a, c))
        self.assertEqual(checks.coverage([first], a, c), 'Gap')
        self.assertEqual(checks.coverage([first, first], a, b), 'Overlap')
        self.assertEqual(checks.coverage([], a, b), 'Gap')

    def test_status(self):
        a, b = date(2026, 1, 1), date(2026, 1, 31)
        for status, end, expected in [('Pending Onboarding', None, 'Excluded'),
                ('Suspended', None, 'Hold'), ('Exited', a, 'Final month'),
                ('Left', None, 'Hold'), ('Active', None, 'Active'), ('Left', date(2025, 12, 31), 'Excluded')]:
            self.assertEqual(checks.employment(frappe._dict(status=status, relieving_date=end), a, b), expected)

    def test_money(self):
        self.assertFalse(checks.compare({'net_pay': 30.01}, {'net_pay': 30.01001}))
        self.assertEqual(checks.compare({'net_pay': 30.01}, {'net_pay': 30}), {'net_pay': -0.01})


class ReadinessIntegration(FrappeTestCase):
    def setUp(self):
        self.f = test_payroll.TestPayroll(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.emp = self.f._employee_with_payroll()
        self.owner = self.f.company.name
        self.month = str(self.f.period_start)[:7]
        self.site = patch.object(checks, 'site_company', return_value=self.owner)
        self.site.start()
        self.addCleanup(self.site.stop)

    def test_month_end(self):
        before = frappe.db.count('Salary Slip')
        data = checks.dashboard(self.month)
        self.assertEqual(frappe.db.count('Salary Slip'), before)
        row = data['rows'][0]
        self.assertFalse(row.errors, row.errors)
        self.assertGreater(row.expected['net_pay'], 0)
        with patch.object(checks, 'strict', return_value=True):
            entry = self.f._payroll_entry()
            entry.generate_salary_slips()
            data = checks.dashboard(self.month)
            self.assertFalse(data['issues'])
            row = data['rows'][0]
            self.assertEqual(row.match, 'Matched', row.differences)
            original = row.actual['net_pay']
            frappe.db.set_value('Salary Slip', row.slip, 'net_pay', original + 1)
            with self.assertRaises(frappe.ValidationError):
                entry.submit_payroll()
            frappe.db.set_value('Salary Slip', row.slip, 'net_pay', original)
            entry.submit_payroll()
            entry.mark_paid_and_lock()
            self.assertEqual(entry.reload().status, 'Paid/Locked')

    def test_blockers(self):
        day = frappe.db.get_value('Attendance', {'employee': self.emp.name}, 'attendance_date')
        frappe.db.delete('Attendance', {'employee': self.emp.name, 'attendance_date': day})
        frappe.db.set_value('Employee', self.emp.name, 'custom_sr_status', 'Suspended')
        frappe.db.delete('Salary Structure Assignment', {'employee': self.emp.name})
        frappe.db.delete('Employee Payroll Profile', {'employee': self.emp.name})
        row = checks.dashboard(self.month)['rows'][0]
        self.assertEqual(row.state, 'Hold')
        self.assertEqual(row.missing, [str(day)])
        self.assertGreaterEqual(len(row.errors), 4)
        entry = frappe._dict(company=self.owner, start_date=self.f.period_start, end_date=self.f.period_end)
        self.assertFalse(checks.blockers(entry, [self.emp.name]))
        with patch.object(checks, 'strict', return_value=True):
            self.assertTrue(checks.blockers(entry, [self.emp.name]))

    def test_access(self):
        for month in ('2026-13', '2026-00', '', None, ['2026-01']):
            with self.assertRaises(frappe.ValidationError):
                checks.dashboard(month)
        frappe.set_user('Guest')
        try:
            with self.assertRaises(frappe.PermissionError):
                checks.dashboard(self.month)
        finally:
            frappe.set_user('Administrator')

    def test_bank_transfer_and_month_cutoff(self):
        profile = frappe.db.get_value('Employee Payroll Profile', {'employee': self.emp.name})
        frappe.db.set_value('Employee Payroll Profile', profile, 'payment_mode', 'Bank Transfer')
        row = checks.dashboard(self.month)['rows'][0]
        self.assertEqual(row.bank, 'Check')
        self.assertIn('Missing bank account', row.errors)
        self.assertTrue(row.expected)
        with patch.object(checks, 'today', return_value=self.f.period_start):
            row = checks.dashboard(self.month)['rows'][0]
            self.assertFalse(row.dates_checked)
            self.assertFalse(row.missing)
            self.assertIsNone(row.expected)

    def test_closed_and_duplicate_slips(self):
        entry = self.f._payroll_entry()
        entry.generate_salary_slips()
        data = checks.dashboard(self.month)
        row = data['rows'][0]
        self.assertTrue(row.closed)
        saved = frappe.get_doc('Salary Slip', row.slip)
        first = saved.earnings[0]
        frappe.db.set_value(first.doctype, first.name, 'amount', first.amount + 0.01)
        row = checks.dashboard(self.month)['rows'][0]
        self.assertEqual(row.match, 'Variance')
        self.assertTrue(row.differences['components'])
        frappe.db.set_value('Salary Slip', row.slip, 'status', 'Cancelled')
        data = checks.dashboard(self.month)
        self.assertTrue(data['issues'])
        self.assertEqual(data['rows'][0].match, 'Missing')


class RuleEdgeCases(TestCase):
    def test_split_esi_rule_uses_weighted_amount(self):
        slip = frappe._dict(calculation_snapshot={'rules': [
            {'amount': 100, 'effective_segments': [
                {'template_code': 'ESI_EMPLOYEE', 'amount': 90},
                {'template_code': 'ESI_EMPLOYEE', 'amount': 110}]},
            {'amount': 400, 'template_code': 'ESI_EMPLOYER'}]})
        self.assertEqual(checks.amounts(slip)['esi_employee'], 100)
        self.assertEqual(checks.amounts(slip)['esi_employer'], 400)

    def test_duplicate_and_excluded(self):
        row = frappe._dict(employee='emp', errors=[], warnings=[], state='Active')
        slip = frappe._dict(employee='emp')
        with patch('frappe.get_all', side_effect=[[slip, slip], []]):
            checks.reconcile([row], 'Owner', '2026-11-01', '2026-11-30')
        self.assertEqual(row.match, 'Duplicate')
        self.assertEqual(row.result, 'Blocked')

    def test_leave_holiday_off_and_half_day(self):
        days = [date(2024, 2, n) for n in range(19, 26)]
        work = frappe._dict(work_schedule='A', from_date=days[0])
        schedule = frappe._dict(schedule_days=[], cycle_length_weeks=1)
        leave = {str(days[1]): {'paid': 1}, str(days[2]): {'lwp': 1}, str(days[3]): {'paid': .5}}
        def effective(emp, day, context):
            return frappe._dict(is_working_day=day.weekday()<5)
        with patch.object(checks.gateway, 'get_doc', return_value=schedule), \
             patch.object(checks.engine, '_holiday_dates', return_value={days[0]}), \
             patch.object(checks.engine, '_leave_map', return_value=leave), \
             patch.object(checks, 'effective_day', side_effect=effective):
            self.assertEqual(checks.missing_days('emp', work, days[0], days[-1], {days[4]}), [str(days[3])])

    def test_settings_are_opt_in(self):
        for flag in [None, 0, 1]:
            with patch.object(checks, 'settings_for', return_value={'payroll_checks':flag}):
                self.assertEqual(checks.strict('Owner'), bool(flag))

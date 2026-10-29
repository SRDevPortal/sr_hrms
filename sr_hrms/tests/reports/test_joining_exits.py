import unittest
from unittest.mock import patch

import frappe
from frappe.utils import getdate, today, add_days
from sr_hrms.sr_hrms.report.employee_joining_and_exits_hro import employee_joining_and_exits_hro as report
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user, assign_company


class EventCounts(unittest.TestCase):
    def test_boundaries_pending_future_and_same_period_exit(self):
        def employee(name, status, joined, exited=None):
            return frappe._dict(name=name, status=status, current_company_joining_date=joined,
                                relieving_date=exited, full_name=name, company='A')
        rows = [employee('both', 'Exited', '2026-10-01', '2026-10-29'),
                employee('pending', 'Pending Onboarding', '2026-10-05'),
                employee('future', 'Active', '2026-10-31'),
                employee('old', 'Exited', '2025-01-01', '2026-10-01'),
                employee('planned', 'Active', '2025-01-01', '2026-10-20')]
        result = report.employment_events(rows + [rows[0]], getdate('2026-10-01'),
                                          getdate('2026-10-31'), getdate('2026-10-29'))
        self.assertEqual({(r['employee'], r['event']) for r in result},
                         {('both', 'Joined'), ('both', 'Exited'), ('old', 'Exited')})
        self.assertEqual(len(result), 3)


class ReportAccess(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.a, self.b = create_company('Join Report A'), create_company('Join Report B')
        self.employee = create_employee(self.a, create_company_masters(self.a),
                                        current_company_joining_date=today())
        create_employee(self.b, create_company_masters(self.b), current_company_joining_date=today())
        self.hr = create_user('HR HRO')
        assign_company(self.hr, self.a)
        frappe.clear_cache(user=self.hr.name)

    def tearDown(self):
        frappe.set_user('Administrator')

    def test_company_scope_filters_and_totals(self):
        frappe.set_user(self.hr.name)
        filters = dict(company=self.a.name, from_date=today(), to_date=today())
        _, rows, _, _, summary = report.execute(filters)
        self.assertEqual([r['employee'] for r in rows], [self.employee.name])
        self.assertEqual([r['value'] for r in summary], [1, 0])
        self.assertEqual(report.execute(dict(filters, event='Exited'))[1], [])
        self.assertEqual(report.execute(dict(filters, department='no-such-department'))[1], [])
        with self.assertRaises(frappe.PermissionError):
            report.execute(dict(filters, company=self.b.name))
        with self.assertRaises(frappe.ValidationError):
            report.execute(dict(filters, from_date=add_days(today(), 1)))

    def test_employee_cannot_query_report(self):
        frappe.set_user(self.hr.name)
        with patch.object(report, 'effective_roles', return_value={'Employee HRO'}):
            with self.assertRaises(frappe.PermissionError):
                report.execute(dict(company=self.a.name, from_date=today(), to_date=today()))

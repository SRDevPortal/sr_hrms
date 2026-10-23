"""Comp-off boundary regressions against the migrated native schema."""
from unittest.mock import patch

import frappe
from frappe.utils import add_days, today

from sr_hrms.services import employee_gateway
from sr_hrms.services.payroll import (
    consume_comp_off, expire_comp_off_entries, get_comp_off_summary,
    restore_comp_off_usage,
)
from sr_hrms.tests.leave import test_comp_off_balance as balance
from sr_hrms.tests.attendance import test_comp_off_request as requests
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_comp_off_attendance


class TestCompOffEdges(FrappeTestCase):
    def setUp(self):
        self.fixture = balance.TestCompOffBalance(methodName='runTest')
        self.fixture.setUp()
        self.employee, self.company = self.fixture.employee, self.fixture.company

    def spend(self, day, amount):
        return consume_comp_off(self.employee.name, self.company.name, day, amount,
                                'Employee', self.employee.name)

    def summary(self, day=None):
        return get_comp_off_summary(self.employee.name, self.company.name, day)

    def test_expiry_day_is_available_next_day_is_not(self):
        self.fixture.credit(today(), today())
        self.assertEqual(self.summary().balance, 1)
        self.assertEqual(self.summary(add_days(today(), 1)).balance, 0)
        self.assertEqual(len(self.spend(today(), .5)), 1)

    def test_future_credit_cannot_fund_earlier_leave(self):
        self.fixture.credit(add_days(today(), 1), add_days(today(), 10))
        with self.assertRaises(frappe.ValidationError):
            self.spend(today(), 1)
        self.assertEqual(self.summary().balance, 0)

    def test_invalid_consumption_amount_is_rejected(self):
        self.fixture.credit(today(), add_days(today(), 10))
        for amount in (0, -1, 'invalid', float('nan'), float('inf')):
            with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
                self.spend(today(), amount)
        self.assertEqual(self.summary().balance, 1)

    def test_insufficient_balance_does_not_partially_consume(self):
        self.fixture.credit(today(), add_days(today(), 10))
        with self.assertRaises(frappe.ValidationError):
            self.spend(today(), 1.5)
        self.assertEqual(self.summary().balance, 1)

    def test_expiry_scheduler_repeated_after_partial_use(self):
        credit = self.fixture.credit(add_days(today(), -5), add_days(today(), -1))
        self.spend(add_days(today(), -2), .5)
        expire_comp_off_entries(today())
        expire_comp_off_entries(today())
        entries = frappe.get_all('Comp Off Ledger Entry', filters={
            'against_entry': credit.name, 'transaction_type': 'Expired'}, pluck='comp_off_days')
        self.assertEqual(entries, [.5])
        self.assertEqual(self.summary().used, .5)
        self.assertEqual(self.summary().expired, .5)

    def test_restore_after_scheduler_expiry_never_revives_expired_balance(self):
        self.fixture.credit(add_days(today(), -5), add_days(today(), -1))
        self.spend(add_days(today(), -2), .5)
        expire_comp_off_entries(today())
        for _ in range(2):
            restore_comp_off_usage(self.employee.name, self.company.name, today(),
                                   'Employee', self.employee.name)
        self.assertEqual(self.summary().balance, 0)
        self.assertEqual(self.summary().expired, 1)
        self.assertEqual(self.summary().used, 0)

    def test_cancel_pending_future_leave_restores_once(self):
        self.fixture.credit(today(), add_days(today(), 10))
        doc = self.fixture.application(add_days(today(), 2), add_days(today(), 2))
        doc.submit_for_approval()
        self.assertEqual(self.summary().reserved, 1)
        doc.cancel_application('Plans changed')
        self.assertEqual(self.summary().balance, 1)
        self.assertEqual(self.summary().reserved, 0)

    def test_comp_off_cannot_be_spent_on_unpaid_leave(self):
        self.fixture.credit(today(), add_days(today(), 10))
        leave_type = employee_gateway.get_doc(dict(doctype='Leave Type', company=self.company.name,
            leave_type_name='Unpaid comp test ' + frappe.generate_hash(length=10),
            is_leave_without_pay=1)).insert()
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc(dict(doctype='Leave Application', employee=self.employee.name,
                leave_type=leave_type.name, from_date=today(), to_date=today(),
                reason='Must not lose both salary and comp-off', use_comp_off=1)).insert()
        self.assertEqual(self.summary().balance, 1)

    def test_half_day_leave_reserves_half_and_approval_does_not_spend_twice(self):
        self.fixture.credit(today(), add_days(today(), 10))
        doc = self.fixture.application(add_days(today(), 1), add_days(today(), 1))
        frappe.db.set_value('Leave Type', doc.leave_type, 'allow_half_day', 1)
        doc.half_day = 1
        doc.half_day_date = doc.from_date
        doc.save()
        doc.submit_for_approval()
        self.assertEqual(self.summary().balance, .5)
        self.assertEqual(self.summary().reserved, .5)
        doc.approve()
        self.assertEqual(self.summary().balance, .5)
        self.assertEqual(doc.paid_leave_days, .5)
        self.assertEqual(doc.unpaid_leave_days, 0)
        doc.cancel_application('Cancel half-day leave')
        self.assertEqual(self.summary().balance, 1)


class TestCompOffRequestEdges(FrappeTestCase):
    def test_workflow_ignores_unsaved_values_and_repeated_decisions(self):
        create_comp_off_attendance(self.employee)
        doc = self.request()
        saved_reason = doc.reason
        doc.reason = 'Unsaved request'
        doc.submit_for_approval()
        self.assertEqual(doc.reason, saved_reason)
        with self.assertRaises(frappe.ValidationError):
            doc.reject('   ')
        doc.comp_off_days = .5
        doc.approve()
        self.assertEqual(doc.comp_off_days, 1)
        with self.assertRaises(frappe.ValidationError):
            doc.approve()
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 1)
        with self.assertRaises(frappe.ValidationError):
            doc.cancel_request('   ')
        doc.cancel_request('Work decision corrected')
        with self.assertRaises(frappe.ValidationError):
            doc.cancel_request('Repeat')
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 0)

    def setUp(self):
        self.fixture = requests.TestCompOffRequest(methodName='runTest')
        self.fixture.setUp()
        self.employee, self.company = self.fixture.employee, self.fixture.company
        self.addCleanup(self.fixture.tearDown)

    def request(self, amount=1, day=None):
        return employee_gateway.get_doc(dict(doctype='Holiday Work Request',
            employee=self.employee.name, work_date=day or today(),
            comp_off_days=amount, reason='Comp-off boundary test')).insert()

    def test_invalid_request_amounts_rejected(self):
        for amount in (0, -1, .25, 1.5):
            with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
                self.request(amount)

    def test_future_request_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self.request(day=add_days(today(), 1))

    def test_manager_mark_requires_explicit_work_date(self):
        from sr_hrms.api.comp_off_manager import take_action
        with patch('sr_hrms.api.comp_off_manager.allowed_company', return_value=self.company.name):
            with self.assertRaises(frappe.ValidationError):
                take_action('mark', employee=self.employee.name, days=1, reason='Missing date')

    def test_hours_boundary_and_repeated_approval(self):
        attendance = create_comp_off_attendance(self.employee, hours=3.99)
        doc = self.request(.5)
        doc.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):
            doc.approve()
        attendance.working_hours = 4
        attendance.save(ignore_permissions=True)
        doc.reload()
        doc.approve()
        doc.reload()
        self.assertEqual(doc.comp_off_days, .5)
        with self.assertRaises(frappe.ValidationError):
            doc.approve()
        self.assertEqual(frappe.db.count('Comp Off Ledger Entry', {'reference_name': doc.name}), 1)

    def test_full_day_rejected_for_half_day_work(self):
        create_comp_off_attendance(self.employee, hours=7.99)
        doc = self.request()
        doc.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):
            doc.approve()

    def test_cancel_credit_with_pending_reservation_is_blocked(self):
        create_comp_off_attendance(self.employee)
        doc = self.request()
        doc.submit_for_approval()
        doc.approve()
        doc.reload()
        consume_comp_off(self.employee.name, self.company.name, add_days(today(), 1), .5,
                         'Employee', self.employee.name)
        with self.assertRaises(frappe.ValidationError):
            doc.cancel_request('Cannot revoke reserved credit')
        self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, 'status'), 'Approved')

    def test_historical_fractional_credit_can_be_cancelled(self):
        create_comp_off_attendance(self.employee)
        doc = self.request()
        doc.submit_for_approval()
        doc.approve()
        doc.reload()
        # The previous release accepted any positive quantity. A new-input
        # restriction must not prevent reversal of a migrated unused credit.
        frappe.db.set_value(doc.doctype, doc.name, 'comp_off_days', .25)
        frappe.db.set_value('Comp Off Ledger Entry', doc.comp_off_ledger_entry, 'comp_off_days', .25)
        doc.reload()
        doc.work_date = str(doc.work_date)  # Browser JSON uses a string date.
        doc.cancel_request('Reverse historical quarter-day credit')
        self.assertEqual(doc.status, 'Cancelled')
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 0)

    def test_cancel_and_recredit_same_date(self):
        create_comp_off_attendance(self.employee)
        doc = self.request()
        doc.submit_for_approval()
        doc.approve()
        doc.reload()
        doc.cancel_request('Correcting the request')
        replacement = self.request()
        replacement.submit_for_approval()
        replacement.approve()
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 1)

    def test_automation_replays_once_and_preserves_rejection(self):
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        attendance = create_comp_off_attendance(self.employee)
        # Workflow enabled now; the historical work date has no policy version.
        workflow = frappe._dict(attendance_benefit_workflow='Create for HR Approval')
        policies = iter([None, workflow])
        with patch('sr_hrms.services.hr_policy.policy_for',
                   side_effect=lambda *args: next(policies, None)):
            sync_attendance_benefit(attendance)
        rows = frappe.get_all('Holiday Work Request', filters={'employee': self.employee.name}, pluck='name')
        self.assertEqual(len(rows), 1)
        doc = frappe.get_doc('Holiday Work Request', rows[0])
        self.assertEqual(doc.status, 'Pending Approval')
        doc.reject('HR rejected this extra work')
        policies = iter([None, workflow])
        with patch('sr_hrms.services.hr_policy.policy_for', side_effect=lambda *args: next(policies, None)):
            sync_attendance_benefit(attendance)
        self.assertEqual(frappe.db.count('Holiday Work Request', {'employee': self.employee.name}), 1)
        self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, 'status'), 'Rejected')


class TestCompOffAutomation(FrappeTestCase):
    def setUp(self):
        from sr_hrms.tests.leave.test_policy_settlement import TestPolicySettlement
        self.fixture = TestPolicySettlement(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def test_automatic_approval_and_replay_credit_once(self):
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        f = self.fixture
        f.version(attendance_benefit_workflow='Automatic Approval')
        attendance = create_comp_off_attendance(f.employee, f.start, hours=8)
        sync_attendance_benefit(attendance)
        requests = frappe.get_all('Holiday Work Request', filters={'employee': f.employee.name}, fields=['name', 'status'])
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].status, 'Approved')
        self.assertEqual(frappe.db.count('Comp Off Ledger Entry', {'reference_name': requests[0].name}), 1)

    def test_automatic_half_day_and_insufficient_hours(self):
        f = self.fixture
        f.version(attendance_benefit_workflow='Automatic Approval')
        attendance = create_comp_off_attendance(f.employee, f.start, hours=3.99)
        self.assertFalse(frappe.db.exists('Holiday Work Request', {'employee': f.employee.name}))
        attendance.working_hours = 4
        attendance.save(ignore_permissions=True)
        request = frappe.get_doc('Holiday Work Request', {'employee': f.employee.name})
        self.assertEqual(request.status, 'Approved')
        self.assertEqual(request.comp_off_days, .5)

    def test_manual_policy_does_not_generate_request(self):
        f = self.fixture
        f.version()
        create_comp_off_attendance(f.employee, f.start)
        self.assertFalse(frappe.db.exists('Holiday Work Request', {'employee': f.employee.name}))

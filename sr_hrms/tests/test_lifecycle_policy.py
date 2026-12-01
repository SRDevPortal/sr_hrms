import json
import unittest
from unittest.mock import patch

import frappe
from frappe.utils import add_days, today
from sr_hrms.services import lifecycle_policy as p, employee_gateway as g
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user, assign_company


class NoticeMathTests(unittest.TestCase):
    def test_calendar_and_waiver_boundaries(self):
        for start, waived, amount in [('2026-11-11', 0, 5000), ('2026-11-11', 4, 3000),
                                      ('2026-11-11', 10, 0), ('2026-11-01', 0, 0),
                                      ('2026-12-01', 0, 15000)]:
            with self.subTest(start=start, waived=waived):
                self.assertEqual(p.notice_math(30, start, '2026-11-30', waived, 15000, 'Fixed 30')['amount'], amount)

    def test_calendar_divisor_leap_month_and_rounding(self):
        self.assertEqual(p.notice_math(30, '2024-03-01', '2024-02-29', 1, 15000, 'Calendar days in exit month')['amount'], 15000)
        self.assertEqual(p.notice_math(30, '2026-03-01', '2026-02-28', 2, 15000, 'Calendar days in exit month')['amount'], 15000)
        self.assertEqual(p.notice_math(30, '2026-11-02', '2026-11-30', 0, 10000, 'Fixed 30')['amount'], 333.33)

    def test_invalid_inputs(self):
        for start, waived, basic, divisor in [('2026-12-02', 0, 15000, 'Fixed 30'),
            ('2026-11-11', -1, 15000, 'Fixed 30'), ('2026-11-11', 11, 15000, 'Fixed 30'),
            ('2026-11-11', 0, -1, 'Fixed 30'), ('2026-11-11', 0, 'NaN', 'Fixed 30'),
            ('2026-11-11', 0, 15000, 'Unknown')]:
            with self.subTest(start=start, waived=waived, basic=basic, divisor=divisor):
                with self.assertRaises(frappe.ValidationError):
                    p.notice_math(30, start, '2026-11-30', waived, basic, divisor)


class LifecycleIntegrationTests(FrappeTestCase):
    def setUp(self):
        frappe.set_user('Administrator')
        self.company = create_company('Lifecycle')
        self.masters = create_company_masters(self.company)
        self.employee = create_employee(self.company, self.masters)

    def configure(self, **values):
        cfg = dict(lifecycle_effective_from='2020-01-01', training_enabled=1,
                   training_designation=self.masters.designation.name, training_days=5,
                   notice_buyout_enabled=1, notice_required_days=30, notice_divisor='Fixed 30')
        cfg.update(values)
        for key, value in cfg.items():
            self.company.set('custom_sr_' + key, value)
        self.company.save(ignore_permissions=True)

    def exit(self, **values):
        return g.get_doc(dict(doctype='Employee Separation', employee=self.employee.name,
            last_working_date=add_days(today(), -1), reason='Synthetic notice case', **values))

    def test_disabled_default_preserves_manual_settlement(self):
        doc = self.exit(settlement_items=[dict(description='Manual notice recovery', category='Deduction', amount=123, notes='Approved evidence')]).insert()
        self.assertFalse(doc.custom_sr_notice_snapshot)
        self.assertEqual(doc.net_payable, -123)
        self.assertIsNone(p.enroll(self.employee.name))

    def test_old_exit_not_retroactively_enrolled(self):
        doc = self.exit().insert()
        self.configure()
        doc.custom_sr_notice_snapshot = '{"required":1}'
        doc.save()
        self.assertFalse(doc.custom_sr_notice_snapshot)
        self.assertEqual(doc.net_payable, 0)

    def test_notice_snapshot_recalculation_waiver_and_tamper(self):
        self.configure()
        end = add_days(today(), -1)
        with patch.object(p, 'monthly_basic', return_value=(15000, None)):
            doc = self.exit(custom_sr_notice_start=add_days(end, -19)).insert()
            self.assertEqual(doc.custom_sr_notice_amount, 5000)
            self.assertEqual(doc.total_deductions, 5000)
            self.configure(notice_required_days=60)
            doc.custom_sr_notice_snapshot = '{}'
            doc.custom_sr_notice_amount = 1
            doc.custom_sr_notice_waived_days = 4
            doc.custom_sr_notice_waiver_reason = 'Approved family emergency'
            doc.save(); doc.reload()
            self.assertEqual(json.loads(doc.custom_sr_notice_snapshot)['required'], 30)
            self.assertEqual(doc.net_payable, -3000)
            doc.save()
            self.assertEqual(doc.total_deductions, 3000)

    def test_notice_missing_start_blocks_approval_readiness(self):
        self.configure()
        doc = self.exit().insert()
        with self.assertRaises(frappe.ValidationError): p.require_notice_ready(doc)

    def test_cancel_retains_estimate_without_requiring_active_salary(self):
        self.configure()
        with patch.object(p, 'monthly_basic', return_value=(15000, None)):
            doc = self.exit(custom_sr_notice_start=add_days(today(), -20)).insert()
        with patch.object(p, 'monthly_basic', side_effect=frappe.ValidationError('Assignment retired')):
            doc.cancel_exit()
        self.assertEqual(doc.reload().status, 'Cancelled')
        self.assertEqual(doc.custom_sr_notice_amount, 5000)

    def test_snapshot_effective_date_cannot_be_bypassed_by_editing_lwd(self):
        self.configure(lifecycle_effective_from=add_days(today(), -1))
        doc = self.exit().insert()
        doc.last_working_date = add_days(today(), -2)
        with self.assertRaises(frappe.ValidationError): doc.save()

    def test_notice_waiver_needs_reason_and_cannot_exceed_shortfall(self):
        self.configure()
        for days, reason in [(1, ''), (31, 'Too many'), (-1, 'Negative')]:
            with self.subTest(days=days):
                doc = self.exit(custom_sr_notice_start=add_days(today(), -20),
                    custom_sr_notice_waived_days=days, custom_sr_notice_waiver_reason=reason)
                with self.assertRaises(frappe.ValidationError): doc.insert()

    def test_missing_basic_blocks_recovery_but_full_notice_needs_no_basic(self):
        self.configure()
        doc = self.exit(custom_sr_notice_start=add_days(today(), -20))
        with self.assertRaisesRegex(frappe.ValidationError, 'active salary assignment'): doc.insert()
        doc = self.exit(custom_sr_notice_start=add_days(today(), -30)).insert()
        self.assertEqual(doc.custom_sr_notice_amount, 0)

    def test_duplicate_manual_notice_rejected(self):
        self.configure()
        doc = self.exit(settlement_items=[dict(description='Notice recovery', category='Deduction', amount=100, notes='duplicate')])
        with self.assertRaisesRegex(frappe.ValidationError, 'double recovery'): doc.insert()

    def test_training_idempotent_snapshot_complete_and_lock(self):
        self.configure()
        name = p.enroll_training(self.employee.name)
        self.assertEqual(name, p.enroll_training(self.employee.name))
        doc = frappe.get_doc('HR Employee Training', name)
        self.assertEqual(doc.duration_days, 5)
        self.assertEqual(str(doc.end_date), str(add_days(doc.start_date, 4)))
        self.configure(training_days=10)
        doc.reload(); self.assertEqual(doc.duration_days, 5)
        doc.finish('Completed', 'Mock-call review completed')
        self.assertEqual(doc.reload().status, 'Completed')
        self.assertEqual(doc.completed_by, 'Administrator')
        with self.assertRaises(frappe.ValidationError): doc.finish('Completed', 'again')
        doc.review_notes = 'Rewrite evidence'
        with self.assertRaises(frappe.ValidationError): doc.save()
        with self.assertRaises(frappe.ValidationError): frappe.delete_doc(doc.doctype, doc.name)

    def test_training_early_completion_and_cancel(self):
        self.configure()
        employee = create_employee(self.company, self.masters, original_joining_date=today(), current_company_joining_date=today())
        name = frappe.db.get_value('HR Employee Training', {'employee': employee.name}, 'name')
        self.assertTrue(name, 'Activation hook should create the training record')
        doc = frappe.get_doc('HR Employee Training', name)
        with self.assertRaises(frappe.ValidationError): doc.finish('Completed', 'Too early')
        doc.finish('Cancelled', 'Incorrect joining record')
        self.assertEqual(doc.reload().status, 'Cancelled')

    def test_training_employee_denied_and_other_company_hr_denied(self):
        self.configure()
        user = create_user('Employee HRO'); assign_company(user, self.company)
        frappe.set_user(user.name)
        with self.assertRaises(frappe.PermissionError): p.enroll_training(self.employee.name)
        frappe.set_user('Administrator')
        other = create_company('Other lifecycle')
        hr = create_user('HR HRO'); assign_company(hr, other)
        frappe.set_user(hr.name)
        with self.assertRaises(frappe.PermissionError): p.enroll_training(self.employee.name)

    def test_training_hr_access_and_self_review_guard(self):
        self.configure()
        hr = create_user('HR HRO'); assign_company(hr, self.company)
        frappe.set_user(hr.name)
        name = p.enroll_training(self.employee.name)
        doc = frappe.get_doc('HR Employee Training', name)
        self.assertTrue(frappe.has_permission(doc.doctype, 'read', doc))
        frappe.set_user('Administrator')
        frappe.db.set_value('Employee', self.employee.name, 'user_id', hr.name)
        frappe.set_user(hr.name)
        with self.assertRaises(frappe.PermissionError): doc.finish('Completed', 'Self review')
        frappe.set_user('Administrator')
        frappe.db.set_value('Employee', self.employee.name, 'user_id', None)
        frappe.set_user(hr.name)
        doc.finish('Completed', 'Independent HR review')
        self.assertEqual(doc.reload().completed_by, hr.name)

    def test_training_cannot_forge_completion_or_duration(self):
        self.configure()
        doc = frappe.get_doc('HR Employee Training', p.enroll_training(self.employee.name))
        doc.status = 'Completed'
        doc.completed_by = 'Administrator'
        doc.flags.training_action = True
        doc.save()
        self.assertEqual(doc.reload().status, 'In Progress')
        self.assertFalse(doc.completed_by)
        doc.duration_days = 1
        with self.assertRaises(frappe.ValidationError): doc.save()

    def test_training_effective_date_and_designation_filter(self):
        self.configure(lifecycle_effective_from=today())
        self.assertIsNone(p.enroll(self.employee.name))
        self.configure(training_designation=create_company_masters(self.company).designation.name)
        self.assertIsNone(p.enroll(self.employee.name))

    def test_invalid_configuration(self):
        for changes in [dict(training_days=0), dict(notice_required_days=0), dict(notice_divisor='Wrong'), dict(lifecycle_effective_from=None)]:
            with self.subTest(changes=changes):
                with self.assertRaises(frappe.ValidationError): self.configure(**changes)

    def test_real_salary_to_final_settlement_and_approval_lock(self):
        from sr_hrms.tests.payroll.test_payroll import TestPayroll
        fixture = TestPayroll()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.company, self.masters = fixture.company, fixture.masters
        self.configure(training_enabled=0)
        employee = fixture._employee_with_payroll()
        end = fixture.period_end
        doc = g.get_doc(dict(doctype='Employee Separation', employee=employee.name,
            last_working_date=end, reason='Synthetic final settlement',
            custom_sr_notice_start=add_days(end, -19))).insert()
        self.assertEqual(doc.custom_sr_notice_basic, 50000)
        self.assertEqual(doc.custom_sr_notice_amount, 16666.67)
        doc.start_clearance()
        for task in doc.clearance_tasks: task.completed = 1
        doc.save(); doc.finish_clearance()
        entry = fixture._payroll_entry()
        slips = entry.generate_salary_slips()
        entry.submit_payroll()
        doc.salary_slip = slips[0]
        doc.save()
        self.assertAlmostEqual(doc.net_payable, doc.salary_due - 16666.67, places=2)
        doc.approve_settlement()
        self.assertEqual(doc.reload().status, 'Settlement Approved')
        doc.custom_sr_notice_waived_days = 10
        doc.custom_sr_notice_waiver_reason = 'Tamper after approval'
        with self.assertRaises(frappe.ValidationError): doc.save()
        doc.reload()
        self.assertEqual(doc.custom_sr_notice_amount, 16666.67)
        doc.withdraw_approval()
        doc.custom_sr_notice_waived_days = 10
        doc.custom_sr_notice_waiver_reason = 'Reviewed full waiver'
        doc.save(); doc.approve_settlement()
        self.assertEqual(doc.reload().custom_sr_notice_amount, 0)

"""Transactional regression coverage for effective work-day benefits."""
from unittest.mock import patch
import frappe
from frappe.utils import add_days, getdate
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_policy_settlement import TestPolicySettlement as Fixture
from sr_hrms.tests.shared.factories import create_comp_off_attendance
from sr_hrms.services import employee_gateway
from sr_hrms.services.hr_policy import comp_expiry, compensation_rule, additional_compensation


class TestConfigurableBenefits(FrappeTestCase):
    def setUp(self):
        self.fixture = Fixture(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def request(self, days=1):
        f = self.fixture
        if not frappe.db.exists('Attendance', {'employee': f.employee.name, 'attendance_date': f.start}):
            create_comp_off_attendance(f.employee, f.start, hours=8 if days == 1 else 4)
        doc = employee_gateway.get_doc(dict(doctype='Holiday Work Request',
            employee=f.employee.name, work_date=f.start, comp_off_days=days,
            reason='Policy regression')).insert()
        doc.submit_for_approval()
        return doc

    def test_expiry_days_and_exclusive_boundary(self):
        f = self.fixture
        for duration in (30, 60):
            for inclusive in (0, 1):
                with patch('sr_hrms.services.hr_policy.policy_for', return_value=frappe._dict(
                        comp_off_expiry_mode='Days', comp_off_days=duration, expiry_inclusive=inclusive)):
                    self.assertEqual(getdate(comp_expiry(f.company.name, f.start)),
                        getdate(add_days(f.start, duration - (not inclusive))))

    def test_no_expiry_credit_is_persisted_and_duplicate_blocked(self):
        f = self.fixture
        f.version(comp_off_expiry_mode='No Expiry')
        doc = self.request()
        doc.approve()
        doc.reload()
        self.assertIsNone(doc.expiry_date)
        entry = frappe.get_doc('Comp Off Ledger Entry', doc.comp_off_ledger_entry)
        self.assertIsNone(entry.expiry_date)
        self.assertEqual(entry.comp_off_days, 1)
        other = self.request()
        with self.assertRaises(frappe.ValidationError):
            other.approve()
        from sr_hrms.services.payroll import (consume_comp_off, get_comp_off_summary,
            expire_comp_off_entries, restore_comp_off_usage)
        future = add_days(f.start, 400)
        consume_comp_off(f.employee.name, f.company.name, f.start, .5, doc.doctype, doc.name)
        expire_comp_off_entries(future)
        expire_comp_off_entries(future)
        self.assertEqual(get_comp_off_summary(f.employee.name, f.company.name, future).balance, .5)
        restore_comp_off_usage(f.employee.name, f.company.name, f.start, doc.doctype, doc.name)
        restore_comp_off_usage(f.employee.name, f.company.name, f.start, doc.doctype, doc.name)
        self.assertEqual(get_comp_off_summary(f.employee.name, f.company.name, future).balance, 1)

    def test_three_times_pay_full_day_and_frozen_snapshot(self):
        f = self.fixture
        f.version(weekly_off_benefit='Double pay', total_pay_multiplier=3)
        doc = self.request()
        doc.approve()
        doc.reload()
        self.assertEqual(doc.extra_pay_amount, 2000)
        self.assertEqual(doc.approved_pay_multiplier, 3)
        self.assertEqual(doc.benefit_event, 'Weekly Off')
        self.assertIn('2000 additional pay', doc.benefit_calculation)
        self.assertFalse(doc.comp_off_ledger_entry)
        with patch('sr_hrms.services.holiday_benefits.resolved_benefit', side_effect=AssertionError('Must not recalculate')):
            from sr_hrms.services.holiday_benefits import add_double_pay
            slip = frappe.new_doc('Salary Slip')
            slip.employee = f.employee.name
            slip.company = f.company.name
            slip.start_date = f.start
            slip.end_date = f.end
            self.assertEqual(add_double_pay(slip), 2000)
            self.assertEqual(slip.earnings[0].calculation_explanation, doc.benefit_calculation)

    def test_half_day_pay_without_ordinary_wage(self):
        f = self.fixture
        f.version(weekly_off_benefit='Double pay', total_pay_multiplier=2.5, ordinary_pay_included=0)
        doc = self.request(.5)
        doc.approve()
        self.assertEqual(doc.extra_pay_amount, 1250)

    def test_no_benefit_is_rejected(self):
        self.fixture.version(weekly_off_benefit='No benefit')
        doc = self.request()
        with self.assertRaises(frappe.ValidationError):
            doc.approve()
        self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, 'status'), 'Pending Approval')

    def test_employment_overrides_and_default_inheritance(self):
        policy = frappe._dict(comp_off_benefit='Comp-off leave', weekly_off_benefit='Double pay',
            holiday_benefit='Comp-off leave', total_pay_multiplier=2, ordinary_pay_included=1,
            employment_benefits=[frappe._dict(employment_type='Contract', weekly_off_benefit='No benefit',
                holiday_benefit='Double pay', total_pay_multiplier=3)])
        self.assertEqual(compensation_rule(policy, 'Weekly Off', 'Contract').benefit, 'No benefit')
        rule = compensation_rule(policy, 'Holiday', 'Contract')
        self.assertEqual(rule.benefit, 'Double pay')
        self.assertEqual(additional_compensation(1000, .5, rule), 1000)
        self.assertEqual(compensation_rule(policy, 'Holiday', 'Other').benefit, 'Comp-off leave')
        self.assertEqual(compensation_rule(policy, 'Additional Date', 'Contract').benefit, 'Comp-off leave')

    def test_invalid_multiplier_and_duration(self):
        for values in ({'total_pay_multiplier': .5}, {'comp_off_expiry_mode': 'Days', 'comp_off_days': 0}):
            with self.assertRaises(frappe.ValidationError):
                self.fixture.version(**values)

    def test_employee_category_override_reaches_approval(self):
        f = self.fixture
        employment = f.employee.employment_type
        f.version(weekly_off_benefit='Comp-off leave', employment_benefits=[dict(
            employment_type=employment, weekly_off_benefit='Double pay', total_pay_multiplier=4)])
        doc = self.request()
        doc.approve()
        self.assertEqual(doc.extra_pay_amount, 3000)
        self.assertEqual(doc.benefit_employment_type, employment)

    def test_holiday_precedence_and_weekly_off_calendar_flag(self):
        from sr_hrms.services.holiday_benefits import work_event, eligible_off_day
        f = self.fixture
        self.request()
        assignment = employee_gateway.get_value('Work Schedule Assignment',
            {'employee': f.employee.name}, 'work_schedule')
        schedule = employee_gateway.get_doc('Work Schedule', assignment)
        calendar = employee_gateway.get_doc(dict(doctype='Holiday List',
            holiday_list_name='Policy calendar ' + frappe.generate_hash(length=8),
            company=f.company.name, from_date=f.start, to_date=f.end,
            holidays=[dict(holiday_date=f.start, description='Company holiday', weekly_off=0)])).insert()
        schedule.holiday_list = calendar.name
        schedule.save()
        self.assertEqual(work_event(f.employee.name, f.company.name, f.start), 'Holiday')
        policy = frappe._dict(eligible_holidays=0, eligible_weekly_offs=1)
        self.assertFalse(eligible_off_day(f.employee.name, f.company.name, f.start, policy))
        frappe.db.set_value('Holiday', calendar.holidays[0].name, 'weekly_off', 1)
        self.assertEqual(work_event(f.employee.name, f.company.name, f.start), 'Weekly Off')
        self.assertTrue(eligible_off_day(f.employee.name, f.company.name, f.start, policy))

    def test_company_label_changes_without_changing_route(self):
        from sr_hrms.app_launcher import brand_apps
        f = self.fixture
        apps = [dict(name='sr_hrms', title='Old', route='/hro')]
        with patch('sr_hrms.single_company.company', return_value=f.company.name):
            f.company.db_set('company_name', 'Updated Company')
            self.assertEqual(brand_apps(apps)[0], dict(name='sr_hrms', title='Updated Company', route='/hro'))

    def test_empty_install_does_not_create_a_company(self):
        from sr_hrms.setup.single_company import initialize_single_company
        with patch('sr_hrms.setup.single_company.company', return_value=None), \
                patch.dict(frappe.conf, {'sr_hrms_company': None}), \
                patch.object(employee_gateway, 'get_all', return_value=[]), \
                patch.object(employee_gateway, 'get_doc', side_effect=AssertionError('Must not invent company')):
            initialize_single_company()

    def test_first_company_setup_waits_for_commit_and_rename_notifies(self):
        from sr_hrms.setup.single_company import company_saved, finish_company_setup
        f = self.fixture
        with patch.dict(frappe.flags, {'in_test': False, 'in_install': False, 'in_migrate': False}), \
                patch.dict(frappe.conf, {'sr_hrms_company': None}), \
                patch('sr_hrms.setup.single_company.company', return_value=None), \
                patch.object(type(frappe.db.after_commit), 'add') as callback:
            company_saved(f.company)
            callback.assert_called_once_with(finish_company_setup)
        with patch.dict(frappe.flags, {'in_test': False, 'in_install': False, 'in_migrate': False}), \
                patch('sr_hrms.setup.single_company.company', return_value=f.company.name), \
                patch.object(frappe, 'publish_realtime') as publish:
            company_saved(f.company)
            publish.assert_called_once_with('sr_hrms_branding_changed', {}, after_commit=True)

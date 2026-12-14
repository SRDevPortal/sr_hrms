"""Opt-in rules exercised against the database; all fixtures are synthetic."""
from datetime import datetime, timedelta
from unittest.mock import patch
import frappe
from frappe.utils import add_days, add_months, getdate
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_optional_policies import TestOptionalPolicies
from sr_hrms.services.leave_accrual import accrue_policy
from sr_hrms.services.short_leave import credit_seconds
from sr_hrms.services.optional_work_policies import short_leave_charge


class TestShortLeavePremium(FrappeTestCase):
    def setUp(self):
        self.fixture = TestOptionalPolicies(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture.f
        self.shift, self.schedule = self.fixture.working_schedule()

    def policy(self, **values):
        options = dict(short_leave_enabled=1, sl_leave_type=self.f.leave.name, sl_long_counts='No')
        options.update(values)
        return self.f.version('Monthly Encashment', **options)

    def request(self, offset=0, minutes=90, day=None, kind='Early Departure'):
        day = getdate(day or add_days(self.f.start, offset))
        end = datetime.combine(day, datetime.min.time()) + timedelta(hours=19)
        begin = end - timedelta(minutes=minutes)
        if kind == 'Late Arrival':
            begin = datetime.combine(day, datetime.min.time()) + timedelta(hours=10)
            end = begin + timedelta(minutes=minutes)
        doc = frappe.get_doc(dict(doctype='Short Leave Request', company=self.f.company.name,
            employee=self.f.employee.name, attendance_date=day, request_type=kind,
            from_time=begin, to_time=end, reason='Synthetic short leave')).insert()
        doc.submit_for_approval()
        return doc

    def test_time_only_draft_cannot_persist_unreadable_datetime(self):
        before = frappe.db.count('Short Leave Request', {'employee': self.f.employee.name})
        doc = frappe.get_doc(dict(doctype='Short Leave Request', company=self.f.company.name,
            employee=self.f.employee.name, attendance_date=self.f.start,
            request_type='Early Departure', from_time='17:00:00', to_time='18:00:00',
            reason='Reject malformed API draft'))
        with self.assertRaisesRegex(frappe.ValidationError, 'Absence Starts'):
            doc.insert()
        self.assertEqual(frappe.db.count('Short Leave Request', {'employee': self.f.employee.name}), before)

    def test_monthly_boundary_and_exact_ninety_minutes(self):
        self.policy()
        first, second, third = self.request(), self.request(1, 89), self.request(2)
        self.assertEqual([r.deduction_days for r in (first, second, third)], [0, 0, .25])
        self.assertEqual(self.request(day=add_months(self.f.start, 1)).deduction_days, 0)
        self.assertEqual(self.request(3, 91).deduction_days, .5)

    def test_separate_free_and_quarter_day_boundaries(self):
        self.policy(sl_threshold_minutes=120,sl_free_threshold_minutes=90)
        long_first=self.request(0,91)
        self.assertEqual((long_first.allowance_used,long_first.deduction_days),(0,.25))
        first,second=self.request(1,90),self.request(2,89)
        self.assertEqual([r.deduction_days for r in (first,second)],[0,0])
        for offset,minutes,expected in [(3,90,.25),(4,91,.25),(5,120,.25),(6,121,.5)]:
            request=self.request(offset,minutes)
            self.assertEqual(request.deduction_days,expected)
            self.assertEqual(request.allowance_used,0)
        self.assertEqual(self.request(day=add_months(self.f.start,1)).deduction_days,0)

    def test_free_limit_cannot_exceed_deduction_limit(self):
        with self.assertRaises(frappe.ValidationError):
            self.policy(sl_threshold_minutes=120,sl_free_threshold_minutes=121)

    def test_paid_unpaid_split_and_cancellation_replay(self):
        self.policy(sl_free_count=0)
        self.f.allocation.db_set({'allocated_leaves': .1, 'total_allocated_leaves': .1, 'balance_leaves': .1})
        row = self.request()
        row.approve()
        self.assertAlmostEqual(row.paid_days, .1)
        self.assertAlmostEqual(row.unpaid_days, .15)
        from sr_hrms.services.payroll import _leave_map
        split = _leave_map(self.f.employee.name, self.f.start, self.f.start)[str(self.f.start)]
        self.assertAlmostEqual(split.paid, .1)
        self.assertAlmostEqual(split.lwp, .15)
        self.f.allocation.reload()
        self.assertAlmostEqual(self.f.allocation.balance_leaves, 0)
        with self.assertRaises(frappe.ValidationError): row.approve()
        row.cancel_request('Synthetic reversal')
        self.f.allocation.reload()
        self.assertAlmostEqual(self.f.allocation.balance_leaves, .1)
        with self.assertRaises(frappe.ValidationError): row.cancel_request('Replay')

    def test_free_slot_released_without_repricing_other_requests(self):
        self.policy()
        first, second, third = self.request(), self.request(1), self.request(2)
        first.reject('Not needed')
        self.assertEqual(self.request(3).deduction_days, 0)
        third.reload()
        self.assertEqual(third.deduction_days, .25)
        second.approve(); second.cancel_request('Not used')
        self.assertEqual(self.request(4).deduction_days, 0)

    def test_monthly_encashment_deducts_short_leave_once(self):
        self.policy(sl_free_count=0)
        accrue_policy(self.f.leave_policy.name)
        row = self.request(); row.approve()
        from sr_hrms.services.leave_settlement import close_month
        settlement = frappe.get_doc('Leave Monthly Settlement', close_month(self.f.allocation.name, self.f.start))
        self.assertEqual(settlement.encashed_days, 1.25)
        self.assertEqual(settlement.amount, 1250)
        with self.assertRaises(frappe.ValidationError): row.cancel_request('Month already closed')

    def test_pending_blocks_payroll_and_settlement(self):
        self.policy(); self.request()
        from sr_hrms.services.payroll import _leave_map
        from sr_hrms.services.leave_settlement import close_month
        with self.assertRaises(frappe.ValidationError): _leave_map(self.f.employee.name, self.f.start, self.f.end)
        with self.assertRaises(frappe.ValidationError): close_month(self.f.allocation.name, self.f.start)

    def test_disabled_policy_does_not_enable_short_leave(self):
        self.f.version('Carry Forward')
        with self.assertRaises(frappe.ValidationError): self.request()

    def test_long_request_counting_is_explicit_and_configurable(self):
        rules = dict(max_minutes=240, threshold=90, free_count=2, long_counts=False, short_days=.25, long_days=.5)
        self.assertEqual(short_leave_charge(91, 0, rules), (0, .5))
        rules['long_counts'] = True
        self.assertEqual(short_leave_charge(91, 0, rules), (1, .5))
        self.assertEqual(short_leave_charge(90, 2, rules), (0, .25))
        for duration in (0, -1, 241, float('nan')):
            with self.assertRaises(frappe.ValidationError): short_leave_charge(duration, 0, rules)

    def test_credit_only_approved_absence_not_actual_work_or_other_gaps(self):
        self.policy(); row = self.request(); row.approve()
        day = getdate(self.f.start)
        first = datetime.combine(day, datetime.min.time()) + timedelta(hours=10)
        last = first + timedelta(hours=7, minutes=30)
        self.assertEqual(credit_seconds(self.f.employee.name, day, first, last), 5400)
        self.assertEqual(credit_seconds(self.f.employee.name, day, first, last + timedelta(minutes=30)), 3600)
        self.assertEqual(credit_seconds(self.f.employee.name, day, None, None), 0)

    def test_sunday_premium_keeps_roster_workday_and_does_not_stack(self):
        policy = self.f.version('Carry Forward', weekday_premium_enabled=1, premium_weekdays='Sunday',
            premium_multiplier=2, premium_overlap='Highest Pay Only', comp_off_benefit='Double pay',
            holiday_benefit='Double pay', weekly_off_benefit='Double pay')
        sunday = add_days(self.f.start, (6 - getdate(self.f.start).weekday()) % 7)
        from sr_hrms.services.holiday_benefits import eligible_off_day, work_event, resolved_benefit
        self.assertEqual(work_event(self.f.employee.name, self.f.company.name, sunday), 'Additional Date')
        self.assertTrue(eligible_off_day(self.f.employee.name, self.f.company.name, sunday, policy))
        normal = resolved_benefit(self.f.company.name, 'Present', sunday, self.f.employee.name)
        self.assertEqual(normal.multiplier, 2)
        with patch('sr_hrms.services.holiday_benefits.work_event', return_value='Holiday'):
            overlap = resolved_benefit(self.f.company.name, 'Holiday HRO', sunday, self.f.employee.name)
        self.assertEqual(overlap.multiplier, 2)
        self.assertFalse(eligible_off_day(self.f.employee.name, self.f.company.name, add_days(sunday, 1), policy))

    def test_weekday_premium_disabled_preserves_working_sunday(self):
        policy = self.f.version('Carry Forward', weekday_premium_enabled=0, premium_weekdays='Sunday')
        sunday = add_days(self.f.start, (6 - getdate(self.f.start).weekday()) % 7)
        from sr_hrms.services.holiday_benefits import eligible_off_day
        self.assertFalse(eligible_off_day(self.f.employee.name, self.f.company.name, sunday, policy))

    def test_full_scheduled_week_gates_automatic_premium_and_payroll_recheck(self):
        self.f.version('Carry Forward', weekday_premium_enabled=1, premium_weekdays='Sunday',
            premium_requires_full_week=1, premium_multiplier=2, premium_overlap='Highest Pay Only',
            comp_off_benefit='Double pay', holiday_benefit='Double pay', weekly_off_benefit='Double pay',
            attendance_benefit_workflow='Automatic Approval')
        monday = add_days(self.f.start, (7 - getdate(self.f.start).weekday()) % 7)
        sunday = add_days(monday, 6)
        attendance = self.punch(sunday, minutes=540)
        filters = {'employee': self.f.employee.name, 'work_date': sunday, 'status': 'Approved'}
        self.assertEqual(frappe.db.count('Holiday Work Request', filters), 0)
        for offset in range(6): self.punch(add_days(monday, offset), minutes=540)
        self.assertEqual(frappe.db.count('Holiday Work Request', filters), 1)
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        from sr_hrms.services.premium_week import assert_payable
        sync_attendance_benefit(attendance)
        self.assertEqual(frappe.db.count('Holiday Work Request', filters), 1)
        assert_payable(self.f.employee.name, self.f.company.name, sunday)
        frappe.db.set_value('Attendance', {'employee': self.f.employee.name, 'attendance_date': monday}, 'attendance_status', 'Absent')
        with self.assertRaises(frappe.ValidationError):
            assert_payable(self.f.employee.name, self.f.company.name, sunday)

    def test_full_week_requires_sunday_configuration(self):
        with self.assertRaises(frappe.ValidationError):
            self.f.version('Carry Forward', weekday_premium_enabled=1, premium_weekdays='Saturday',
                           premium_requires_full_week=1)

    def punch(self, day, start='10:00:00', minutes=450):
        from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios
        return TestEternityScenarios.punch(self, day, start, minutes)

    def test_real_attendance_and_payroll_do_not_double_deduct(self):
        self.policy(sl_free_count=0)
        self.punch(self.f.start)
        request = self.request(); request.approve()
        row = frappe.get_doc('Attendance', {'employee': self.f.employee.name, 'attendance_date': self.f.start})
        self.assertEqual(row.attendance_status, 'Present')
        self.assertEqual(row.working_hours, 7.5)
        self.assertEqual(row.overtime_minutes, 0)
        from sr_hrms.services.payroll import calculate_employee_payroll_detail
        with patch('sr_hrms.services.payroll.get_salary_assignment_segments', return_value=[]), \
                patch('sr_hrms.services.payroll.get_active_payroll_profile', return_value=frappe._dict(pf_applicable=0, tds_applicable=0)):
            context = calculate_employee_payroll_detail(self.f.employee.name, frappe._dict(company=self.f.company.name,
                start_date=self.f.start, end_date=self.f.start))
        self.assertEqual(context['present_days'], .75)
        self.assertEqual(context['leave_without_pay_days'], .25)
        self.assertEqual(context['absent_days'], 0)
        self.assertEqual(context['payable_days'], .75)

    def test_automatic_working_sunday_benefit_is_created_once(self):
        self.f.version('Carry Forward', weekday_premium_enabled=1, premium_weekdays='Sunday',
            premium_multiplier=2, premium_overlap='Highest Pay Only', comp_off_benefit='Double pay',
            holiday_benefit='Double pay', weekly_off_benefit='Double pay',
            attendance_benefit_workflow='Automatic Approval')
        sunday = add_days(self.f.start, (6 - getdate(self.f.start).weekday()) % 7)
        attendance = self.punch(sunday, minutes=540)
        self.assertEqual(attendance.attendance_status, 'Present')
        benefits = frappe.get_all('Holiday Work Request', filters={'employee': self.f.employee.name,
            'work_date': sunday, 'status': 'Approved'}, fields=['name', 'extra_pay_amount'])
        self.assertEqual(len(benefits), 1)
        self.assertEqual(benefits[0].extra_pay_amount, 1000)
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        sync_attendance_benefit(attendance)
        self.assertEqual(frappe.db.count('Holiday Work Request', {'employee': self.f.employee.name,
            'work_date': sunday, 'status': 'Approved'}), 1)

    def test_late_arrival_and_midday_absence_actual_punches(self):
        self.policy(sl_allow_midday=1)
        self.punch(self.f.start, start='11:30:00', minutes=450)
        self.request(kind='Late Arrival').approve()
        self.assertEqual(frappe.db.get_value('Attendance', {'employee': self.f.employee.name,
            'attendance_date': self.f.start}, 'attendance_status'), 'Present')
        day = add_days(self.f.start, 1)
        frappe.db.set_value('Attendance Policy', self.shift.attendance_policy, 'checkin_pairing_method', 'Every Valid IN / OUT Pair')
        from sr_hrms.services import employee_gateway
        for kind, time in [('IN', '10:00:00'), ('OUT', '13:00:00'), ('IN', '14:30:00'), ('OUT', '19:00:00')]:
            employee_gateway.get_doc(dict(doctype='Employee Checkin', employee=self.f.employee.name,
                company=self.f.company.name, time=f'{day} {time}', log_type=kind)).insert()
        request = frappe.get_doc(dict(doctype='Short Leave Request', employee=self.f.employee.name,
            company=self.f.company.name, attendance_date=day, request_type='Midday Absence',
            from_time=f'{day} 13:00:00', to_time=f'{day} 14:30:00', reason='Synthetic midday absence')).insert()
        request.submit_for_approval(); request.approve()
        attendance = frappe.get_doc('Attendance', {'employee': self.f.employee.name, 'attendance_date': day})
        self.assertEqual(attendance.attendance_status, 'Present')
        self.assertEqual(attendance.working_hours, 7.5)

    def test_grace_credit_is_opt_in_and_never_overtime(self):
        self.f.version('Carry Forward')
        first = self.punch(self.f.start, start='10:15:00', minutes=525)
        self.assertEqual(first.attendance_status, 'Half Day')
        frappe.db.set_value('Attendance Policy', self.shift.attendance_policy, 'grace_counts_as_work', 1)
        second = self.punch(add_days(self.f.start, 1), start='10:15:00', minutes=525)
        self.assertEqual(second.attendance_status, 'Present')
        self.assertEqual(second.working_hours, 8.75)
        self.assertEqual(second.overtime_minutes, 0)
        third = self.punch(add_days(self.f.start, 2), start='10:16:00', minutes=524)
        self.assertEqual(third.attendance_status, 'Half Day')

    def test_cannot_mix_leave_or_ed_with_short_leave(self):
        self.policy(ed_enabled=1)
        request = self.request()
        other = frappe.get_doc(dict(doctype='Early Departure Request', company=self.f.company.name,
            employee=self.f.employee.name, attendance_date=self.f.start, requested_minutes=30, reason='Overlap')).insert()
        with self.assertRaises(frappe.ValidationError): other.submit_for_approval()
        request.reject('Release date')
        other.submit_for_approval()
        with self.assertRaises(frappe.ValidationError): self.request()

    def test_reject_insufficient_balance_and_protect_saved_request(self):
        self.policy(sl_free_count=0, sl_insufficient_balance='Reject')
        request = self.request()
        with self.assertRaises(frappe.ValidationError): request.approve()
        request.reload(); request.paid_days = 0; request.status = 'Approved'
        with self.assertRaises(frappe.ValidationError): request.save()

    def test_default_punch_policy_still_rejects_a_second_pair(self):
        self.policy(sl_allow_midday=0)
        self.punch(self.f.start, minutes=180)
        from sr_hrms.services import employee_gateway
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc(dict(doctype='Employee Checkin', employee=self.f.employee.name,
                company=self.f.company.name, time=f'{self.f.start} 14:30:00', log_type='IN')).insert()

    def test_native_balance_matches_fractional_ledger_and_reversal(self):
        self.policy(sl_free_count=0)
        accrue_policy(self.f.leave_policy.name)
        from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
        before = get_leave_balance_on(self.f.employee.name, self.f.leave.name, self.f.start)
        request = self.request(); request.approve()
        after = get_leave_balance_on(self.f.employee.name, self.f.leave.name, self.f.start)
        self.assertAlmostEqual(before - after, .25)
        request.cancel_request('Native balance restoration')
        self.assertAlmostEqual(get_leave_balance_on(self.f.employee.name, self.f.leave.name, self.f.start), before)

    def test_unassigned_optional_policy_does_not_change_company_defaults(self):
        baseline = self.f.version('Carry Forward')
        optional = self.policy(assignment_only=1)
        from sr_hrms.services.hr_policy import policy_for
        self.assertEqual(policy_for(self.f.company.name, self.f.start, self.f.employee.name).name, baseline.name)
        with self.assertRaises(frappe.ValidationError): self.request()
        self.fixture.assignment(optional)
        self.assertEqual(self.request(1).deduction_days, 0)
        self.assertEqual(policy_for(self.f.company.name, self.f.start).name, baseline.name)

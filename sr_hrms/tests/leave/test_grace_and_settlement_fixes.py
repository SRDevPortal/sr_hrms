"""Grace must waive shortages without adding worked time, OT or duplicate credit."""
from unittest.mock import patch
import frappe
from frappe.utils import add_days, getdate
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_short_leave_premium import TestShortLeavePremium


class TestGraceFixes(FrappeTestCase):
    setUp = TestShortLeavePremium.setUp
    policy = TestShortLeavePremium.policy
    request = TestShortLeavePremium.request
    punch = TestShortLeavePremium.punch

    def enable_grace(self):
        frappe.db.set_value('Attendance Policy', self.shift.attendance_policy, 'grace_counts_as_work', 1)

    def test_inclusive_endpoint_grace_and_both_endpoints(self):
        self.policy(); self.enable_grace()
        scenarios = [('10:15:00', 525, 'Present'), ('10:00:00', 525, 'Present'),
                     ('10:15:00', 510, 'Present'), ('10:16:00', 524, 'Half Day'),
                     ('10:00:00', 524, 'Half Day'), ('10:00:00', 539, 'Present')]
        for offset, (start, minutes, expected) in enumerate(scenarios):
            with self.subTest(start=start, minutes=minutes):
                row = self.punch(add_days(self.f.start, offset), start, minutes)
                self.assertEqual(row.attendance_status, expected)
                self.assertAlmostEqual(row.working_hours, minutes / 60, places=5)
                self.assertEqual(row.overtime_minutes, 0)

    def test_grace_short_leave_does_not_consume_slots_or_leave(self):
        self.policy(sl_free_count=0); self.enable_grace()
        for offset, kind in [(0, 'Early Departure'), (1, 'Late Arrival')]:
            request = self.request(offset, minutes=15, kind=kind)
            self.assertEqual(request.grace_exempt, 1)
            self.assertEqual(request.allowance_used, 0)
            self.assertEqual(request.deduction_days, 0)
            request.approve()
            self.assertEqual(request.unpaid_days, 0)
        request = self.request(2, minutes=16)
        self.assertEqual(request.grace_exempt, 0)
        self.assertEqual(request.deduction_days, .25)

    def test_grace_does_not_bypass_request_duration_limit(self):
        self.policy(sl_threshold_minutes=10, sl_max_minutes=10); self.enable_grace()
        with self.assertRaises(frappe.ValidationError):
            self.request(minutes=15)

    def test_grace_and_short_leave_union_does_not_double_count(self):
        self.policy(); self.enable_grace()
        self.punch(self.f.start, '10:15:00', 435)  # 17:30 exit, approved 90-minute early departure.
        self.request().approve()
        row = frappe.get_doc('Attendance', {'employee': self.f.employee.name, 'attendance_date': self.f.start})
        self.assertEqual(row.attendance_status, 'Present')
        self.assertEqual(row.working_hours, 7.25)
        self.assertEqual(row.overtime_minutes, 0)
        day = add_days(self.f.start, 1)
        self.punch(day, '10:00:00', 510)  # 30 minutes missing, only 15 requested/exempt.
        self.request(1, minutes=15).approve()
        row = frappe.get_doc('Attendance', {'employee': self.f.employee.name, 'attendance_date': day})
        self.assertEqual(row.attendance_status, 'Half Day', 'Unapproved extra absence cannot be credited twice')

    def test_grace_preserves_full_sunday_benefit(self):
        self.f.version('Carry Forward', weekday_premium_enabled=1, premium_weekdays='Sunday',
            comp_off_benefit='Double pay', holiday_benefit='Double pay', weekly_off_benefit='Double pay',
            premium_multiplier=2, premium_overlap='Highest Pay Only', premium_full_hours=9, premium_half_hours=5,
            attendance_benefit_workflow='Automatic Approval')
        self.enable_grace()
        day = add_days(self.f.start, (6 - getdate(self.f.start).weekday()) % 7)
        row = self.punch(day, '10:15:00', 510)
        self.assertEqual(row.working_hours, 8.5)
        self.assertEqual(row.attendance_status, 'Present')
        request = frappe.get_doc('Holiday Work Request', {'employee': self.f.employee.name, 'work_date': day})
        self.assertEqual(request.status, 'Approved')
        self.assertEqual(request.comp_off_days, 1)
        self.assertEqual(request.extra_pay_amount, 1000)

    def test_manual_calculation_uses_grace_without_inventing_work(self):
        self.policy(); self.enable_grace()
        from sr_hrms.api.manual_attendance import review_changes
        with patch('sr_hrms.api.manual_attendance.allowed_company', return_value=self.f.company.name):
            result = review_changes(str(self.f.start), [dict(employee=self.f.employee.name,
                status='Calculate from times', manual_in=f'{self.f.start} 10:15:00',
                manual_out=f'{self.f.start} 18:45:00', break_minutes=0, reason='Synthetic grace audit')], 1)
        self.assertEqual(result['saved'], 1, result)
        row = frappe.get_doc('Attendance', {'employee': self.f.employee.name, 'attendance_date': self.f.start})
        self.assertEqual(row.attendance_status, 'Present')
        self.assertEqual(row.working_hours, 8.5)

    def test_asymmetric_grace_and_one_second_outside_boundary(self):
        self.policy(); self.enable_grace()
        frappe.db.set_value('Attendance Policy', self.shift.attendance_policy,
            {'late_entry_grace_minutes': 10, 'early_exit_grace_minutes': 20,
             'duration_comparison': 'Exact duration'})
        for offset, (start, minutes, expected) in enumerate([
                ('10:10:00', 510, 'Present'),
                ('10:10:01', 510 - 1 / 60, 'Half Day'),
                ('10:10:00', 510 - 1 / 60, 'Half Day')]):
            with self.subTest(start=start, minutes=minutes):
                row = self.punch(add_days(self.f.start, offset), start, minutes)
                self.assertEqual(row.attendance_status, expected)
                self.assertAlmostEqual(row.working_hours, minutes / 60, places=5)
                self.assertEqual(row.overtime_minutes, 0)

    def test_overnight_grace_uses_shift_end_next_day(self):
        self.policy(); self.enable_grace()
        self.shift.start_time = '22:00:00'
        self.shift.end_time = '07:00:00'
        self.shift.is_overnight_shift = 1
        self.shift.save()
        row = self.punch(self.f.start, '22:15:00', 510)
        self.assertEqual(row.attendance_status, 'Present')
        self.assertEqual(row.working_hours, 8.5)
        self.assertEqual(row.overtime_minutes, 0)

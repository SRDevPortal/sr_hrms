from datetime import datetime, date
from unittest import TestCase
from unittest.mock import patch
import frappe
from sr_hrms.services.attendance.processor import _calculate_from_punches


class TestMissingPunchClassification(TestCase):
    def test_correction_cannot_reverse_or_overextend_recorded_interval(self):
        punches = [frappe._dict(name='in', time='2026-09-01 09:00:00', log_type='IN'),
                   frappe._dict(name='out', time='2026-09-01 18:00:00', log_type='OUT')]
        for start, end in [('2026-09-01 19:00:00', None),
                           (None, '2026-09-02 10:00:00')]:
            with self.assertRaises(frappe.ValidationError):
                self.calculate(punches=punches, regularization=frappe._dict(
                    requested_in_time=start, requested_out_time=end))

    def calculate(self, punches=(), clock='2026-09-02 12:00:00', overnight=False, method='First IN and Last OUT', regularization=None, percentage=0, expected_hours=None):
        shift=frappe._dict(start_time='22:00:00' if overnight else '09:00:00',end_time='06:00:00' if overnight else '18:00:00',
            is_overnight_shift=overnight,begin_check_in_before_shift_start_time=0,allow_check_out_after_shift_end_time=60)
        policy=frappe._dict(checkin_pairing_method=method,missing_punch_action='Half Day',minimum_hours_present=8,minimum_hours_half_day=4)
        policy.full_day_work_percentage = percentage
        def invalid(message,*args,**kwargs):
            raise frappe.ValidationError(message)
        with patch('sr_hrms.services.attendance.processor.frappe.get_all',
                   side_effect=lambda dt,*a,**kw:list(punches) if dt in ('Employee Checkin','Employee Checkin HRO') else []), patch(
                'sr_hrms.services.attendance.processor.now_datetime',return_value=datetime.fromisoformat(clock)), \
                patch('sr_hrms.services.hr_policy.policy_for',return_value=None), \
                patch('sr_hrms.services.holiday_benefits.work_event',return_value=None), \
                patch('sr_hrms.services.attendance.processor._',side_effect=lambda message:message), \
                patch('frappe.get_system_settings',side_effect=lambda key: "Banker's Rounding" if key == 'rounding_method' else None), \
                patch('sr_hrms.services.attendance.processor.frappe.throw',side_effect=invalid):
            return _calculate_from_punches('employee','company',date(2026,9,1),shift,policy,regularization,expected_hours)

    def test_percentage_boundary_uses_unrounded_time(self):
        for checkout, expected in [('09:01:00','Half Day'),('14:35:59','Half Day'),('14:36:00','Present'),('14:36:01','Present')]:
            result=self.calculate([frappe._dict(name='in',log_type='IN',time='2026-09-01 09:00:00'),
                                   frappe._dict(name='out',log_type='OUT',time='2026-09-01 '+checkout)],percentage=70,expected_hours=8)
            self.assertEqual(result['attendance_status'],expected)

    def test_percentage_uses_schedule_hours_not_shift_duration(self):
        punches=[frappe._dict(name='in',log_type='IN',time='2026-09-01 09:00:00'),frappe._dict(name='out',log_type='OUT',time='2026-09-01 14:36:00')]
        self.assertEqual(self.calculate(punches,percentage=70,expected_hours=8)['attendance_status'],'Present')
        self.assertEqual(self.calculate(punches,percentage=70,expected_hours=9)['attendance_status'],'Half Day')

    def test_percentage_counts_worked_pairs_excluding_break(self):
        punches=[frappe._dict(name=str(i),log_type=kind,time='2026-09-01 '+time) for i,(kind,time) in enumerate([
            ('IN','09:00:00'),('OUT','12:00:00'),('IN','13:00:00'),('OUT','15:00:00')])]
        self.assertEqual(self.calculate(punches,method='Every Valid IN / OUT Pair',percentage=70,expected_hours=8)['attendance_status'],'Half Day')

    def test_percentage_does_not_override_missing_punch_rules(self):
        self.assertEqual(self.calculate(percentage=70,expected_hours=8)['attendance_status'],'Absent')
        result=self.calculate([frappe._dict(name='in',log_type='IN',time='2026-09-01 09:00:00')],percentage=70,expected_hours=8)
        self.assertEqual(result['processing_status'],'Exception')

    def test_no_punches_after_shift_is_processed_absent(self):
        result=self.calculate()
        self.assertEqual((result['attendance_status'],result['processing_status']),('Absent','Processed'))

    def test_in_only_and_out_only_are_exceptions_for_both_pairing_methods(self):
        for method in ['First IN and Last OUT','Every Valid IN / OUT Pair']:
            for kind in ['IN','OUT']:
                result=self.calculate([frappe._dict(name='punch',log_type=kind,time='2026-09-01 10:00:00')],method=method)
                self.assertEqual(result['processing_status'],'Exception')

    def test_ongoing_shift_stays_draft(self):
        self.assertEqual(self.calculate(clock='2026-09-01 12:00:00')['processing_status'],'Draft')

    def test_late_punch_window_stays_draft(self):
        self.assertEqual(self.calculate(clock='2026-09-01 18:30:00')['processing_status'],'Draft')

    def test_overnight_waits_until_next_day_window_closes(self):
        self.assertEqual(self.calculate(clock='2026-09-02 06:30:00',overnight=True)['processing_status'],'Draft')
        self.assertEqual(self.calculate(clock='2026-09-02 07:01:00',overnight=True)['processing_status'],'Processed')

    def test_late_synced_valid_pair_replaces_absence(self):
        result=self.calculate([frappe._dict(name='in',log_type='IN',time='2026-09-01 09:00:00'),
                               frappe._dict(name='out',log_type='OUT',time='2026-09-01 18:00:00')])
        self.assertEqual((result['attendance_status'],result['working_hours']),('Present',9))

    def test_incomplete_regularization_is_not_automatic_absence(self):
        result=self.calculate(regularization=frappe._dict(requested_in_time='2026-09-01 09:00:00',requested_out_time=None))
        self.assertEqual(result['processing_status'],'Exception')

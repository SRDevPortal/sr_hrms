import unittest
from unittest.mock import patch
from datetime import datetime
import frappe
from sr_hrms.api.daily_overview import display_status, historical_day_complete


class TestHistoricalDisplay(unittest.TestCase):
    def test_past_missing_attendance_is_absent(self):
        self.assertEqual(display_status(None,None,completed=True), 'Absent')
        self.assertEqual(display_status(None,None,completed=False), 'Not Yet Checked In')

    def test_leave_off_days_punches_and_setup_are_not_absence(self):
        self.assertEqual(display_status(None,None,leave=frappe._dict(half_day=0),completed=True),'On Leave')
        self.assertEqual(display_status(None,None,leave=frappe._dict(half_day=1),completed=True),'Half Day')
        for off in ('Holiday HRO','Weekly Off'):
            self.assertEqual(display_status(None,None,off_day=off,completed=True),off)
        self.assertEqual(display_status(None,'punch',completed=True),'Checked In')
        self.assertEqual(display_status(None,None,scheduled=False,completed=True),'Schedule Missing')
        record=frappe._dict(source='Automatic',processing_status='Exception')
        self.assertEqual(display_status(record,None,completed=True),'Needs Review')

    def test_overnight_window_and_current_date(self):
        shift=frappe._dict(start_time='22:00:00',end_time='06:00:00',is_overnight_shift=1,
            begin_check_in_before_shift_start_time=0,allow_check_out_after_shift_end_time=60)
        with patch('sr_hrms.api.daily_overview.today',return_value='2026-10-23'):
            with patch('frappe.utils.now_datetime',return_value=datetime(2026,10,23,6,30)):
                self.assertFalse(historical_day_complete('2026-10-22',shift))
            with patch('frappe.utils.now_datetime',return_value=datetime(2026,10,23,8,0)):
                self.assertTrue(historical_day_complete('2026-10-22',shift))
                self.assertFalse(historical_day_complete('2026-10-23',shift))

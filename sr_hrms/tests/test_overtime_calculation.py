import unittest
from datetime import datetime, timedelta
from sr_hrms.services.overtime_calculation import overtime_minutes


class TestOvertimeCalculation(unittest.TestCase):
    def calculate(self,start=10,end=19,worked=9,policy=None,event=None,breaks=0,intervals=None):
        day=datetime(2026,10,1)
        return overtime_minutes(day+timedelta(hours=start),day+timedelta(hours=end),
            day+timedelta(hours=10),day+timedelta(hours=18),worked*3600,
            dict(overtime_enabled=1,minimum_overtime_minutes=0,late_entry_grace_minutes=15),
            policy,event,intervals,breaks*3600)

    def test_clock_mode_never_pays_time_before_arrival(self):
        self.assertEqual(self.calculate(start=18.5,worked=.5),30)
        self.assertEqual(self.calculate(start=13,worked=6),60)

    def test_actual_hours_and_combined_modes(self):
        for mode in ('After Worked Hours','After Shift End and Worked Hours'):
            self.assertEqual(self.calculate(start=13,worked=6,policy=dict(ot_eligibility_mode=mode,ot_normal_hours=8)),0)
        self.assertEqual(self.calculate(start=9,end=18,worked=9,policy=dict(ot_eligibility_mode='After Worked Hours',ot_normal_hours=8)),60)
        self.assertEqual(self.calculate(start=9,end=18,worked=9,policy=dict(ot_eligibility_mode='After Shift End and Worked Hours',ot_normal_hours=8)),0)

    def test_day_type_threshold_overrides(self):
        p=dict(ot_eligibility_mode='After Worked Hours',ot_normal_hours=8,ot_weekly_off_hours=6,ot_holiday_hours=5)
        for event,expected in [('Additional Date',0),('Weekly Off',60),('Holiday',120)]:
            self.assertEqual(self.calculate(end=17,worked=7,policy=p,event=event),expected)

    def test_break_allocation_and_paid_threshold_credit(self):
        self.assertEqual(self.calculate(worked=6,breaks=3),0)
        self.assertEqual(self.calculate(worked=6,breaks=3,policy=dict(ot_break_allocation='Before Overtime')),60)
        p=dict(ot_eligibility_mode='After Worked Hours',ot_normal_hours=8)
        self.assertEqual(self.calculate(worked=8,breaks=1,policy=p),0)
        p['ot_break_treatment']='Count Toward Threshold'
        self.assertEqual(self.calculate(worked=8,breaks=1,policy=p),60)

    def test_timestamped_gaps_and_late_grace(self):
        d=datetime(2026,10,1)
        intervals=[(d+timedelta(hours=10),d+timedelta(hours=18.25)),(d+timedelta(hours=18.75),d+timedelta(hours=19))]
        self.assertEqual(self.calculate(worked=8.5,breaks=.5,intervals=intervals),30)
        self.assertEqual(self.calculate(start=10.25,worked=8.75,policy=dict(ot_late_treatment='Disallow When Late')),60)
        self.assertEqual(self.calculate(start=10.5,worked=8.5,policy=dict(ot_late_treatment='Disallow When Late')),0)

    def test_overnight_and_minimum(self):
        start=datetime(2026,10,1,22);end=start+timedelta(hours=8)
        p=dict(overtime_enabled=1,minimum_overtime_minutes=30)
        self.assertEqual(overtime_minutes(start,end+timedelta(minutes=29),start,end,8.5*3600,p),0)
        self.assertEqual(overtime_minutes(start,end+timedelta(minutes=30),start,end,8.5*3600,p),30)

    def test_invalid_duration(self):
        for value in (-1,float('nan'),float('inf')):
            with self.assertRaises(ValueError): self.calculate(worked=value)

import unittest
import frappe
from frappe.utils import add_days
from sr_hrms.services.monthly_overtime import apply
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_optional_policies import TestOptionalPolicies
from sr_hrms.services import employee_gateway as g


class MonthlyOvertimeMath(unittest.TestCase):
    def rows(self,hours,mode='All Approved Hours',condition='More Than'):
        return [frappe._dict(date='2026-10-'+str(n+1).zfill(2),hours=h,monthly_gate=(5,condition,mode)) for n,h in enumerate(hours)]

    def test_five_is_zero_six_pays_all_and_fractional_crossing(self):
        for hours,expected in [([2,3],0),([3,3],6),([5,1/60],5+1/60),([4],0),([10],10)]:
            self.assertAlmostEqual(sum(r.hours for r in apply(self.rows(hours))),expected)

    def test_excess_only_preserves_dated_hours(self):
        rows=apply(self.rows([3,3],'Excess Hours Only'))
        self.assertEqual([(r.date,r.hours) for r in rows],[('2026-10-02',1)])

    def test_inclusive_boundary_and_month_reset(self):
        self.assertEqual(sum(r.hours for r in apply(self.rows([5],condition='At Least'))),5)
        rows=self.rows([3,3]);rows[1].date='2026-11-01'
        self.assertEqual(apply(rows),[])

    def test_mixed_month_threshold_revisions_block(self):
        rows=self.rows([3,3]);rows[1].monthly_gate=(4,'More Than','All Approved Hours')
        with self.assertRaises(frappe.ValidationError):apply(rows)


class MonthlyOvertimeIntegration(FrappeTestCase):
    def setUp(self):
        TestOptionalPolicies.setUp(self)
        self.shift,self.schedule=TestOptionalPolicies.working_schedule(self)
        self.policy=self.f.version('Carry Forward',ot_payroll_enabled=1,ot_approval_mode='Recorded Attendance',
            ot_monthly_enabled=1,ot_monthly_hours=5,ot_monthly_condition='More Than',ot_monthly_payment='All Approved Hours')

    def attendance(self,offset,minutes):
        return g.get_doc(dict(doctype='Attendance',employee=self.f.employee.name,attendance_date=add_days(self.f.start,offset),
            shift_type=self.shift.name,attendance_status='Present',working_hours=12,overtime_minutes=minutes,
            source='Manual',processing_status='Manual Override')).insert()

    def test_calendar_month_gate_applies_once_across_salary_segments(self):
        from sr_hrms.services.policy_overtime import overtime_hours
        self.attendance(0,180);second=self.attendance(15,180)
        args=(self.f.employee.name,self.f.company.name)
        self.assertEqual(overtime_hours(*args,self.f.start,self.f.end),6)
        self.assertEqual(overtime_hours(*args,self.f.start,add_days(self.f.start,14)),3)
        self.assertEqual(overtime_hours(*args,add_days(self.f.start,15),self.f.end),3)
        second.db_set('overtime_minutes',120)
        self.assertEqual(overtime_hours(*args,self.f.start,self.f.end),0)

    def test_unapproved_hours_cannot_cross_threshold(self):
        from sr_hrms.services.policy_overtime import overtime_hours
        # Use a separately frozen policy version before creating attendance.
        with __import__('unittest.mock',fromlist=['patch']).patch('sr_hrms.services.hr_policy.policy_for',return_value=frappe._dict(self.policy.as_dict(),ot_approval_mode='HR Approval Required')):
            self.attendance(0,180);self.attendance(1,180)
            self.assertEqual(overtime_hours(self.f.employee.name,self.f.company.name,self.f.start,self.f.end),0)

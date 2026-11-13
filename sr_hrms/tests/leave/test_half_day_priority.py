"""Half-day classification must not also debit fractional short leave."""
import frappe
from frappe.utils import add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_attendance_automation import TestAttendanceAutomation
from sr_hrms.services.attendance.processor import process_employee_attendance


class TestHalfDayPriority(FrappeTestCase):
    setUp = TestAttendanceAutomation.setUp
    policy = TestAttendanceAutomation.policy
    punch = TestAttendanceAutomation.punch
    attendance = TestAttendanceAutomation.attendance
    short = TestAttendanceAutomation.short

    def configure(self, priority=1, full=9):
        policy=frappe.get_doc('Attendance Policy',self.shift.attendance_policy)
        policy.update(dict(half_day_before_short_leave=priority,full_day_work_percentage=0,
            minimum_hours_present=full,minimum_hours_half_day=5,duration_comparison='Exact duration',
            late_entry_grace_minutes=15,early_exit_grace_minutes=15,grace_counts_as_work=1))
        policy.save()
        return policy

    def test_exact_five_hours_is_half_day_without_short_leave(self):
        self.configure();self.policy()
        row=self.punch(self.f.start,'10:00:00',300)
        self.assertEqual(row.attendance_status,'Half Day')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_four_to_five_hour_band_and_two_hour_short_leave(self):
        policy=self.configure()
        policy.update(dict(minimum_hours_half_day=4,maximum_half_day_hours=5,half_day_gap_treatment='Half Day'))
        policy.save()
        self.policy(sl_threshold_minutes=120,sl_free_threshold_minutes=90)
        for offset,minutes,status in [(0,239,'Absent'),(1,240,'Half Day'),(2,270,'Half Day'),(3,300,'Half Day')]:
            row=self.punch(add_days(self.f.start,offset),'10:00:00',minutes)
            self.assertEqual(row.attendance_status,status)
            self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name,'attendance_date':row.attendance_date}))
        for offset,minutes,days in [(4,449,.25),(5,420,.25),(6,419,.5)]:
            row=self.punch(add_days(self.f.start,offset),'10:00:00',minutes)
            self.assertEqual(row.attendance_status,'Present')
            request=self.short(offset)
            self.assertEqual(request.deduction_days,days)
            self.assertEqual(request.allowance_used,0)

    def test_opd_below_five_hours_is_absent_not_short_leave(self):
        self.configure(full=8);self.policy()
        row=self.punch(self.f.start,'10:00:00',299)
        self.assertEqual(row.attendance_status,'Absent')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_one_second_above_half_day_retains_short_leave(self):
        self.configure();self.policy()
        self.punch(self.f.start,'10:00:00',300+1/60)
        self.assertEqual(self.short().deduction_days,.5)

    def test_saturday_half_day_beats_free_short_leave(self):
        self.configure(full=6)
        self.shift.start_time='11:00:00';self.shift.end_time='17:00:00';self.shift.save()
        for row in self.schedule.schedule_days:
            if row.is_working_day:row.expected_working_hours=6
        self.schedule.save();self.policy()
        row=self.punch(self.f.start,'11:00:00',300)
        self.assertEqual(row.attendance_status,'Half Day')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_disabled_priority_preserves_existing_flow(self):
        self.configure(priority=0);self.policy()
        row=self.punch(self.f.start,'10:00:00',300)
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(self.short().deduction_days,.5)

    def test_grace_still_credits_half_day_threshold(self):
        self.configure();self.policy()
        row=self.punch(self.f.start,'10:15:00',285)
        self.assertEqual(row.attendance_status,'Half Day')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_reclassification_refunds_leave_once(self):
        self.configure(priority=0);self.policy()
        from sr_hrms.services.leave_accrual import accrue_policy
        accrue_policy(self.f.leave_policy.name)
        before=self.f.allocation.reload().balance_leaves
        self.punch(self.f.start,'10:00:00',300)
        self.assertEqual(self.f.allocation.reload().balance_leaves,before-.5)
        self.configure(priority=1)
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.attendance().attendance_status,'Half Day')
        self.assertEqual(self.f.allocation.reload().balance_leaves,before)
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.f.allocation.reload().balance_leaves,before)
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name,'status':'Approved'}))

    def test_percentage_mode_cannot_enable_fixed_half_day_priority(self):
        policy=self.configure()
        policy.full_day_work_percentage=70
        with self.assertRaises(frappe.ValidationError):policy.save()


class TestHalfDayPayroll(FrappeTestCase):
    def test_five_hours_reduce_pay_once_without_leave_deduction(self):
        from unittest.mock import patch
        from frappe.utils import date_diff
        from sr_hrms.services import employee_gateway as gateway
        from sr_hrms.tests.payroll.test_payroll import TestPayroll
        f=TestPayroll(methodName='runTest');f.setUp()
        f.policy.update(dict(full_day_work_percentage=0,minimum_hours_present=8,minimum_hours_half_day=5,
            half_day_before_short_leave=1,duration_comparison='Exact duration'))
        f.policy.save()
        employee=f._employee_with_payroll()
        leave=gateway.get_doc(dict(doctype='Leave Type',company=f.company.name,
            leave_type_name='Half day payroll test',allow_half_day=1)).insert()
        leave_policy=gateway.get_doc(dict(doctype='Leave Policy',company=f.company.name,
            policy_name='Half day payroll test',leave_policy_details=[dict(leave_type=leave.name,annual_allocation=18)])).insert()
        version=frappe.get_doc(dict(doctype='HR Policy Settings',company=f.company.name,
            policy_title='Half day payroll',effective_from=f.period_start,leave_policy=leave_policy.name,
            unused_leave_policy='Carry Forward',attendance_mode='Fully automatic',auto_short_leave=1,
            short_leave_enabled=1,sl_leave_type=leave.name,sl_free_count=0,sl_threshold_minutes=90,
            sl_max_minutes=240,sl_short_days=.25,sl_long_days=.5,sl_long_counts='No',sl_insufficient_balance='Unpaid')).insert()
        with patch('sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today',return_value=f.period_start):
            version.activate_policy()
        row=gateway.get_all('Attendance',filters={'employee':employee.name},fields=['name','attendance_date'],order_by='attendance_date')[0]
        # The fixture seeds full-month manual presence; use punches on this one day.
        frappe.db.set_value('Attendance',row.name,'source','Automatic')
        for kind,time in [('IN','09:00:00'),('OUT','14:00:00')]:
            gateway.get_doc(dict(doctype='Employee Checkin',employee=employee.name,company=f.company.name,
                log_type=kind,time=str(row.attendance_date)+' '+time)).insert()
        process_employee_attendance(employee.name,row.attendance_date)
        self.assertEqual(gateway.get_value('Attendance',row.name,'attendance_status'),'Half Day')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':employee.name}))
        slip=gateway.get_doc('Salary Slip',f._payroll_entry().generate_salary_slips()[0])
        days=date_diff(f.period_end,f.period_start)+1
        self.assertEqual(slip.half_day_count,1)
        self.assertEqual(slip.paid_leave_days,0)
        self.assertEqual(slip.leave_without_pay_days,0)
        self.assertAlmostEqual(slip.gross_pay,round(100000*(days-.5)/days,2),places=2)

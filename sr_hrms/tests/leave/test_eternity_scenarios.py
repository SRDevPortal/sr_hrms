"""Workbook scenarios; synthetic fixtures are rolled back by the local runner.

Workbook: Eternity Policies for HRMS.xlsx, Sheet1 B3:E25.
Monthly settlement and all-department holiday double pay confirmed by user.
OT rate remains undecided. No rate is assumed by these tests.
"""
from datetime import datetime, timedelta
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days, add_months, get_last_day
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_policy_settlement import TestPolicySettlement as Fixture
from sr_hrms.services import employee_gateway
from sr_hrms.services.attendance.processor import process_employee_attendance


class TestEternityScenarios(FrappeTestCase):
    def setUp(self):
        invitation = patch('sr_hrms.services.employee_activation.invite_on_activation')
        invitation.start()
        self.addCleanup(invitation.stop)
        self.f = Fixture(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.tearDown)

    def schedule(self, start='10:00:00', end='19:00:00', full=9, ot=False, offs=()):
        f = self.f
        policy = frappe.get_doc(dict(doctype='Attendance Policy', company=f.company.name,
            policy_name=frappe.generate_hash(), full_day_work_percentage=0,
            minimum_hours_present=full, minimum_hours_half_day=4,
            checkin_pairing_method='First IN / Last OUT', overtime_enabled=int(ot), minimum_overtime_minutes=0)).insert()
        shift = frappe.get_doc(dict(doctype='Shift Type', company=f.company.name, shift_name=frappe.generate_hash(),
            start_time=start, end_time=end, attendance_policy=policy.name,
            allow_check_out_after_shift_end_time=180)).insert()
        hours = (datetime.strptime(end,'%H:%M:%S')-datetime.strptime(start,'%H:%M:%S')).total_seconds()/3600
        schedule = frappe.get_doc(dict(doctype='Work Schedule', company=f.company.name,
            schedule_name=frappe.generate_hash(), default_shift_type=shift.name,
            schedule_days=[dict(cycle_week_number=1,day_of_week=day,is_working_day=int(day not in offs),
                expected_working_hours=hours if day not in offs else 0,shift_type=shift.name if day not in offs else None)
                for day in ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')])).insert()
        frappe.get_doc(dict(doctype='Work Schedule Assignment',company=f.company.name,employee=f.employee.name,
            work_schedule=schedule.name,from_date=f.start,status='Active')).insert()
        return shift, schedule

    def punch(self, day, start, minutes):
        f = self.f
        stamp = datetime.combine(getdate(day),datetime.strptime(start,'%H:%M:%S').time())
        punches = [('IN',stamp),('OUT',stamp+timedelta(minutes=minutes))]
        for kind,time in sorted(punches,key=lambda p:p[1]):
            employee_gateway.get_doc(dict(doctype='Employee Checkin',employee=f.employee.name,
                company=f.company.name,time=time,log_type=kind)).insert(ignore_permissions=True)
        process_employee_attendance(f.employee.name, day)
        return frappe.get_doc('Attendance',frappe.db.get_value('Attendance',
            {'employee':f.employee.name,'attendance_date':day},'name'))

    def test_four_department_punch_thresholds_and_dispatch_ot(self):
        f = self.f
        for department,start,end,full,ot,offs in [
            ('Sales','10:00:00','19:00:00',7,False,()),
            ('Marketing','10:00:00','19:00:00',9,False,('Saturday','Sunday')),
            ('Dispatch','10:00:00','18:00:00',8,True,()),
            ('HR','10:30:00','18:30:00',8,False,('Sunday',)),
        ]:
            with self.subTest(department=department):
                frappe.db.savepoint('department')
                self.schedule(start,end,full,ot,offs)
                day=getdate(f.start)
                for minutes,status in [(239,'Absent'),(240,'Half Day'),(full*60-1,'Half Day'),(full*60,'Present')]:
                    while day.strftime('%A') in offs: day+=timedelta(days=1)
                    row=self.punch(day,start,minutes)
                    self.assertEqual(row.attendance_status,status)
                    day+=timedelta(days=1)
                while day.strftime('%A') in offs: day+=timedelta(days=1)
                duration=int((datetime.strptime(end,'%H:%M:%S')-datetime.strptime(start,'%H:%M:%S')).total_seconds()/60)
                row=self.punch(day,start,duration+60)
                self.assertEqual(row.working_hours,(duration+60)/60)
                self.assertEqual(row.overtime_minutes,60 if ot else 0)
                if offs:
                    off=getdate(f.start)
                    while off.strftime('%A') not in offs: off+=timedelta(days=1)
                    off_row=self.punch(off,start,duration)
                    self.assertEqual(off_row.attendance_status,'Weekly Off')
                frappe.db.rollback(save_point='department')

    def test_four_rotational_offs_are_required(self):
        from sr_hrms.services.schedule_exceptions import validate_monthly_quota
        f=self.f
        self.schedule()
        f.version('Monthly Lapse',off_quota_enabled=1,off_quota_count=4)
        with patch('sr_hrms.services.schedule_exceptions.today',return_value=add_days(f.start,-1)):
            for i in range(5):
                exception=frappe.get_doc(dict(doctype='Work Schedule Exception',company=f.company.name,
                    employee=f.employee.name,attendance_date=add_days(f.start,i),day_type='Weekly Off',
                    reason='Rotational quota test')).insert()
                exception.activate_exception()
                if i==3: validate_monthly_quota(f.employee.name,f.company.name,f.start,f.end)
                else:
                    with self.assertRaises(frappe.ValidationError):
                        validate_monthly_quota(f.employee.name,f.company.name,f.start,f.end)

    def test_comp_off_three_calendar_months(self):
        from sr_hrms.services.hr_policy import comp_expiry
        f=self.f
        f.version('Carry Forward',comp_off_expiry_mode='Calendar Months',comp_off_months=3,expiry_inclusive=0)
        self.assertEqual(getdate(comp_expiry(f.company.name,f.start,f.employee.name)),
                         getdate(add_days(add_months(f.start,3),-1)))

    def test_two_hour_ed_for_each_department(self):
        f=self.f
        for department,start,end,full in [('Sales','10:00:00','19:00:00',7),
            ('Marketing','10:00:00','19:00:00',9),('Dispatch','10:00:00','18:00:00',8),
            ('HR','10:30:00','18:30:00',8)]:
            with self.subTest(department=department):
                frappe.db.savepoint('ed_department')
                self.schedule(start,end,full)
                f.version('Carry Forward',ed_enabled=1,ed_monthly_count=1,ed_monthly_minutes=120,
                    ed_max_minutes=120,ed_attendance_treatment='Credit Approved Minutes')
                minutes=int((datetime.strptime(end,'%H:%M:%S')-datetime.strptime(start,'%H:%M:%S')).total_seconds()/60)-120
                row=self.punch(f.start,start,minutes)
                ed=frappe.get_doc(dict(doctype='Early Departure Request',company=f.company.name,employee=f.employee.name,
                    attendance_date=f.start,requested_minutes=120,reason='Eternity test')).insert()
                ed.submit_for_approval();ed.approve();row.reload()
                self.assertEqual(row.attendance_status,'Present')
                self.assertEqual(row.working_hours,minutes/60)
                self.assertEqual(row.early_exit,0)
                second=frappe.get_doc(dict(doctype='Early Departure Request',company=f.company.name,employee=f.employee.name,
                    attendance_date=add_days(f.start,1),requested_minutes=1,reason='Second ED')).insert()
                with self.assertRaises(frappe.ValidationError):second.submit_for_approval()
                frappe.db.rollback(save_point='ed_department')

    def test_three_probation_months_then_confirmed_credit(self):
        from sr_hrms.services.leave_accrual import accrue_policy
        f=self.f
        f.employee.db_set('current_company_joining_date',f.start)
        f.version('Carry Forward',probation_credit_enabled=1,probation_leave_type=f.leave.name,
            probation_monthly_credit=.5,confirmed_monthly_credit=1.5,
            probation_transition='Completed Service Months',probation_service_months=3)
        cutoff=add_days(get_last_day(add_months(f.start,3)),1)
        with patch('sr_hrms.services.leave_accrual.today',return_value=cutoff):
            self.assertEqual(accrue_policy(f.leave_policy.name,as_of=cutoff)['days_credited'],3)
            self.assertEqual(accrue_policy(f.leave_policy.name,as_of=cutoff)['days_credited'],0)

    def test_monthly_lapse_or_encashment_in_probation(self):
        from sr_hrms.services.leave_settlement import close_month
        f=self.f
        for mode in ('Monthly Lapse','Monthly Encashment'):
            with self.subTest(mode=mode):
                frappe.db.savepoint('settlement_mode')
                f.employee.db_set('current_company_joining_date',f.start)
                f.version(mode,probation_credit_enabled=1,probation_leave_type=f.leave.name,
                    probation_monthly_credit=.5,confirmed_monthly_credit=1.5)
                settlement=frappe.get_doc('Leave Monthly Settlement',close_month(f.allocation.name,f.start))
                self.assertEqual(settlement.expired_days,.5 if mode=='Monthly Lapse' else 0)
                self.assertEqual(settlement.encashed_days,.5 if mode=='Monthly Encashment' else 0)
                self.assertEqual(settlement.amount,500 if mode=='Monthly Encashment' else 0)
                frappe.db.rollback(save_point='settlement_mode')

    def test_six_hour_holiday_shift_and_double_pay(self):
        f=self.f
        shift,schedule=self.schedule('10:00:00','18:00:00',8)
        holiday_shift=frappe.get_doc(dict(doctype='Shift Type',company=f.company.name,
            shift_name=frappe.generate_hash(),start_time='10:00:00',end_time='16:00:00',
            attendance_policy=shift.attendance_policy)).insert()
        calendar=frappe.get_doc(dict(doctype='Holiday List',holiday_list_name=frappe.generate_hash(),company=f.company.name,
            from_date=f.start,to_date=f.end,holidays=[dict(holiday_date=f.start,description='Test holiday'),
                dict(holiday_date=add_days(f.start,1),description='Threshold test')])).insert()
        schedule.db_set('holiday_list',calendar.name)
        f.version('Monthly Encashment',holiday_benefit='Double pay',total_pay_multiplier=2,
            ordinary_pay_included=1,full_day_hours=6,half_day_hours=4,
            holiday_shift_type=holiday_shift.name,holiday_expected_hours=6)
        row=self.punch(f.start,'10:00:00',360)
        self.assertEqual(row.working_hours,6)
        self.assertEqual(row.shift_type,holiday_shift.name)
        self.assertEqual(row.attendance_status,'Holiday HRO')
        request=frappe.get_doc(dict(doctype='Holiday Work Request',employee=f.employee.name,
            work_date=f.start,comp_off_days=1,reason='Six-hour holiday')).insert()
        request.submit_for_approval();request.approve()
        self.assertEqual(request.benefit_type,'Double pay')
        self.assertEqual(request.extra_pay_amount,1000)  # Fixture daily wage 1000, ordinary wage already included.
        short_day=add_days(f.start,1)
        self.punch(short_day,'10:00:00',359)
        short=frappe.get_doc(dict(doctype='Holiday Work Request',employee=f.employee.name,
            work_date=short_day,comp_off_days=1,reason='Below six hours')).insert()
        with self.assertRaises(frappe.ValidationError):
            short.submit_for_approval();short.approve()

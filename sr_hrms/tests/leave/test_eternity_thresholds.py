"""Exact band boundaries, independent benefit thresholds and review gates."""
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios as Setup
from sr_hrms.services.attendance.thresholds import classify_hours


class TestEternityThresholds(FrappeTestCase):
    setUp = Setup.setUp
    schedule = Setup.schedule
    punch = Setup.punch

    def test_exact_half_day_boundaries_and_legacy_fallback(self):
        for full in (7, 9):
            p=frappe._dict(minimum_hours_present=full,minimum_hours_half_day=4,
                maximum_half_day_hours=4.5,half_day_gap_treatment='HR Review',full_day_work_percentage=0)
            for seconds,status,review in [(14399,'Absent',False),(14400,'Half Day',False),
                (16200,'Half Day',False),(16201,'Half Day',True),(full*3600-1,'Half Day',True),
                (full*3600,'Present',False),(full*3600+1,'Present',False)]:
                with self.subTest(full=full,seconds=seconds):
                    self.assertEqual(classify_hours(p,seconds,legacy_hours=round(seconds/3600,2)),(status,review))
            for treatment in ('Absent','Half Day'):
                p.half_day_gap_treatment=treatment
                self.assertEqual(classify_hours(p,18000),(treatment,False))
            p.maximum_half_day_hours=0
            self.assertEqual(classify_hours(p,18000),('Half Day',False))
            p.maximum_half_day_hours=4.5;p.half_day_gap_treatment='HR Review'
            self.assertEqual(classify_hours(p,21600,off_day=True),('Half Day',False))

    def test_invalid_band_and_benefit_overrides(self):
        f=self.f
        for maximum,percentage in [(-1,0),(3.9,0),(7,0),(25,0),(float('nan'),0),(4.5,70)]:
            with self.subTest(maximum=maximum,percentage=percentage):
                with self.assertRaises(frappe.ValidationError):
                    frappe.get_doc(dict(doctype='Attendance Policy',company=f.company.name,policy_name=frappe.generate_hash(),
                        minimum_hours_present=7,minimum_hours_half_day=4,maximum_half_day_hours=maximum,
                        full_day_work_percentage=percentage)).insert()
        for overrides in [dict(holiday_full_benefit_hours=3),dict(weekly_off_full_benefit_hours=6,weekly_off_half_benefit_hours=7),
                dict(holiday_half_benefit_hours=-1),dict(holiday_full_benefit_hours=float('inf'))]:
            with self.subTest(overrides=overrides):
                with self.assertRaises(frappe.ValidationError): f.version(**overrides)

    def test_gap_blocks_payroll_and_period_until_explicit_hr_review(self):
        from sr_hrms.services.payroll import calculate_employee_payroll_detail
        from sr_hrms.api.manual_attendance import review_changes
        f=self.f
        shift,_=self.schedule(full=7)
        policy=frappe.get_doc('Attendance Policy',shift.attendance_policy)
        policy.maximum_half_day_hours=4.5;policy.half_day_gap_treatment='HR Review';policy.save()
        row=self.punch(f.start,'10:00:00',271)
        self.assertEqual(row.processing_status,'Exception')
        period=frappe.get_doc(dict(doctype='Attendance Period',company=f.company.name,
            period_name=frappe.generate_hash(),from_date=f.start,to_date=f.end)).insert()
        with self.assertRaises(frappe.ValidationError):period._validate_ready_to_close()
        with self.assertRaisesRegex(frappe.ValidationError,'attendance exceptions'):
            calculate_employee_payroll_detail(f.employee.name,frappe._dict(company=f.company.name,start_date=f.start,end_date=f.end))
        change=dict(employee=f.employee.name,modified=str(row.modified),status='Calculate from times',reason='Review test')
        with patch('sr_hrms.api.manual_attendance.scope',return_value=(f.company.name,getdate(f.start))):
            self.assertTrue(review_changes(f.start,[change],1)['errors'])
            change['status']='Half Day'
            self.assertEqual(review_changes(f.start,[change],1)['saved'],1)
        self.assertEqual(row.reload().processing_status,'Manual Override')
        period._validate_ready_to_close()

    def test_separate_holiday_and_weekly_off_thresholds_approval_and_replay(self):
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit, work_event
        from sr_hrms.services.hr_policy import benefit_thresholds
        f=self.f
        _,schedule=self.schedule(full=8,offs=('Sunday',))
        sunday=getdate(f.start)
        while sunday.strftime('%A')!='Sunday':sunday=getdate(add_days(sunday,1))
        holiday=getdate(f.start)
        if holiday==sunday:holiday=getdate(add_days(holiday,1))
        calendar=frappe.get_doc(dict(doctype='Holiday List',holiday_list_name=frappe.generate_hash(),company=f.company.name,
            from_date=f.start,to_date=f.end,holidays=[dict(holiday_date=holiday,description='Holiday'),
                dict(holiday_date=add_days(sunday,7),description='Holiday on weekly off')])).insert()
        schedule.db_set('holiday_list',calendar.name)
        version=f.version('Monthly Encashment',holiday_benefit='Double pay',weekly_off_benefit='Double pay',
            full_day_hours=8,half_day_hours=4,holiday_full_benefit_hours=6,holiday_half_benefit_hours=4,
            weekly_off_full_benefit_hours=8,weekly_off_half_benefit_hours=4,attendance_benefit_workflow='Employee / HR Request')
        for day,minutes,expected in [(holiday,359,.5),(holiday,360,1),(sunday,360,.5),(sunday,479,.5),
                (sunday,480,1),(getdate(add_days(sunday,7)),360,1)]:
            with self.subTest(day=day,minutes=minutes):
                frappe.db.savepoint('benefit_boundary')
                row=self.punch(day,'10:00:00',minutes)
                event=work_event(f.employee.name,f.company.name,day)
                self.assertEqual(benefit_thresholds(version,event)[0],6 if event=='Holiday' else 8)
                request=frappe.get_doc(dict(doctype='Holiday Work Request',employee=f.employee.name,
                    work_date=day,comp_off_days=1,reason='Boundary')).insert()
                request.submit_for_approval()
                if expected==.5:
                    with self.assertRaises(frappe.ValidationError):request.approve()
                    request.reject('Below full benefit')
                    request=frappe.get_doc(dict(doctype='Holiday Work Request',employee=f.employee.name,
                        work_date=day,comp_off_days=.5,reason='Half benefit')).insert()
                    request.submit_for_approval()
                request.approve()
                self.assertEqual(request.extra_pay_amount,1000*expected)
                with self.assertRaises(frappe.ValidationError):request.approve()
                request.cancel_request('Test reversal')
                self.assertEqual(request.reload().status,'Cancelled')
                frappe.db.rollback(save_point='benefit_boundary')
        # Automation must pick the same quantity as manual approval.
        for day,minutes,expected in [(holiday,360,1),(sunday,360,.5)]:
            with self.subTest(automation=day):
                frappe.db.savepoint('auto_boundary')
                row=self.punch(day,'10:00:00',minutes)
                version.attendance_benefit_workflow='Create for HR Approval'
                with patch('sr_hrms.services.hr_policy.policy_for',return_value=version):
                    sync_attendance_benefit(row);sync_attendance_benefit(row)
                requests=frappe.get_all('Holiday Work Request',filters={'employee':f.employee.name,'work_date':day},fields=['comp_off_days'])
                self.assertEqual(len(requests),1);self.assertEqual(requests[0].comp_off_days,expected)
                frappe.db.rollback(save_point='auto_boundary')

    def test_zero_overrides_preserve_shared_thresholds(self):
        from sr_hrms.services.hr_policy import benefit_thresholds
        f=self.f
        version=f.version(full_day_hours=8,half_day_hours=4)
        for event in ('Holiday','Weekly Off','Additional Date'):
            self.assertEqual(benefit_thresholds(version,event),(8,4))

    def test_approved_ed_resolves_gap_without_inflating_worked_hours(self):
        f = self.f
        shift, _ = self.schedule(full=9)
        policy = frappe.get_doc('Attendance Policy', shift.attendance_policy)
        policy.maximum_half_day_hours = 4.5
        policy.half_day_gap_treatment = 'HR Review'
        policy.save()
        f.version('Carry Forward', ed_enabled=1, ed_monthly_count=1,
            ed_monthly_minutes=120, ed_max_minutes=120,
            ed_attendance_treatment='Credit Approved Minutes')
        row = self.punch(f.start, '10:00:00', 420)
        self.assertEqual(row.processing_status, 'Exception')
        request = frappe.get_doc(dict(doctype='Early Departure Request',
            company=f.company.name, employee=f.employee.name, attendance_date=f.start,
            requested_minutes=120, reason='Approved early departure')).insert()
        request.submit_for_approval()
        request.approve()
        row.reload()
        self.assertEqual(row.processing_status, 'Processed')
        self.assertEqual(row.attendance_status, 'Present')
        self.assertEqual(row.working_hours, 7)
        self.assertEqual(row.overtime_minutes, 0)

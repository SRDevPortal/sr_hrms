"""Opt-in attendance UAT using actual punches, workflows, ledger and HR APIs."""
from unittest.mock import patch
import frappe
from frappe.utils import add_days, add_months, getdate, get_datetime
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_short_leave_premium import TestShortLeavePremium
from sr_hrms.services.attendance.processor import process_employee_attendance


class TestAttendanceAutomation(FrappeTestCase):
    setUp = TestShortLeavePremium.setUp
    punch = TestShortLeavePremium.punch

    def policy(self, **values):
        args = dict(short_leave_enabled=1, sl_leave_type=self.f.leave.name, sl_long_counts='No',
            attendance_mode='Fully automatic', auto_short_leave=1, attendance_hr_controls=1)
        args.update(values)
        return self.f.version('Monthly Encashment', **args)

    def attendance(self, offset=0):
        return frappe.get_doc('Attendance', {'employee':self.f.employee.name, 'attendance_date':add_days(self.f.start,offset)})

    def short(self, offset=0):
        return frappe.get_doc('Short Leave Request', {'employee':self.f.employee.name,
            'attendance_date':add_days(self.f.start,offset), 'status':['in',['Approved','Pending Approval']]})

    def hr(self, action, minutes=None, save=True, **kwargs):
        from sr_hrms.api.attendance_decisions import review
        name=frappe.db.get_value('Attendance', {'employee':self.f.employee.name,'attendance_date':self.f.start})
        modified=str(frappe.db.get_value('Attendance',name,'modified')) if name else None
        args=dict(employee=self.f.employee.name,date=str(self.f.start),action=action,
            reason='Synthetic attendance decision UAT',modified=modified,minutes=minutes,**kwargs)
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            preview=review(**args)
            return review(**args,save=1,quote=preview['quote']) if save else preview

    def test_existing_mode_and_hr_controls_off_preserve_flow(self):
        self.policy(attendance_mode='Existing flow',attendance_hr_controls=0)
        from sr_hrms.services.attendance.automation import extra_processing_dates
        self.assertEqual(extra_processing_dates(self.f.company.name),[])
        row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(row.attendance_status,'Half Day')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))
        with self.assertRaises(frappe.PermissionError):self.hr('Short Leave',90)

    def test_hr_preview_and_saved_charge_use_separate_free_limit(self):
        self.policy(sl_threshold_minutes=120,sl_free_threshold_minutes=90,
            attendance_hr_short_approval='HR direct approval')
        for minutes,expected in [(90,0),(91,.25),(120,.25),(121,.5)]:
            preview=self.hr('Short Leave',minutes,save=False)
            self.assertEqual(preview['deduction_days'],expected)
        self.hr('Short Leave',91)
        request=self.short()
        self.assertEqual(request.status,'Approved')
        self.assertEqual(request.deduction_days,.25)
        self.assertEqual(request.allowance_used,0)

    def test_native_no_login_employee_can_review_and_mark_short_leave(self):
        self.policy(attendance_hr_short_approval='HR direct approval')
        frappe.db.set_value('Employee',self.f.employee.name,dict(status='Active',custom_sr_status='',user_id=None))
        from sr_hrms.api.manual_attendance import get_rows
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            row=next(r for r in get_rows(self.f.start)['rows'] if r['employee']==self.f.employee.name)
        self.assertIn('Short Leave',row['policy_actions'])
        preview=self.hr('Short Leave',90,save=False)
        self.assertEqual(preview['deduction_days'],0)
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))
        self.hr('Short Leave',90)
        self.assertEqual(self.short().status,'Approved')
        self.assertEqual(self.short().deduction_days,0)
        self.assertFalse(frappe.db.exists('Employee Checkin',{'employee':self.f.employee.name}))
        self.assertFalse(frappe.db.get_value('Employee',self.f.employee.name,'user_id'))

    def test_suspended_native_employee_cannot_mark_short_leave_directly(self):
        self.policy()
        frappe.db.set_value('Employee',self.f.employee.name,dict(status='Suspended',custom_sr_status='',user_id=None))
        with self.assertRaises(frappe.ValidationError):self.hr('Short Leave',90)
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_approved_regularization_resolves_pending_punch_suggestion(self):
        self.policy(attendance_mode='Automatic with approval', auto_short_leave=0)
        self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(self.attendance().custom_sr_pending_status,'Half Day')
        day=str(self.f.start)
        request=frappe.get_doc(dict(doctype='Attendance Regularization',
            employee=self.f.employee.name, attendance_date=day, request_type='Incorrect Time',
            requested_in_time=day+' 10:00:00', requested_out_time=day+' 19:00:00',
            reason='Approved correction replaces an automatic suggestion')).insert(ignore_permissions=True)
        request.submit_for_approval();request.approve()
        row=self.attendance()
        self.assertEqual(request.status,'Applied')
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(row.source,'Regularization')
        self.assertFalse(row.custom_sr_pending_status)
        self.assertFalse(row.custom_sr_auto_fingerprint)

    def test_automatic_free_allowance_exact_ninety_and_payroll_split(self):
        self.policy()
        for offset in range(3):
            row=self.punch(add_days(self.f.start,offset),'10:00:00',450)
            self.assertEqual(row.attendance_status,'Present')
            self.assertEqual(row.working_hours,7.5)
            self.assertEqual(row.processing_status,'Processed')
        self.assertEqual([self.short(i).deduction_days for i in range(3)],[0,0,.25])
        self.assertEqual(self.short(2).unpaid_days,.25)
        from sr_hrms.services.payroll import _leave_map
        self.assertEqual(_leave_map(self.f.employee.name,self.f.start,add_days(self.f.start,2))[str(add_days(self.f.start,2))].lwp,.25)
        next_month=add_months(self.f.start,1)
        self.punch(next_month,'10:00:00',450)
        request=frappe.get_doc('Short Leave Request',{'employee':self.f.employee.name,'attendance_date':next_month,'status':'Approved'})
        self.assertEqual(request.deduction_days,0)

    def test_long_shortage_half_day_absent_and_full_day(self):
        self.policy()
        for offset,minutes,status,has_short in [(0,449,'Present',True),(1,290,'Half Day',False),(2,60,'Absent',False),(3,540,'Present',False)]:
            row=self.punch(add_days(self.f.start,offset),'10:00:00',minutes)
            self.assertEqual(row.attendance_status,status)
            self.assertEqual(bool(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name,'attendance_date':row.attendance_date})),has_short)
        self.assertEqual(self.short().deduction_days,.5)

    def test_grace_both_endpoints_has_no_short_leave(self):
        self.policy()
        frappe.db.set_value('Attendance Policy',self.shift.attendance_policy,'grace_counts_as_work',1)
        row=self.punch(self.f.start,'10:15:00',510)
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(row.working_hours,8.5)
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_out_of_order_sync_reprices_automatic_dates_without_duplicate_ledger(self):
        self.policy()
        for offset in (4,5,6,0):self.punch(add_days(self.f.start,offset),'10:00:00',450)
        self.assertEqual([self.short(i).deduction_days for i in (0,4,5,6)],[0,0,.25,.25])
        count=frappe.db.count('Short Leave Request',{'employee':self.f.employee.name})
        for offset in (0,4,5,6):process_employee_attendance(self.f.employee.name,add_days(self.f.start,offset))
        self.assertEqual(frappe.db.count('Short Leave Request',{'employee':self.f.employee.name}),count)

    def test_approval_mode_short_leave_and_full_day(self):
        self.policy(attendance_mode='Automatic with approval')
        row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(row.processing_status,'Exception')
        self.assertEqual(self.short().status,'Pending Approval')
        self.hr('Approve suggestion')
        self.assertEqual(self.attendance().processing_status,'Processed')
        row=self.punch(add_days(self.f.start,1),'10:00:00',540)
        self.assertEqual(row.custom_sr_pending_status,'Present')
        self.assertEqual(row.processing_status,'Exception')

    def test_missing_pair_and_no_punch_configurations(self):
        self.policy(auto_no_punch='Needs Review',auto_missing_punch='Absent')
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.attendance().processing_status,'Exception')
        day=add_days(self.f.start,1)
        frappe.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,company=self.f.company.name,
            time=f'{day} 10:00:00',log_type='IN')).insert()
        process_employee_attendance(self.f.employee.name,day)
        self.assertEqual(self.attendance(1).processing_status,'Processed')
        self.assertEqual(self.attendance(1).attendance_status,'Absent')

    def test_shift_still_open_does_not_post_short_leave(self):
        self.policy()
        with patch('sr_hrms.services.attendance.processor.now_datetime',return_value=get_datetime(f'{self.f.start} 18:00:00')),\
             patch('sr_hrms.services.attendance.automation.now_datetime',return_value=get_datetime(f'{self.f.start} 18:00:00')):
            # The helper expects a persisted row, so insert and process explicitly.
            for kind,stamp in [('IN','10:00:00'),('OUT','17:30:00')]:
                frappe.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,company=self.f.company.name,
                    time=f'{self.f.start} {stamp}',log_type=kind)).insert()
            self.assertEqual(process_employee_attendance(self.f.employee.name,self.f.start),'skipped')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_hr_preview_direct_mark_without_fabricated_work_and_cancel(self):
        self.policy(attendance_hr_short_approval='HR direct approval',sl_free_count=0)
        preview=self.hr('Short Leave',90,save=False)
        self.assertEqual(preview['unpaid_days'],.25)
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))
        result=self.hr('Short Leave',90)
        row=self.attendance()
        self.assertEqual(row.source,'Manual')
        self.assertEqual(row.working_hours,0)
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(process_employee_attendance(self.f.employee.name,self.f.start),'skipped')
        request=frappe.get_doc('Short Leave Request',result['request'])
        request.cancel_request('Synthetic reversal')
        self.assertEqual(self.attendance().processing_status,'Exception')

    def test_hr_request_approval_and_grace_exemption(self):
        self.policy(sl_free_count=0)
        frappe.db.set_value('Attendance Policy',self.shift.attendance_policy,'grace_counts_as_work',1)
        result=self.hr('Short Leave',15,absence_type='Early Departure')
        request=frappe.get_doc('Short Leave Request',result['request'])
        self.assertEqual(request.status,'Pending Approval')
        self.assertEqual(request.deduction_days,0)
        request.approve('HR review')
        self.assertEqual(self.attendance().source,'Manual')

    def test_hr_manual_override_then_return_to_automatic(self):
        self.policy(auto_short_leave=0)
        self.punch(self.f.start,'10:00:00',540)
        from sr_hrms.api.manual_attendance import review_changes
        row=self.attendance()
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            result=review_changes(str(self.f.start),[dict(employee=self.f.employee.name,modified=str(row.modified),status='Half Day',reason='Reviewed HR override')],1)
        self.assertEqual(result['saved'],1)
        self.assertEqual(process_employee_attendance(self.f.employee.name,self.f.start),'skipped')
        self.hr('Return to automatic')
        self.assertEqual(self.attendance().attendance_status,'Present')

    def test_calculated_shortage_payload_cannot_be_forged(self):
        self.policy()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(dict(doctype='Short Leave Request',employee=self.f.employee.name,company=self.f.company.name,
                attendance_date=self.f.start,request_type='Calculated Shortage',from_time=f'{self.f.start} 10:00:00',
                to_time=f'{self.f.start} 19:00:00',calculated_minutes=90,calculation_origin='Punches',reason='Tampering')).insert()

    def test_full_day_suggestion_approval_is_protected(self):
        self.policy(attendance_mode='Automatic with approval')
        self.punch(self.f.start,'10:00:00',540)
        from sr_hrms.api.daily_overview import display_status
        self.assertEqual(display_status(self.attendance(),True),'Needs Review')
        self.hr('Approve suggestion')
        self.assertEqual(self.attendance().source,'Manual')
        self.assertEqual(self.attendance().processing_status,'Manual Override')
        self.assertEqual(process_employee_attendance(self.f.employee.name,self.f.start),'skipped')

    def test_changed_punches_review_cannot_be_bypassed_by_retry(self):
        self.policy(auto_late_sync='HR review')
        row=self.punch(self.f.start,'10:00:00',540)
        frappe.db.set_value('Employee Checkin',row.last_checkout,'time',f'{self.f.start} 17:30:00')
        for _ in range(2):
            process_employee_attendance(self.f.employee.name,self.f.start)
            self.assertEqual(self.attendance().processing_status,'Exception')
            self.assertEqual(self.attendance().custom_sr_pending_status,'Changed punches')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_corrected_full_shift_reverses_short_leave_once(self):
        self.policy(sl_free_count=0)
        self.f.allocation.db_set({'allocated_leaves':1,'total_allocated_leaves':1,'balance_leaves':1})
        row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(self.short().paid_days,.25)
        self.assertEqual(self.f.allocation.reload().balance_leaves,.75)
        frappe.db.set_value('Employee Checkin',row.last_checkout,'time',f'{self.f.start} 19:00:00')
        for _ in range(2):process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.f.allocation.reload().balance_leaves,1)
        self.assertEqual(self.attendance().attendance_status,'Present')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name,'status':'Approved'}))

    def test_reject_insufficient_balance_blocks_automatic_payroll_readiness(self):
        self.policy(sl_free_count=0,sl_insufficient_balance='Reject')
        row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(row.processing_status,'Exception')
        self.assertIn('Insufficient paid leave',row.remarks)
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))
        with self.assertRaises(frappe.ValidationError): self.hr('Short Leave',90,save=False)

    def test_hr_actions_and_stale_quote_are_enforced_on_server(self):
        self.policy(attendance_hr_actions='Short Leave')
        self.punch(self.f.start,'10:00:00',540)
        from sr_hrms.api.manual_attendance import review_changes
        row=self.attendance()
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            result=review_changes(str(self.f.start),[dict(employee=self.f.employee.name,modified=str(row.modified),status='Absent',reason='Forbidden action')],1)
            self.assertEqual(result['saved'],0)
            self.assertTrue(result['errors'])
            from sr_hrms.api.attendance_decisions import review
            with self.assertRaises(frappe.ValidationError):
                review(self.f.employee.name,str(self.f.start),'Short Leave','Stale quote',modified=str(row.modified),minutes=90,save=1,quote='forged')

    def test_grace_excess_only_and_minimum_work_hours_are_configurable(self):
        self.policy(auto_grace_treatment='Excess beyond grace',sl_free_count=0,sl_threshold_minutes=10)
        frappe.db.set_value('Attendance Policy',self.shift.attendance_policy,'grace_counts_as_work',1)
        self.punch(self.f.start,'10:16:00',524)
        self.assertEqual(self.short().requested_minutes,1)
        self.assertEqual(self.short().deduction_days,.25)

    def test_closed_period_blocks_hr_decisions(self):
        self.policy()
        self.punch(self.f.start,'10:00:00',540)
        period=frappe.get_doc(dict(doctype='Attendance Period',company=self.f.company.name,
            period_name='Synthetic closed attendance',from_date=self.f.start,to_date=self.f.start)).insert()
        period.db_set('status','Closed')
        with self.assertRaises(frappe.ValidationError):process_employee_attendance(self.f.employee.name,self.f.start)
        with self.assertRaises(frappe.ValidationError):self.hr('Short Leave',90)

    def test_closing_period_allows_only_its_trusted_processing_context(self):
        from sr_hrms.services.policy_requests import lock_day
        from sr_hrms.services.attendance.rules import _period_processing_context
        period=frappe.get_doc(dict(doctype='Attendance Period',company=self.f.company.name,
            period_name='Synthetic closing attendance',from_date=self.f.start,to_date=self.f.start)).insert()
        period.db_set(dict(status='Processing',close_requested=1))
        for context in (None,'another-period'):
            token=_period_processing_context.set(context)
            try:
                with self.assertRaises(frappe.ValidationError):lock_day(self.f.employee.name,self.f.company.name,self.f.start)
            finally:_period_processing_context.reset(token)
        token=_period_processing_context.set(period.name)
        try:
            lock_day(self.f.employee.name,self.f.company.name,self.f.start)
            period.db_set('status','Closed')
            with self.assertRaises(frappe.ValidationError):lock_day(self.f.employee.name,self.f.company.name,self.f.start)
        finally:_period_processing_context.reset(token)

    def test_combined_late_early_and_overnight_shortage(self):
        self.policy(sl_free_count=0)
        row=self.punch(self.f.start,'10:30:00',450)
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(self.short().requested_minutes,90)
        self.shift.start_time='22:00:00';self.shift.end_time='07:00:00';self.shift.is_overnight_shift=1;self.shift.save()
        row=self.punch(add_days(self.f.start,1),'22:00:00',450)
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(self.short(1).deduction_days,.25)

    def test_minimum_work_and_month_reset(self):
        self.policy(auto_min_work_hours=8)
        row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(row.attendance_status,'Half Day')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_paired_midday_and_dangling_in_require_correct_evidence(self):
        self.policy(sl_allow_midday=1,auto_include_midday=1)
        frappe.db.set_value('Attendance Policy',self.shift.attendance_policy,'checkin_pairing_method','Every Valid IN / OUT Pair')
        for offset, times in [(0,[('IN','10:00:00'),('OUT','13:00:00'),('IN','14:30:00'),('OUT','19:00:00')]),
                              (1,[('IN','10:00:00'),('OUT','13:00:00'),('IN','14:30:00')])]:
            day=add_days(self.f.start,offset)
            for kind,stamp in times:
                frappe.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,company=self.f.company.name,
                    time=f'{day} {stamp}',log_type=kind)).insert()
            process_employee_attendance(self.f.employee.name,day)
        self.assertEqual(self.short().requested_minutes,90)
        self.assertEqual(self.attendance().working_hours,7.5)
        self.assertEqual(self.attendance(1).processing_status,'Exception')

    def test_frozen_manual_allowance_is_not_silently_repriced(self):
        self.policy()
        for offset in (1,2):
            TestShortLeavePremium.request(self,offset).approve('Manual reviewed request')
        row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(row.processing_status,'Exception')
        self.assertIn('allowance order',row.remarks)
        self.assertEqual([self.short(i).deduction_days for i in (1,2)],[0,0])

    def test_shift_gap_mode_can_charge_lateness_despite_makeup_hours(self):
        self.policy(auto_shortage_basis='Shift gaps',sl_free_count=0)
        frappe.db.set_value('Shift Type',self.shift.name,'allow_check_out_after_shift_end_time',60)
        row=self.punch(self.f.start,'10:30:00',540)
        self.assertEqual(row.working_hours,9)
        self.assertEqual(self.short().requested_minutes,30)
        self.assertEqual(self.short().deduction_days,.25)

    def test_scheduler_covers_long_waits_only_for_opted_in_employees(self):
        self.policy(auto_wait_minutes=1440)
        frappe.db.set_value('Shift Type',self.shift.name,'allow_check_out_after_shift_end_time',180)
        from sr_hrms.services.attendance.processor import process_recent_attendance
        from sr_hrms.services.attendance.automation import extra_processing_dates
        days=extra_processing_dates(self.f.company.name)
        self.assertEqual(len(days),2)
        with patch('frappe.enqueue') as enqueue:
            process_recent_attendance()
        extended=[c.kwargs for c in enqueue.call_args_list if c.kwargs.get('company')==self.f.company.name and c.kwargs.get('employee')]
        self.assertEqual({r['from_date'] for r in extended},set(days))
        self.assertTrue(all(r['employee']==self.f.employee.name for r in extended))

    def test_complete_pair_can_finalize_at_shift_end(self):
        self.policy(auto_finalize_at='Shift end')
        frappe.db.set_value('Shift Type',self.shift.name,'allow_check_out_after_shift_end_time',120)
        with patch('sr_hrms.services.attendance.processor.now_datetime',return_value=get_datetime(f'{self.f.start} 19:01:00')),\
             patch('sr_hrms.services.attendance.automation.now_datetime',return_value=get_datetime(f'{self.f.start} 19:01:00')):
            row=self.punch(self.f.start,'10:00:00',450)
        self.assertEqual(row.processing_status,'Processed')
        self.assertEqual(self.short().status,'Approved')

    def test_complete_pair_can_wait_for_punch_window(self):
        self.policy(auto_finalize_at='Punch window end')
        frappe.db.set_value('Shift Type',self.shift.name,'allow_check_out_after_shift_end_time',120)
        for kind,stamp in [('IN','10:00:00'),('OUT','17:30:00')]:
            frappe.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,company=self.f.company.name,
                time=f'{self.f.start} {stamp}',log_type=kind)).insert()
        with patch('sr_hrms.services.attendance.automation.now_datetime',return_value=get_datetime(f'{self.f.start} 19:01:00')):
            self.assertEqual(process_employee_attendance(self.f.employee.name,self.f.start),'skipped')
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))

    def test_refunded_balance_reallocates_to_later_automatic_unpaid_leave(self):
        self.policy()
        self.f.allocation.db_set({'allocated_leaves':.25,'total_allocated_leaves':.25,'balance_leaves':.25})
        for offset in range(4):self.punch(add_days(self.f.start,offset),'10:00:00',450)
        self.assertEqual(self.short(2).paid_days,.25)
        self.assertEqual(self.short(3).unpaid_days,.25)
        row=self.attendance()
        frappe.db.set_value('Employee Checkin',row.last_checkout,'time',f'{self.f.start} 19:00:00')
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.short(2).deduction_days,0)
        self.assertEqual(self.short(3).paid_days,.25)
        self.assertEqual(self.short(3).unpaid_days,0)
        self.assertEqual(self.f.allocation.reload().balance_leaves,0)
        ledger_count=frappe.db.count('Leave Ledger Entry',{'employee':self.f.employee.name})
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(frappe.db.count('Leave Ledger Entry',{'employee':self.f.employee.name}),ledger_count)

    def test_switching_mode_off_does_not_silently_approve_pending_decision(self):
        policy=self.policy(attendance_mode='Automatic with approval')
        self.punch(self.f.start,'10:00:00',540)
        frappe.db.set_value('HR Policy Settings',policy.name,'attendance_mode','Existing flow')
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.attendance().processing_status,'Exception')
        self.assertEqual(self.attendance().custom_sr_pending_status,'Present')

    def test_configuration_validation_and_active_policy_immutability(self):
        for options in [dict(auto_wait_minutes=-1),dict(auto_min_work_hours=25),
                        dict(auto_shortage_basis='Invalid'),dict(auto_finalize_at='Invalid'),
                        dict(short_leave_enabled=0),dict(attendance_hr_actions='Delete payroll'),
                        dict(attendance_hr_short_approval='Invalid'),dict(auto_include_midday=1,sl_allow_midday=0)]:
            with self.subTest(options=options),self.assertRaises(frappe.ValidationError):self.policy(**options)
        policy=self.policy()
        policy.auto_wait_minutes=5
        with self.assertRaises(frappe.ValidationError):policy.save()

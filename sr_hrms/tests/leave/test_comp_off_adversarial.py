"""Adversarial QA invariants and regression coverage for attendance integrity.

Run through the rollback-only local runner; do not seed live financial records.
"""
import json
from datetime import datetime, timedelta
import frappe
from frappe.utils import add_days, getdate, now_datetime, today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios as Setup
from sr_hrms.tests.shared.factories import create_comp_off_attendance
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.payroll import get_comp_off_summary


class TestCompOffAdversarial(FrappeTestCase):
    setUp = Setup.setUp
    schedule = Setup.schedule
    punch = Setup.punch

    def policy(self, **values):
        return self.f.version(comp_off_credit_mode='Automatic from Attendance', **values)

    def evidence(self, **values):
        print('QA_EVIDENCE '+json.dumps(dict(test=self._testMethodName,**values),default=str),flush=True)

    def earned(self):
        return frappe.db.count('Comp Off Ledger Entry',{'employee':self.f.employee.name,'transaction_type':'Earned'})

    def test_legacy_rounding_remains_default_and_exact_is_opt_in(self):
        from sr_hrms.services.attendance.thresholds import classify_hours
        policy=frappe.new_doc('Attendance Policy')
        self.assertEqual(policy.duration_comparison, 'Legacy rounding')
        policy.update(dict(full_day_work_percentage=0, minimum_hours_present=8, minimum_hours_half_day=4))
        self.assertEqual(classify_hours(policy, 14399, legacy_hours=4)[0], 'Half Day')
        policy.duration_comparison='Exact duration'
        for seconds, status in [(14399,'Absent'), (14400,'Half Day'), (28799,'Half Day'), (28800,'Present')]:
            self.assertEqual(classify_hours(policy, seconds, legacy_hours=round(seconds/3600,2))[0], status)

    def test_stale_sync_object_cannot_credit_corrected_exception(self):
        from unittest.mock import patch
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        self.policy()
        with patch('sr_hrms.services.holiday_benefits.sync_attendance_benefit'):
            row=create_comp_off_attendance(self.f.employee,self.f.start)
        stale=frappe.get_doc('Attendance',row.name)
        row.processing_status='Exception';row.save()
        sync_attendance_benefit(stale)
        self.assertEqual(self.earned(),0)

    def test_credit_write_failure_rolls_back_attendance_and_retry_credits_once(self):
        from unittest.mock import patch
        from sr_hrms.services.attendance.processor import run_attendance_processing
        from datetime import datetime, timedelta
        day=getdate(self.f.start)
        self.schedule(start='10:00:00',end='18:00:00',full=8,offs=(day.strftime('%A'),))
        self.policy()
        for kind,hour in [('IN',10),('OUT',18)]:
            gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,
                company=self.f.company.name,time=datetime.combine(day,datetime.min.time())+timedelta(hours=hour),log_type=kind)).insert()
        with patch('sr_hrms.sr_hrms.doctype.holiday_work_request.holiday_work_request.create_comp_off_ledger_entry',side_effect=RuntimeError('Injected ledger failure')):
            log=frappe.get_doc('Attendance Processing Log',run_attendance_processing(self.f.company.name,day,employee=self.f.employee.name))
        self.assertEqual(log.failed_count,1)
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.f.employee.name,'attendance_date':day}))
        self.assertFalse(frappe.db.exists('Holiday Work Request',{'employee':self.f.employee.name}))
        self.assertEqual(self.earned(),0)
        for attempt in range(2):
            log=frappe.get_doc('Attendance Processing Log',run_attendance_processing(self.f.company.name,day,employee=self.f.employee.name))
            self.assertEqual(log.failed_count,0)
        self.assertEqual(self.earned(),1)

    def test_unused_credit_can_be_reversed_before_attendance_correction(self):
        self.policy()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        request=frappe.get_doc('Holiday Work Request', {'employee':self.f.employee.name})
        request.cancel_request('Correct attendance evidence')
        row.processing_status='Exception'; row.save()
        self.assertEqual(get_comp_off_summary(self.f.employee.name,self.f.company.name).balance,0)
        self.assertEqual(row.reload().processing_status,'Exception')

    def test_reserved_credit_blocks_reversal_and_attendance_invalidation(self):
        from sr_hrms.services.payroll import consume_comp_off
        self.policy()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        request=frappe.get_doc('Holiday Work Request', {'employee':self.f.employee.name})
        consume_comp_off(self.f.employee.name,self.f.company.name,today(),.5,'Employee',self.f.employee.name)
        with self.assertRaises(frappe.ValidationError): request.cancel_request('Cannot revoke reserved credit')
        row.processing_status='Exception'
        with self.assertRaises(frappe.ValidationError): row.save()

    def test_credited_attendance_delete_blocked_but_lock_transition_allowed(self):
        self.policy()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        row.processing_status='Locked'; row.save()
        self.assertEqual(self.earned(),1)
        with self.assertRaises(frappe.ValidationError): row.delete()

    def test_manual_interval_cannot_inflate_hours_or_accept_future_times(self):
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        row.manual_in_time=str(self.f.start)+' 10:00:00'
        row.manual_out_time=str(self.f.start)+' 14:00:00'
        with self.assertRaises(frappe.ValidationError): row.save()
        row.reload();row.manual_in_time=str(self.f.start)+' 10:00:00'
        row.manual_out_time=str(add_days(today(),1))+' 18:00:00'
        with self.assertRaises(frappe.ValidationError): row.save()

    def test_direct_application_cannot_bypass_missing_evidence_restriction(self):
        version=self.f.version(comp_off_credit_mode='Application + HR Approval',allow_hr_direct=0)
        create_comp_off_attendance(self.f.employee,self.f.start)
        request=frappe.get_doc(dict(doctype='Holiday Work Request',employee=self.f.employee.name,
            work_date=self.f.start,comp_off_days=1,reason='No evidence')).insert()
        request.submit_for_approval()
        with self.assertRaises(frappe.ValidationError): request.approve()
        self.assertEqual(self.earned(),0)

    def test_draft_requested_full_day_reconciles_to_actual_half_day(self):
        self.policy()
        draft=frappe.get_doc(dict(doctype='Holiday Work Request',employee=self.f.employee.name,
            work_date=self.f.start,comp_off_days=1,reason='Keep original reason')).insert()
        row=create_comp_off_attendance(self.f.employee,self.f.start,hours=4)
        draft.reload()
        self.assertEqual(draft.status,'Approved');self.assertEqual(draft.comp_off_days,.5)
        self.assertEqual(draft.reason,'Keep original reason')
        row.save();self.assertEqual(self.earned(),1)

    def test_overnight_pair_keeps_single_work_date_and_replays_once(self):
        day=getdate(self.f.start)
        shift, _ = self.schedule(start='22:00:00',end='23:00:00',full=8,offs=(day.strftime('%A'),))
        shift.end_time='06:00:00';shift.is_overnight_shift=1;shift.save()
        self.policy()
        row=self.punch(day,'22:00:00',480)
        self.assertEqual(row.working_hours,8);self.assertEqual(self.earned(),1)
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        sync_attendance_benefit(row);self.assertEqual(self.earned(),1)

    def test_used_punch_cannot_be_rewritten_even_by_administrator(self):
        from frappe.utils import add_to_date
        day=getdate(self.f.start)
        self.schedule(start='10:00:00',end='18:00:00',full=8,offs=(day.strftime('%A'),))
        self.policy()
        row=self.punch(day,'10:00:00',480)
        punch=frappe.get_doc('Employee Checkin',row.last_checkout)
        punch.time=add_to_date(punch.time,hours=-4)
        with self.assertRaises(frappe.ValidationError): punch.save()
        self.assertEqual(self.earned(),1)

    def test_abandoned_draft_must_not_silently_block_automatic_credit(self):
        self.policy()
        draft=frappe.get_doc(dict(doctype='Holiday Work Request',employee=self.f.employee.name,
            work_date=self.f.start,comp_off_days=1,reason='Unsubmitted draft')).insert()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        self.evidence(attendance=row.processing_status,request=draft.reload().status,earned=self.earned())
        self.assertEqual(self.earned(),1,'Eligible automatic attendance was silently blocked by an unsubmitted draft')

    def test_approved_credit_must_not_remain_spendable_after_attendance_exception(self):
        self.policy()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        rejected=False
        try:
            row.processing_status='Exception';row.save()
        except frappe.ValidationError:
            rejected=True
        balance=get_comp_off_summary(self.f.employee.name,self.f.company.name).balance
        self.evidence(update_rejected=rejected,processing=frappe.db.get_value('Attendance',row.name,'processing_status'),balance=balance)
        self.assertTrue(rejected or balance==0,'Attendance became Exception but its approved credit remains spendable')

    def test_moving_approved_attendance_date_must_not_create_two_credits(self):
        self.policy()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        original=str(row.attendance_date)
        rejected=False
        try:
            row.attendance_date=add_days(self.f.start,1);row.save()
        except frappe.ValidationError:
            rejected=True
        rows=frappe.get_all('Holiday Work Request',filters={'employee':self.f.employee.name},fields=['work_date','status'])
        self.evidence(update_rejected=rejected,original_date=original,requests=rows,earned=self.earned())
        self.assertLessEqual(self.earned(),1,'Moving one attendance record created a second earned credit without reversing the first')

    def test_no_punch_evidence_cannot_bypass_disabled_hr_direct_credit(self):
        self.policy(allow_hr_direct=0)
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        self.evidence(source=row.source,processing=row.processing_status,
            first=row.first_checkin,last=row.last_checkout,allow_hr_direct=0,earned=self.earned())
        self.assertEqual(self.earned(),0,'Automatic credit accepted manually asserted hours without punches while direct HR credit is disabled')

    def test_reusing_one_punch_pair_on_two_dates_must_not_double_credit(self):
        start=getdate(self.f.start)
        days=(start.strftime('%A'),getdate(add_days(start,1)).strftime('%A'))
        shift,schedule=self.schedule(full=8,offs=days)
        self.policy()
        row=self.punch(start,'10:00:00',480)
        rejected=False
        try:
            gateway.get_doc(dict(doctype='Attendance',employee=self.f.employee.name,company=self.f.company.name,
                attendance_date=add_days(start,1),attendance_status='Weekly Off',processing_status='Processed',
                source='Automatic',working_hours=8,shift_type=shift.name,work_schedule=schedule.name,
                first_checkin=row.first_checkin,last_checkout=row.last_checkout)).insert()
        except frappe.ValidationError:
            rejected=True
        self.evidence(second_record_rejected=rejected,earned=self.earned(),original_date=str(start))
        self.assertLessEqual(self.earned(),1,'The same punch evidence credited two different work dates')

    def test_less_than_half_day_must_not_round_up_to_half_day(self):
        shift, _ = self.schedule(full=8)
        frappe.db.set_value('Attendance Policy', shift.attendance_policy, 'duration_comparison', 'Exact duration')
        row=self.punch(self.f.start,'10:00:00',239+59/60)
        self.evidence(seconds=14399,status=row.attendance_status,stored_hours=row.working_hours)
        self.assertEqual(row.attendance_status,'Absent')

    def test_less_than_full_day_must_not_round_up_to_present(self):
        shift, _ = self.schedule(full=8)
        frappe.db.set_value('Attendance Policy', shift.attendance_policy, 'duration_comparison', 'Exact duration')
        row=self.punch(self.f.start,'10:00:00',479+59/60)
        self.evidence(seconds=28799,status=row.attendance_status,stored_hours=row.working_hours)
        self.assertEqual(row.attendance_status,'Half Day')

    def test_future_checkout_cannot_finalise_present_and_ot(self):
        self.schedule(start='10:00:00',end='18:00:00',full=8,ot=True)
        # A deterministic clock during the work day; both IN/OUT travel through
        # the normal checkin controller, not raw SQL or mocked attendance logic.
        from unittest.mock import patch
        day=getdate(today());clock=datetime.combine(day,datetime.strptime('11:00:00','%H:%M:%S').time())
        rejected=False;row=None
        try:
            with patch('sr_hrms.services.attendance.processor.now_datetime',return_value=clock):
                row=self.punch(day,'10:00:00',540)
        except frappe.ValidationError:
            rejected=True
        self.evidence(rejected=rejected,status=row.attendance_status if row else None,
            processing=row.processing_status if row else None,ot=row.overtime_minutes if row else None,
            clock=str(clock),checkout=str(datetime.combine(day,datetime.strptime('19:00:00','%H:%M:%S').time())))
        self.assertTrue(rejected or not row or row.processing_status!='Processed' or row.attendance_status!='Present',
            'Uncompleted future work already became processed Present attendance')

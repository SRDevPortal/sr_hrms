from unittest.mock import patch
from datetime import datetime,timedelta
import frappe
from frappe.utils import add_days,getdate
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_half_day_priority import TestHalfDayPriority
from sr_hrms.api.manual_attendance import review_changes
from sr_hrms.services.attendance.processor import process_employee_attendance
from unittest import TestCase


class TestPresenceEvidenceUnit(TestCase):
    def test_missing_pair_never_becomes_payable_present(self):
        from sr_hrms.services.attendance.time_marking import require_complete_evidence
        for values in ({},{'first_checkin':'in'},{'last_checkout':'out'},{'manual_in_time':'2026-10-01 10:00:00'}):
            row=frappe._dict(attendance_status='Present',processing_status='Processed',**values)
            require_complete_evidence(row)
            self.assertEqual(row.processing_status,'Exception')
            self.assertEqual(row.custom_sr_pending_status,'Missing Punch')

    def test_complete_evidence_preserves_calculated_result(self):
        from sr_hrms.services.attendance.time_marking import require_complete_evidence
        for values in ({'first_checkin':'in','last_checkout':'out'},
                {'manual_in_time':'2026-10-01 10:00:00','manual_out_time':'2026-10-01 15:00:00'}):
            row=frappe._dict(attendance_status='Half Day',processing_status='Processed',**values)
            require_complete_evidence(row)
            self.assertEqual(row.attendance_status,'Half Day')
            self.assertEqual(row.processing_status,'Processed')

    def test_unfinished_shift_stays_provisional(self):
        from sr_hrms.services.attendance.time_marking import require_complete_evidence
        row=frappe._dict(first_checkin='in',last_checkout='out',processing_status='Draft')
        require_complete_evidence(row)
        self.assertEqual(row.custom_sr_pending_status,'Awaiting shift completion')

    def test_mode_requires_explicit_opt_in(self):
        from sr_hrms.services.attendance.time_marking import enabled
        self.assertFalse(enabled(None))
        self.assertFalse(enabled(frappe._dict()))
        self.assertTrue(enabled(frappe._dict(attendance_time_based_marking=1)))


class TestTimeMarking(FrappeTestCase):
    setUp=TestHalfDayPriority.setUp
    configure=TestHalfDayPriority.configure
    policy=TestHalfDayPriority.policy
    punch=TestHalfDayPriority.punch
    attendance=TestHalfDayPriority.attendance
    short=TestHalfDayPriority.short

    def enable(self,**kwargs):
        self.configure()
        return self.policy(attendance_time_based_marking=1,**kwargs)

    def mark(self,offset=0,minutes=None,start='10:00:00',status='Present',save=True,**extra):
        day=getdate(add_days(self.f.start,offset));e=self.f.employee.name
        old=frappe.db.get_value('Attendance',{'employee':e,'attendance_date':day},['name','modified'],as_dict=True)
        args=dict(employee=e,status=status,modified=str(old.modified) if old else None,reason='Synthetic time marking UAT')
        if minutes is not None:
            first=datetime.fromisoformat(str(day)+' '+start)
            args.update(manual_in=str(first),manual_out=str(first+timedelta(minutes=minutes)),break_minutes=0)
        args.update(extra)
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            before=frappe.db.count('Short Leave Request')
            with patch('sr_hrms.services.people_notifications.send_once') as notify:
                preview=review_changes(str(day),[args])
                notify.assert_not_called()
            self.assertEqual(frappe.db.count('Short Leave Request'),before,'Preview must not create requests')
            if preview.get('errors'):frappe.throw(preview['errors'][0]['message'])
            self.assertFalse(preview.get('errors'),preview)
            if save:
                result=review_changes(str(day),[args],save=1,quote=preview['quote'])
                self.assertEqual(result['saved'],1)
        return preview

    def test_present_five_hours_becomes_half_day_without_fake_punches(self):
        self.enable()
        preview=self.mark(minutes=300)
        self.assertEqual(preview['preview'][0]['new']['status'],'Half Day')
        self.assertEqual(self.attendance().attendance_status,'Half Day')
        self.assertEqual(self.attendance().custom_sr_presence_choice,'Present')
        self.assertEqual(self.attendance().working_hours,5)
        self.assertFalse(frappe.db.exists('Employee Checkin',{'employee':self.f.employee.name}))
        self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(self.attendance().attendance_status,'Half Day')

    def test_manual_times_short_leave_allowance_and_replay(self):
        self.enable()
        from sr_hrms.services.leave_accrual import accrue_policy
        accrue_policy(self.f.leave_policy.name)
        for offset,minutes,days in [(0,450,0),(1,450,0),(2,450,.25),(3,449,.5)]:
            self.mark(offset,minutes)
            request=self.short(offset)
            self.assertEqual(request.deduction_days,days)
            self.assertEqual(request.calculation_origin,'HR times')
        before=self.f.allocation.reload().balance_leaves
        last=self.short(3).name
        self.mark(3,449)
        process_employee_attendance(self.f.employee.name,add_days(self.f.start,3))
        self.assertEqual(self.short(3).name,last)
        self.assertEqual(self.f.allocation.reload().balance_leaves,before)

    def test_demo_02_times_follow_same_rules_as_device_punches(self):
        self.enable()
        self.mark(minutes=359,start='10:06:00')
        manual=self.attendance();request=self.short()
        self.assertEqual(request.deduction_days,.5)
        self.assertAlmostEqual(manual.working_hours,359/60,places=5)
        device=self.punch(add_days(self.f.start,1),'10:06:00',359)
        self.assertEqual(device.attendance_status,manual.attendance_status)
        self.assertEqual(self.short(1).deduction_days,request.deduction_days)

    def test_missing_times_require_review_and_absent_conflict_is_rejected(self):
        self.enable()
        self.mark()
        self.assertEqual(self.attendance().processing_status,'Exception')
        self.assertEqual(self.attendance().custom_sr_pending_status,'Missing Punch')
        self.punch(add_days(self.f.start,1),'10:00:00',300)
        with self.assertRaisesRegex(frappe.ValidationError,'conflicts'):
            self.mark(1,status='Absent')

    def test_explicit_override_requires_opt_in_and_direct_edits_blocked(self):
        self.enable()
        with self.assertRaises(frappe.PermissionError):self.mark(minutes=300,override_result=1)
        self.mark(minutes=300)
        doc=self.attendance();doc.attendance_status='Present'
        with self.assertRaisesRegex(frappe.ValidationError,'workflow'):doc.save()

    def test_authorized_override_is_explicit_and_audited(self):
        self.enable(attendance_allow_status_override=1)
        self.mark(minutes=300,override_result=1)
        doc=self.attendance()
        self.assertEqual(doc.attendance_status,'Present')
        self.assertEqual(doc.processing_status,'Manual Override')
        self.assertTrue(frappe.db.exists('Comment',{'reference_doctype':'Attendance','reference_name':doc.name}))

    def test_legacy_present_selection_remains_unchanged(self):
        self.configure();self.policy()
        self.mark(minutes=300)
        self.assertEqual(self.attendance().attendance_status,'Present')

    def test_preview_quote_is_required(self):
        self.enable()
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            with self.assertRaisesRegex(frappe.ValidationError,'preview'):
                review_changes(self.f.start,[dict(employee=self.f.employee.name,status='Absent',reason='UAT')],save=1)

    def test_approval_mode_keeps_short_leave_pending_until_review(self):
        self.enable(attendance_mode='Automatic with approval')
        self.mark(minutes=449)
        self.assertEqual(self.attendance().processing_status,'Exception')
        request=self.short();self.assertEqual(request.status,'Pending Approval')
        request.approve('HR verified times')
        self.assertEqual(self.short().status,'Approved')
        self.assertEqual(self.attendance().processing_status,'Processed')

    def test_invalid_time_returns_row_error_in_time_based_mode(self):
        self.enable()
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name), patch('frappe.sendmail') as email:
            for save in (0, 1):
                args=dict(employee=self.f.employee.name,status='Present',reason='Invalid-time regression',
                    manual_in=str(self.f.start)+' 10:00:00',manual_out=str(self.f.start)+' 25:00:00')
                result=review_changes(self.f.start,[args],save=save)
                self.assertEqual(result['saved'],0)
                self.assertIn('valid OUT date and time',result['errors'][0]['message'])
            self.assertFalse(frappe.db.exists('Attendance',{'employee':self.f.employee.name}))
            self.assertFalse(frappe.db.exists('Short Leave Request',{'employee':self.f.employee.name}))
            email.assert_not_called()

    def test_changed_times_invalidate_preview(self):
        self.enable()
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            args=dict(employee=self.f.employee.name,status='Present',reason='UAT',
                manual_in=str(self.f.start)+' 10:00:00',manual_out=str(self.f.start)+' 15:00:00')
            preview=review_changes(self.f.start,[args])
            args['manual_out']=str(self.f.start)+' 19:00:00'
            with self.assertRaisesRegex(frappe.ValidationError,'preview'):
                review_changes(self.f.start,[args],save=1,quote=preview['quote'])
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.f.employee.name}))

    def test_needs_review_blocks_period_close(self):
        self.enable();self.mark()
        period=frappe.get_doc(dict(doctype='Attendance Period',company=self.f.company.name,
            period_name='Missing times UAT',from_date=self.f.start,to_date=self.f.start)).insert()
        with self.assertRaisesRegex(frappe.ValidationError,'Exception'):
            period._validate_ready_to_close()

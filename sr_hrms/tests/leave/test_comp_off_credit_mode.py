"""Work-date policy routing, credit idempotency and safety for comp-off modes."""
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days, now_datetime, add_to_date
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios as Setup
from sr_hrms.tests.shared.factories import create_comp_off_attendance
from sr_hrms.services.holiday_benefits import sync_attendance_benefit

AUTO = 'Automatic from Attendance'
APPLICATION = 'Application + HR Approval'


class TestCompOffCreditMode(FrappeTestCase):
    setUp = Setup.setUp
    schedule = Setup.schedule
    punch = Setup.punch

    def version(self, **values):
        return self.f.version(comp_off_credit_mode=values.pop('comp_off_credit_mode', AUTO), **values)

    def request(self, days=1):
        return frappe.get_doc(dict(doctype='Holiday Work Request', employee=self.f.employee.name,
            work_date=str(self.f.start), comp_off_days=days, reason='Mode verification')).insert()

    def requests(self):
        return frappe.get_all('Holiday Work Request', filters={'employee': self.f.employee.name}, pluck='name')

    def test_new_policy_defaults_to_attendance_and_invalid_mode_rejected(self):
        self.assertEqual(frappe.new_doc('HR Policy Settings').comp_off_credit_mode, AUTO)
        with self.assertRaises(frappe.ValidationError):
            self.version(comp_off_credit_mode='Unrecognised')

    def test_automatic_full_half_thresholds_and_replay(self):
        self.version()
        for hours, days in [(3.99, 0), (4, .5), (7.99, .5), (8, 1)]:
            with self.subTest(hours=hours):
                frappe.db.savepoint('credit_case')
                row=create_comp_off_attendance(self.f.employee, self.f.start, hours)
                sync_attendance_benefit(row);sync_attendance_benefit(row)
                names=self.requests()
                self.assertEqual(len(names), int(bool(days)))
                if days:
                    request=frappe.get_doc('Holiday Work Request',names[0])
                    self.assertEqual(request.status,'Approved')
                    self.assertEqual(request.credit_source,'Recorded attendance')
                    self.assertEqual(request.comp_off_days,days)
                    self.assertEqual(frappe.db.count('Comp Off Ledger Entry',{'reference_name':request.name}),1)
                frappe.db.rollback(save_point='credit_case')

    def test_application_mode_requires_explicit_approval(self):
        self.version(comp_off_credit_mode=APPLICATION, attendance_benefit_workflow='Automatic Approval')
        create_comp_off_attendance(self.f.employee,self.f.start)
        self.assertFalse(self.requests())
        assignment=frappe.get_doc('Work Schedule Assignment',{'employee':self.f.employee.name})
        assignment.to_date=self.f.end;assignment.save()
        request=self.request();request.submit_for_approval()
        self.assertFalse(request.comp_off_ledger_entry)
        request.approve()
        self.assertEqual(request.status,'Approved')
        self.assertTrue(request.comp_off_ledger_entry)
        with self.assertRaises(frappe.ValidationError):request.approve()

    def test_application_rejection_creates_no_credit(self):
        self.version(comp_off_credit_mode=APPLICATION)
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        request=self.request();request.submit_for_approval();request.reject('Not eligible under reviewed request')
        sync_attendance_benefit(row)
        self.assertEqual(frappe.db.count('Comp Off Ledger Entry',{'employee':self.f.employee.name}),0)

    def test_attendance_pending_approval_mode_is_preserved(self):
        self.version(comp_off_credit_mode='Attendance + HR Approval')
        create_comp_off_attendance(self.f.employee,self.f.start)
        request=frappe.get_doc('Holiday Work Request',self.requests()[0])
        self.assertEqual(request.status,'Pending Approval')
        self.assertFalse(request.comp_off_ledger_entry)
        request.approve();self.assertTrue(request.comp_off_ledger_entry)

    def test_work_date_mode_not_todays_mode_controls_comp_off(self):
        historical=self.version(comp_off_credit_mode=APPLICATION)
        current=frappe.copy_doc(historical)
        current.effective_from=add_days(self.f.start,1)
        current.comp_off_credit_mode=AUTO
        current.insert()
        with patch('sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today',return_value=self.f.start):
            current.activate_policy()
        create_comp_off_attendance(self.f.employee,self.f.start)
        self.assertFalse(self.requests())

    def test_double_pay_keeps_its_separate_workflow(self):
        self.version(weekly_off_benefit='Double pay',attendance_benefit_workflow='Employee / HR Request')
        create_comp_off_attendance(self.f.employee,self.f.start)
        self.assertFalse(self.requests())
        request=self.request();request.submit_for_approval();request.approve()
        self.assertEqual(request.benefit_type,'Double pay')
        self.assertFalse(request.comp_off_ledger_entry)

    def test_no_benefit_and_exception_attendance_do_not_credit(self):
        version=self.version(weekly_off_benefit='No benefit')
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        self.assertFalse(self.requests())
        version.weekly_off_benefit='Comp-off leave'
        row.processing_status='Exception'
        row.save()  # Eligibility uses authoritative persisted evidence, not unsaved form values.
        with patch('sr_hrms.services.hr_policy.policy_for',return_value=version):
            sync_attendance_benefit(row)
        self.assertFalse(self.requests())

    def test_future_work_times_do_not_credit_even_on_past_work_date(self):
        version=self.version(comp_off_credit_mode=APPLICATION)
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        future=add_to_date(now_datetime(),hours=24)
        row.db_set('out_time',future)
        row.reload();version.comp_off_credit_mode=AUTO
        with patch('sr_hrms.services.hr_policy.policy_for',return_value=version):
            sync_attendance_benefit(row)
            self.assertFalse(self.requests())
            request=self.request();request.submit_for_approval()
            with self.assertRaisesRegex(frappe.ValidationError,'Future work times'):
                request.approve()

    def test_cancelled_automatic_credit_is_not_resurrected(self):
        self.version()
        row=create_comp_off_attendance(self.f.employee,self.f.start)
        request=frappe.get_doc('Holiday Work Request',self.requests()[0])
        row.working_hours=4
        with self.assertRaises(frappe.ValidationError):row.save()
        request.cancel_request('Correct the worked duration')
        row.reload();row.working_hours=4;row.save()
        sync_attendance_benefit(row)
        self.assertEqual(len(self.requests()),1)
        self.assertEqual(request.reload().status,'Cancelled')
        corrected=self.request(.5);corrected.submit_for_approval();corrected.approve()
        self.assertEqual(corrected.comp_off_days,.5)

    def test_manual_duplicate_cannot_credit_an_automatic_day_twice(self):
        self.version()
        create_comp_off_attendance(self.f.employee,self.f.start)
        duplicate=self.request();duplicate.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):duplicate.approve()
        self.assertEqual(frappe.db.count('Comp Off Ledger Entry',{'employee':self.f.employee.name,'transaction_type':'Earned'}),1)

    def test_automatic_credit_uses_precise_punch_duration(self):
        self.schedule(full=6,offs=(getdate(self.f.start).strftime('%A'),))
        self.version(full_day_hours=6,half_day_hours=4)
        for minutes,days in [(239+59/60,0),(359+59/60,.5),(360,1)]:
            with self.subTest(minutes=minutes):
                frappe.db.savepoint('seconds_case')
                row=self.punch(self.f.start,'10:00:00',minutes)
                self.assertAlmostEqual(row.working_hours,minutes/60,places=5)
                names=self.requests();self.assertEqual(len(names),int(bool(days)))
                if days:self.assertEqual(frappe.get_doc('Holiday Work Request',names[0]).comp_off_days,days)
                frappe.db.rollback(save_point='seconds_case')

    def test_only_application_mode_sends_awaiting_approval_alert(self):
        for mode in (AUTO, APPLICATION):
            with self.subTest(mode=mode):
                frappe.db.savepoint('notification_case')
                self.version(comp_off_credit_mode=mode)
                with patch('sr_hrms.services.people_notifications.hr_users',return_value=['Administrator']), \
                        patch('sr_hrms.services.people_notifications.send_once') as notify:
                    create_comp_off_attendance(self.f.employee,self.f.start)
                    if mode==APPLICATION:
                        request=self.request();request.submit_for_approval()
                    subjects=[call.args[2] for call in notify.call_args_list]
                    self.assertEqual(any('awaiting approval' in subject for subject in subjects),mode==APPLICATION)
                frappe.db.rollback(save_point='notification_case')

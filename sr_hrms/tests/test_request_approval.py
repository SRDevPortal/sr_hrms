from unittest.mock import patch
import frappe
from frappe.utils import add_days, today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.attendance.test_device_attendance import TestDeviceAttendance
from sr_hrms.tests.shared.factories import create_user, assign_company, create_employee
from sr_hrms.services import request_approval as routing


class RequestApprovalTests(FrappeTestCase):
    def setUp(self):
        self.f = TestDeviceAttendance(methodName='runTest'); self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.company = self.f.company.name
        self.person = self.f.employee.name
        self.day = str(self.f.attendance_date)
        self.hr = create_user('HR HRO'); assign_company(self.hr,self.f.company)
        self.tl = create_user('Employee HRO'); assign_company(self.tl,self.f.company)
        self.other = create_user('Employee HRO'); assign_company(self.other,self.f.company)
        self.owner = create_user('Employee HRO'); assign_company(self.owner,self.f.company)
        with patch('sr_hrms.services.employee_activation.invite_on_activation'):
            leader = create_employee(self.f.company,self.f.masters,user_id=self.tl.name)
        frappe.db.set_value('Employee',self.person,{'reports_to':leader.name,'custom_sr_manager':leader.name,'user_id':self.owner.name})
        self.leader = leader.name

    def mode(self,value):
        doc = frappe.get_doc('Company',self.company)
        doc.custom_sr_regularization_approval = doc.custom_sr_roster_approval = value
        doc.save(ignore_permissions=True)

    def correction(self):
        return frappe.get_doc(dict(doctype='Attendance Regularization',employee=self.person,
            attendance_date=self.day,request_type='Incorrect Time',requested_in_time=self.day+' 09:00:00',
            requested_out_time=self.day+' 18:00:00',reason='Synthetic ordered approval')).insert(ignore_permissions=True)

    def roster(self):
        return frappe.get_doc(dict(doctype='Work Schedule Exception',employee=self.person,company=self.company,
            attendance_date=add_days(today(),7),day_type='Weekly Off',reason='Synthetic roster')).insert(ignore_permissions=True)

    def submit(self,doc):
        doc.submit_for_approval() if doc.doctype=='Attendance Regularization' else doc.activate_exception()

    def test_legacy_hr_only_defaults_still_apply_immediately(self):
        for doc in (self.correction(),self.roster()):
            self.submit(doc)
            if doc.doctype=='Attendance Regularization': doc.approve()
            self.assertIn(doc.reload().status,('Applied','Active'))

    def test_two_stage_correction_then_applies_attendance_once(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        self.assertEqual(doc.custom_sr_approval_stage,'TL')
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.person,'attendance_date':self.day}))
        frappe.set_user(self.hr.name)
        with self.assertRaises(frappe.PermissionError): doc.approve('Skip TL',expected_stage='TL')
        frappe.set_user(self.tl.name)
        self.assertTrue(frappe.has_permission(doc.doctype,'read',doc))
        self.assertIn(doc.name,frappe.get_list(doc.doctype,pluck='name'))
        doc.approve('TL checked punches',expected_stage='TL')
        self.assertEqual(doc.reload().status,'Pending Approval')
        self.assertEqual(doc.custom_sr_approval_stage,'HR')
        with self.assertRaises(frappe.ValidationError): doc.approve('Double click',expected_stage='TL')
        frappe.set_user(self.hr.name)
        doc.approve('HR verified',expected_stage='HR')
        self.assertEqual(doc.reload().status,'Applied')
        self.assertEqual(frappe.db.count('Attendance',{'employee':self.person,'attendance_date':self.day}),1)

    def test_roster_applies_only_after_both_stages_and_can_withdraw(self):
        self.mode('TL then HR'); frappe.set_user(self.owner.name)
        doc=self.roster(); self.submit(doc)
        self.assertTrue(frappe.has_permission(doc.doctype,'read',doc))
        from sr_hrms.services.schedule_exceptions import effective_day
        self.assertEqual(effective_day(self.person,doc.attendance_date,'original'),'original')
        frappe.set_user(self.tl.name); doc.approve('TL roster review',expected_stage='TL')
        self.assertEqual(effective_day(self.person,doc.attendance_date,'original'),'original')
        frappe.set_user(self.hr.name); doc.approve('HR roster review',expected_stage='HR')
        self.assertEqual(doc.reload().status,'Active')
        self.assertFalse(effective_day(self.person,doc.attendance_date,None).is_working_day)
        doc.withdraw_exception(); self.assertEqual(doc.reload().status,'Draft')
        self.assertEqual(effective_day(self.person,doc.attendance_date,'original'),'original')

    def test_snapshot_survives_company_setting_and_manager_changes(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        self.mode('HR only')
        frappe.db.set_value('Employee',self.person,{'reports_to':None,'custom_sr_manager':None})
        frappe.set_user(self.hr.name)
        with self.assertRaises(frappe.PermissionError): doc.approve('Changed policy',expected_stage='TL')
        frappe.set_user(self.tl.name); doc.approve('Original TL',expected_stage='TL')
        self.assertEqual(doc.reload().custom_sr_approval_stage,'HR')

    def test_preexisting_hr_pending_request_does_not_gain_new_stage(self):
        doc=self.correction(); self.submit(doc); self.mode('TL then HR')
        frappe.set_user(self.hr.name); doc.approve()
        self.assertEqual(doc.reload().status,'Applied')

    def test_disabled_or_missing_tl_blocks_submission(self):
        self.mode('TL then HR'); doc=self.correction()
        frappe.db.set_value('User',self.tl.name,'enabled',0)
        with self.assertRaises(frappe.ValidationError): self.submit(doc)
        self.assertEqual(doc.reload().status,'Draft')

    def test_reject_at_tl_keeps_attendance_unchanged(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        frappe.set_user(self.tl.name); doc.reject('Evidence missing',expected_stage='TL')
        self.assertEqual(doc.reload().status,'Rejected')
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.person,'attendance_date':self.day}))

    def test_unauthorized_user_cannot_read_or_review(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        frappe.set_user(self.other.name)
        self.assertFalse(frappe.has_permission(doc.doctype,'read',doc))
        self.assertNotIn(doc.name,frappe.get_list(doc.doctype,pluck='name'))
        with self.assertRaises(frappe.PermissionError): doc.approve('Wrong user',expected_stage='TL')

    def test_no_self_or_same_person_two_stage_approval(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        frappe.set_user(self.owner.name)
        with self.assertRaises(frappe.PermissionError): doc.approve('Own request',expected_stage='TL')
        frappe.set_user('Administrator'); self.tl.add_roles('HR HRO')
        frappe.set_user(self.tl.name); doc.approve('TL evidence',expected_stage='TL')
        with self.assertRaises(frappe.PermissionError): doc.approve('Also HR',expected_stage='HR')

    def test_cannot_tamper_snapshot_stage_or_pending_details(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        doc.custom_sr_approval_mode='HR only'; doc.custom_sr_approval_stage='HR'
        doc.save(ignore_permissions=True)
        self.assertEqual(doc.reload().custom_sr_approval_stage,'TL')
        doc.reason='Changed after submission'
        with self.assertRaises(frappe.ValidationError): doc.save(ignore_permissions=True)

    def test_failed_final_application_preserves_hr_stage(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        frappe.set_user(self.tl.name); doc.approve('TL evidence',expected_stage='TL')
        frappe.set_user(self.hr.name)
        with patch('sr_hrms.services.attendance.processor.process_employee_attendance',side_effect=RuntimeError('processing unavailable')):
            with self.assertRaises(RuntimeError): doc.approve('HR evidence',expected_stage='HR')
        self.assertEqual(doc.reload().custom_sr_approval_stage,'HR')
        self.assertEqual(doc.status,'Pending Approval')
        doc.approve('Retry HR evidence',expected_stage='HR')
        self.assertEqual(doc.reload().status,'Applied')

    def test_roster_quota_failure_keeps_pending_hr_stage_and_audit(self):
        self.mode('TL then HR'); doc=self.roster(); self.submit(doc)
        frappe.set_user(self.tl.name); doc.approve('TL evidence',expected_stage='TL')
        before=doc.reload().custom_sr_approval_history
        frappe.set_user(self.hr.name)
        with patch('sr_hrms.services.rotational_off.month_balance',return_value={'overdrawn':True}):
            with self.assertRaises(frappe.ValidationError): doc.approve('HR evidence',expected_stage='HR')
        self.assertEqual(doc.reload().status,'Pending Approval')
        self.assertEqual(doc.custom_sr_approval_stage,'HR')
        self.assertEqual(doc.custom_sr_approval_history,before)
        doc.approve('Retry HR evidence',expected_stage='HR')
        self.assertEqual(doc.reload().status,'Active')

    def test_roster_rejection_retains_history_and_has_no_schedule_effect(self):
        self.mode('TL then HR'); doc=self.roster(); self.submit(doc)
        frappe.set_user(self.tl.name); doc.reject('Unavailable',expected_stage='TL')
        self.assertEqual(doc.reload().status,'Rejected')
        from sr_hrms.services.schedule_exceptions import effective_day
        self.assertEqual(effective_day(self.person,doc.attendance_date,'original'),'original')
        frappe.set_user('Administrator')
        with self.assertRaises(frappe.ValidationError): frappe.delete_doc(doc.doctype,doc.name)

    def test_tl_moved_to_another_company_loses_request_visibility(self):
        self.mode('TL then HR'); doc=self.correction(); self.submit(doc)
        frappe.db.set_value('Employee',self.leader,'company','Foreign company')
        frappe.set_user(self.tl.name)
        self.assertFalse(frappe.has_permission(doc.doctype,'read',doc))
        self.assertNotIn(doc.name,frappe.get_list(doc.doctype,pluck='name'))
        with self.assertRaises(frappe.PermissionError): doc.approve('Old TL',expected_stage='TL')

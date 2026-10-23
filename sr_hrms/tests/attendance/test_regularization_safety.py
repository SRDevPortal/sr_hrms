import frappe
from unittest.mock import patch
from frappe.utils import add_days, getdate, today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.attendance.test_device_attendance import TestDeviceAttendance
from sr_hrms.services import employee_gateway

class TestRegularizationSafety(FrappeTestCase):
    def setUp(self):
        self.fixture=TestDeviceAttendance(methodName='runTest');self.fixture.setUp()
        self.day=str(self.fixture.attendance_date);self.employee=self.fixture.employee.name

    def request(self, **values):
        fields=dict(doctype='Attendance Regularization',employee=self.employee,attendance_date=self.day,
            request_type='Incorrect Time',requested_in_time=self.day+' 09:00:00',
            requested_out_time=self.day+' 18:00:00',reason='Correction safety regression')
        fields.update(values)
        return frappe.get_doc(fields).insert(ignore_permissions=True)

    def test_approve_applies_without_queue_and_retries_are_idempotent(self):
        request=self.request();request.submit_for_approval()
        with patch.object(frappe,'enqueue') as queue:
            request.approve()
            self.assertEqual(request.status,'Applied')
            self.assertFalse(any(call.args and 'run_attendance_processing' in str(call.args[0]) for call in queue.call_args_list))
        attendance=request.applied_attendance
        request.approve();request.apply_approved()
        self.assertEqual(request.applied_attendance,attendance)
        self.assertEqual(frappe.db.count('Attendance',{'employee':self.employee,'attendance_date':self.day}),1)
        self.assertEqual(frappe.db.count('Employee Checkin',{'employee':self.employee}),0)

    def test_missing_requested_times_cannot_submit(self):
        for kind,start,end in [('Missing IN',None,self.day+' 18:00:00'),('Missing OUT',self.day+' 09:00:00',None),('Other',None,None)]:
            frappe.db.savepoint('missing_times')
            request=self.request(request_type=kind,requested_in_time=start,requested_out_time=end)
            with self.assertRaises(frappe.ValidationError):request.submit_for_approval()
            frappe.db.rollback(save_point='missing_times')

    def test_invalid_dates_and_intervals(self):
        for values in [dict(attendance_date=add_days(today(),1)),
            dict(requested_in_time=str(add_days(self.day,-1))+' 09:00:00'),
            dict(requested_out_time=str(add_days(self.day,2))+' 18:00:00'),
            dict(requested_out_time=self.day+' 08:00:00'),
            dict(requested_out_time=self.day+' 09:00:00'),
            dict(requested_out_time=str(add_days(self.day,1))+' 10:00:00')]:
            with self.subTest(values=values),self.assertRaises(frappe.ValidationError):self.request(**values)

    def test_failed_approval_rolls_back_and_can_be_retried(self):
        request=self.request(requested_out_time=None);request.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):request.approve()
        request.reload();self.assertEqual(request.status,'Pending Approval')
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.employee,'attendance_date':self.day}))
        with patch('sr_hrms.services.attendance.processor.process_employee_attendance',side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):request.approve()
        request.reload();self.assertEqual(request.status,'Pending Approval')

    def test_manual_and_locked_records_are_preserved(self):
        from sr_hrms.services.attendance.processor import process_employee_attendance
        process_employee_attendance(self.employee,self.day)
        name=frappe.db.get_value('Attendance',{'employee':self.employee,'attendance_date':self.day},'name')
        request=self.request();request.submit_for_approval()
        for status,source in [('Manual Override','Manual'),('Locked','Automatic')]:
            frappe.db.set_value('Attendance',name,{'processing_status':status,'source':source})
            with self.assertRaises(frappe.ValidationError):request.approve()
            self.assertEqual(frappe.db.get_value('Attendance',name,'processing_status'),status)
            self.assertEqual(request.status,'Pending Approval')

    def test_closed_period_blocks_approval(self):
        request=self.request();request.submit_for_approval()
        period=employee_gateway.get_doc(dict(doctype='Attendance Period',company=self.fixture.company.name,
            period_name='Correction closed',from_date=self.day,to_date=self.day)).insert()
        frappe.db.set_value('Attendance Period',period.name,'status','Closed')
        with self.assertRaises(frappe.ValidationError):request.approve()
        request.reload();self.assertEqual(request.status,'Pending Approval')

    def test_forged_values_and_second_correction(self):
        first=self.request();first.submit_for_approval()
        first.requested_out_time=self.day+' 23:00:00'
        first.approve();self.assertEqual(str(first.requested_out_time),self.day+' 18:00:00')
        second=self.request(requested_out_time=self.day+' 17:00:00');second.submit_for_approval();second.approve()
        self.assertEqual(second.status,'Applied')
        self.assertEqual(frappe.db.get_value('Attendance',second.applied_attendance,'regularization_request'),second.name)

    def test_wrong_date_link_and_duplicate_open_request(self):
        from sr_hrms.services.attendance.processor import process_employee_attendance
        other=add_days(self.day,-1);process_employee_attendance(self.employee,other)
        name=frappe.db.get_value('Attendance',{'employee':self.employee,'attendance_date':other},'name')
        with self.assertRaises(frappe.ValidationError):self.request(existing_attendance=name)
        self.request()
        with self.assertRaises(frappe.ValidationError):self.request()

    def test_employee_and_other_company_manager_cannot_approve(self):
        from sr_hrms.tests.shared.factories import create_user, create_company, assign_company
        request=self.request();request.submit_for_approval()
        employee_user=create_user('Employee HRO')
        manager=create_user('HR HRO');assign_company(manager,create_company('Foreign correction'))
        for user in (employee_user,manager):
            frappe.set_user(user.name)
            with self.assertRaises(frappe.PermissionError):request.approve()
        frappe.set_user('Administrator');request.reload()
        self.assertEqual(request.status,'Pending Approval')

    def test_overnight_and_old_approved_retry(self):
        request=self.request(requested_in_time=self.day+' 22:00:00',
            requested_out_time=str(add_days(self.day,1))+' 06:00:00')
        request.submit_for_approval()
        frappe.db.set_value('Attendance Regularization',request.name,'status','Approved')
        request.apply_approved();self.assertEqual(request.status,'Applied')
        self.assertEqual(frappe.db.get_value('Attendance',request.applied_attendance,'working_hours'),8)

    def test_rejection_requires_notes_and_does_not_touch_attendance(self):
        request=self.request();request.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):request.reject()
        request.reject('Times not supported');self.assertEqual(request.status,'Rejected')
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.employee,'attendance_date':self.day}))
        with self.assertRaises(frappe.ValidationError):request.approve()

    def test_conflicting_workflow_and_missing_schedule_roll_back(self):
        request=self.request();request.submit_for_approval()
        for helper in ('_approved_leave','_approved_attendance_request'):
            with patch('sr_hrms.services.attendance.processor.'+helper,return_value=frappe._dict(name='conflict')):
                with self.assertRaises(frappe.ValidationError):request.approve()
            request.reload();self.assertEqual(request.status,'Pending Approval')
        with patch('sr_hrms.services.attendance.processor._effective_assignment',return_value=None):
            with self.assertRaises(frappe.ValidationError):request.approve()
        request.reload();self.assertEqual(request.status,'Pending Approval')

    def test_return_for_correction_allows_edit_then_resubmit(self):
        request=self.request(requested_out_time=None);request.submit_for_approval()
        request.return_for_correction('Please supply checkout')
        self.assertEqual(request.status,'Draft')
        request.requested_out_time=self.day+' 18:00:00';request.save()
        request.submit_for_approval();request.approve();self.assertEqual(request.status,'Applied')
        with self.assertRaises(frappe.ValidationError):request.return_for_correction('Cannot reopen applied')

    def test_missing_shift_policy_is_actionable_and_atomic(self):
        request=self.request();request.submit_for_approval()
        frappe.db.set_value('Shift Type',self.fixture.shift.name,'attendance_policy',None)
        with self.assertRaisesRegex(frappe.ValidationError,'Assign an Attendance Policy'):
            request.approve()
        request.reload();self.assertEqual(request.status,'Pending Approval')
        self.assertFalse(frappe.db.exists('Attendance',{'employee':self.employee,'attendance_date':self.day}))

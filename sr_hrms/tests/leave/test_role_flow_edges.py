"""Role permissions and frozen comp-off leave routing regressions."""
from datetime import datetime
from unittest.mock import patch
import frappe
from frappe.utils import add_days,getdate,now_datetime
from sr_hrms.tests.leave.test_comp_off_journey import TestCompOffJourney as Journey
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_user,assign_company,create_employee,create_company,create_company_masters
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.policy_approvals import freeze_leave_routing

class TestRoleFlowEdges(FrappeTestCase):
    setUp=Journey.setUp
    schedule=Journey.schedule
    record_work=Journey.record_work
    application=Journey.application
    trace=Journey.trace

    def reviewer(self,role='HR HRO'):
        user=create_user(role);assign_company(user,self.f.company)
        return user

    def pending(self,**options):
        version=self.f.version(comp_off_credit_mode='Automatic from Attendance',**options)
        self.record_work(8)
        frappe.set_user(self.employee_user.name)
        leave=self.application(1);leave.submit_for_approval()
        return leave,version

    def test_backup_can_approve_and_route_is_frozen(self):
        primary=self.reviewer();backup=self.reviewer()
        leave,version=self.pending(leave_approval_mode='Named User',leave_named_approver=primary.name,
            leave_fallback_approver=backup.name)
        self.assertEqual(leave.custom_sr_policy_fallback,backup.name)
        version.leave_named_approver=self.hr_user.name
        with patch('sr_hrms.services.hr_policy.policy_for',return_value=version):
            frappe.set_user(self.hr_user.name)
            with self.assertRaises(frappe.PermissionError): leave.approve()
            frappe.set_user(backup.name);leave.approve('Frozen backup approves')
        self.assertEqual(leave.reload().status,'Approved')

    def test_reporting_manager_employee_role_can_read_and_approve(self):
        manager_login=create_user('Employee HRO')
        master=create_company_masters(self.f.company)
        manager=create_employee(self.f.company,master,user_id=manager_login.name)
        self.f.employee.db_set('reports_to',manager.name)
        leave,_=self.pending(leave_approval_mode='Reporting Manager')
        self.assertEqual(leave.custom_sr_policy_approver,manager_login.name)
        frappe.set_user(manager_login.name)
        leave.check_permission('read')
        self.assertFalse(frappe.has_permission('Leave Application','write',doc=leave))
        leave.approve('Reporting manager approves');self.assertEqual(leave.reload().status,'Approved')

    def test_self_approver_configuration_rejected_without_balance_reservation(self):
        self.f.version(comp_off_credit_mode='Automatic from Attendance',leave_approval_mode='Named User',
            leave_named_approver=self.employee_user.name)
        self.record_work(8);frappe.set_user(self.employee_user.name)
        leave=self.application(1)
        with self.assertRaises(frappe.ValidationError): leave.submit_for_approval()
        self.assertEqual(leave.reload().status,'Draft')
        from sr_hrms.services.holiday_benefits import leave_balance
        self.assertEqual(leave_balance(self.f.employee.name)['balance'],1)

    def test_disabled_reviewer_is_blocked_but_backup_works(self):
        primary=self.reviewer();backup=self.reviewer()
        leave,_=self.pending(leave_approval_mode='Named User',leave_named_approver=primary.name,
            leave_fallback_approver=backup.name)
        frappe.set_user('Administrator');frappe.db.set_value('User',primary.name,'enabled',0)
        frappe.set_user(primary.name)
        with self.assertRaises(frappe.PermissionError): leave.approve()
        frappe.set_user(backup.name);leave.approve();self.assertEqual(leave.reload().status,'Approved')

    def test_admin_role_preserves_overnight_punches_and_cannot_edit_credited_attendance(self):
        admin=self.reviewer('Admin HRO')
        self.shift.start_time='22:00:00';self.shift.end_time='06:00:00';self.shift.is_overnight_shift=1;self.shift.save()
        self.f.version(comp_off_credit_mode='Automatic from Attendance')
        frappe.set_user(admin.name)
        for direction,stamp in [('IN',str(self.day)+' 22:00:00'),('OUT',str(add_days(self.day,1))+' 06:00:00')]:
            doc=gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,
                company=self.f.company.name,time=stamp,log_type=direction)).insert()
            self.assertEqual(str(doc.reload().time),stamp)
        from sr_hrms.services.attendance.processor import process_employee_attendance
        process_employee_attendance(self.f.employee.name,self.day)
        row=frappe.get_doc('Attendance',{'employee':self.f.employee.name,'attendance_date':self.day})
        self.assertEqual(row.working_hours,8)
        row.processing_status='Exception'
        with self.assertRaises(frappe.ValidationError):row.save()

    def test_employee_cannot_spoof_timestamp_or_submit_attendance(self):
        frappe.set_user(self.employee_user.name)
        doc=gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,
            time=str(self.day)+' 10:00:00',log_type='IN')).insert()
        self.assertEqual(getdate(doc.reload().time),getdate(now_datetime()))
        self.assertEqual(doc.source,'Web')
        self.assertFalse(frappe.has_permission('Attendance',ptype='submit'))
        self.assertFalse(frappe.has_permission('Attendance',ptype='create'))

    def test_foreign_company_punch_and_approver_are_rejected(self):
        company=create_company('Foreign role flow');person=create_employee(company,create_company_masters(company))
        foreign=create_user('HR HRO');assign_company(foreign,company)
        with self.assertRaises(frappe.ValidationError):
            self.f.version(comp_off_credit_mode='Automatic from Attendance',leave_approval_mode='Named User',leave_named_approver=foreign.name)
        frappe.set_user(self.hr_user.name)
        with self.assertRaises(frappe.PermissionError):
            gateway.get_doc(dict(doctype='Employee Checkin',employee=person.name,time=str(self.day)+' 10:00:00',log_type='IN')).insert()

    def test_missing_punch_time_grant_fails_explicitly_not_silently(self):
        frappe.set_user(self.hr_user.name)
        doc=gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,
            time=str(self.day)+' 10:00:00',log_type='IN'))
        with patch.object(doc,'get_permlevel_access',return_value=[0]):
            with self.assertRaisesRegex(frappe.PermissionError,'cannot set punch time'):
                doc.validate_higher_perm_levels()

    def test_saved_identity_cancellation_checks_role_reason_and_prevents_double_restore(self):
        from frappe.handler import run_doc_method
        from sr_hrms.services.holiday_benefits import leave_balance
        from types import SimpleNamespace
        reviewer=self.reviewer()
        leave,_=self.pending(leave_approval_mode='Named User',leave_named_approver=reviewer.name)
        frappe.set_user(reviewer.name);leave.approve()
        self.assertFalse(frappe.has_permission('Leave Application',ptype='submit'))
        def cancel(reason):
            with patch.object(frappe.local,'request',SimpleNamespace(method='POST'),create=True):
                return run_doc_method(dt='Leave Application',dn=leave.name,
                    method='cancel_application',args={'reason':reason})
        frappe.set_user(self.employee_user.name)
        with self.assertRaises(frappe.PermissionError):cancel('Employee cannot cancel approved leave')
        self.assertEqual(leave_balance(self.f.employee.name)['balance'],0)
        frappe.set_user(reviewer.name)
        with self.assertRaises(frappe.ValidationError):cancel('')
        self.assertEqual(leave.reload().status,'Approved')
        cancel('HR cancels approved leave through saved identity')
        self.assertEqual(leave.reload().status,'Cancelled')
        self.trace('cancelled_comp_off_ledger',rows=frappe.get_all('Comp Off Ledger Entry',
            filters={'employee':self.f.employee.name},fields=['name','transaction_type','work_date',
                'creation','comp_off_days','against_entry','expiry_date'],order_by='work_date asc, creation asc'))
        self.assertEqual(leave_balance(self.f.employee.name)['balance'],1)
        with self.assertRaises(frappe.ValidationError):cancel('Repeated request')
        self.assertEqual(leave_balance(self.f.employee.name)['balance'],1)

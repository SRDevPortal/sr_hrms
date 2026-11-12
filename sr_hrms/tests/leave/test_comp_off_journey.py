"""Role-based integrated journeys; run using rollback-only local test harness."""
import json
from datetime import datetime,timedelta
import frappe
from frappe.utils import getdate,add_days,today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios as Setup
from sr_hrms.tests.shared.factories import create_user,assign_company
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.holiday_benefits import leave_balance,sync_attendance_benefit
from sr_hrms.services.payroll import get_comp_off_summary
from sr_hrms.services.attendance.processor import process_employee_attendance


class TestCompOffJourney(FrappeTestCase):
    schedule=Setup.schedule

    def setUp(self):
        Setup.setUp(self)
        self.employee_user=create_user('Employee HRO')
        self.hr_user=create_user('HR HRO');assign_company(self.hr_user,self.f.company)
        self.f.employee.user_id=self.employee_user.name;self.f.employee.save()
        frappe.clear_cache(user=self.employee_user.name);frappe.clear_cache(user=self.hr_user.name)
        self.day=getdate(self.f.start)
        self.shift,self.roster=self.schedule(start='10:00:00',end='18:00:00',full=8,
            offs=(self.day.strftime('%A'),))
        self.steps=[]

    def trace(self,step,**facts):
        self.steps.append(dict(step=step,actor=frappe.session.user,**facts))
        print('E2E_STEP '+json.dumps(dict(test=self._testMethodName,**self.steps[-1]),default=str),flush=True)

    def record_work(self,hours):
        # Exercise normal HR form permissions for the entire journey.
        frappe.set_user(self.hr_user.name)
        stamp=datetime.combine(self.day,datetime.strptime('10:00','%H:%M').time())
        for direction,time in [('IN',stamp),('OUT',stamp+timedelta(hours=hours))]:
            gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,
                company=self.f.company.name,time=time,log_type=direction)).insert()
        frappe.set_user(self.hr_user.name)
        process_employee_attendance(self.f.employee.name,self.day)
        row=frappe.get_doc('Attendance',{'employee':self.f.employee.name,'attendance_date':self.day})
        self.trace('attendance_evidence',expected_hours=hours,actual_hours=row.working_hours,
            remarks=row.remarks,shift=row.shift_type,
            punches=frappe.get_all('Employee Checkin',filters={'employee':self.f.employee.name},fields=['time','log_type','source']))
        self.assertEqual(row.working_hours,hours)
        self.trace('recorded_work',hours=row.working_hours,status=row.processing_status)
        return row

    def application(self,days):
        leave_date=getdate(add_days(today(),1))
        while leave_date.strftime('%A')==self.day.strftime('%A'):
            leave_date=getdate(add_days(leave_date,1))
        return gateway.get_doc(dict(doctype='Leave Application',employee=self.f.employee.name,
            leave_type=self.f.leave.name,from_date=leave_date,to_date=leave_date,use_comp_off=1,
            half_day=int(days==.5),half_day_date=leave_date if days==.5 else None,
            reason='E2E use earned comp-off')).insert()

    def journey(self,mode,hours,days,admin_correction=False):
        self.f.version(comp_off_credit_mode=mode)
        row=self.record_work(hours)
        frappe.set_user(self.employee_user.name)
        if mode=='Application + HR Approval':
            self.assertEqual(leave_balance(self.f.employee.name)['balance'],0)
            request=frappe.get_doc(dict(doctype='Holiday Work Request',employee=self.f.employee.name,
                work_date=self.day,comp_off_days=days,reason='E2E earned work application')).insert()
            request.submit_for_approval()
        else:
            request=frappe.get_doc('Holiday Work Request',{'employee':self.f.employee.name,'work_date':self.day})
        if mode!='Automatic from Attendance':
            self.assertEqual(request.status,'Pending Approval')
            with self.assertRaises(frappe.PermissionError): request.approve()
            frappe.set_user(self.hr_user.name);request.approve('HR verified punches')
        self.assertEqual(request.reload().status,'Approved')
        frappe.set_user(self.employee_user.name)
        self.assertEqual(leave_balance(self.f.employee.name)['balance'],days)
        self.trace('credit_available',days=days,mode=mode)
        leave=self.application(days);leave.submit_for_approval()
        balance=leave_balance(self.f.employee.name)
        self.assertEqual(balance['balance'],0);self.assertEqual(balance['reserved'],days)
        with self.assertRaises(frappe.PermissionError): leave.approve()
        self.trace('leave_pending',reserved=days,self_approval_blocked=True)
        frappe.set_user(self.hr_user.name)
        with self.assertRaises(frappe.ValidationError): request.cancel_request('Must not revoke reserved benefit')
        leave.approve('HR approves earned leave')
        self.assertEqual(leave.reload().status,'Approved')
        self.assertEqual(leave.paid_leave_days,days);self.assertEqual(leave.unpaid_leave_days,0)
        self.assertEqual(get_comp_off_summary(self.f.employee.name,self.f.company.name).balance,0)
        self.trace('leave_approved',paid=leave.paid_leave_days,unpaid=leave.unpaid_leave_days)
        leave.cancel_application('Employee plans changed')
        self.assertEqual(get_comp_off_summary(self.f.employee.name,self.f.company.name).balance,days)
        self.f.allocation.reload();self.assertEqual(self.f.allocation.used_leaves,0)
        self.trace('leave_cancelled',restored=days,ordinary_leave_used=0)
        request.cancel_request('Reverse original work before correction')
        self.assertEqual(get_comp_off_summary(self.f.employee.name,self.f.company.name).balance,0)
        self.trace('credit_reversed',balance=0)
        if admin_correction: frappe.set_user('Administrator')
        row.reload();row.processing_status='Exception'
        self.trace('attendance_edit_permissions',write=frappe.has_permission('Attendance',ptype='write',doc=row),
            submit=frappe.has_permission('Attendance',ptype='submit',doc=row),docstatus=row.docstatus)
        try: row.save()
        except frappe.PermissionError:
            self.fail('HR cannot save attendance correction after benefit reversal: native submit permission is missing')
        sync_attendance_benefit(row)
        self.assertEqual(get_comp_off_summary(self.f.employee.name,self.f.company.name).balance,0)
        self.trace('credit_reversed_attendance_corrected',balance=0,status=row.processing_status)

    def test_automatic_full_day_journey(self):
        self.journey('Automatic from Attendance',8,1)

    def test_automatic_journey_with_administrator_correction_control(self):
        self.journey('Automatic from Attendance',8,1,admin_correction=True)

    def test_application_half_day_journey(self):
        self.journey('Application + HR Approval',4,.5)

    def test_attendance_hr_approval_full_day_journey(self):
        self.journey('Attendance + HR Approval',8,1)

    def test_comp_off_leave_respects_configured_named_approver(self):
        reviewer=create_user('HR HRO');assign_company(reviewer,self.f.company)
        self.f.version(comp_off_credit_mode='Automatic from Attendance',
            leave_approval_mode='Named User',leave_named_approver=reviewer.name)
        self.record_work(8)
        frappe.set_user(self.employee_user.name)
        leave=self.application(1);leave.submit_for_approval();leave.reload()
        self.trace('named_approver_routing',configured=reviewer.name,
            actual=leave.custom_sr_policy_approver,policy=leave.custom_sr_approval_policy)
        frappe.set_user(self.hr_user.name)
        allowed=True
        try: leave.approve('Different HR is not the configured named reviewer')
        except frappe.PermissionError: allowed=False
        self.trace('different_hr_review',approved=allowed,status=leave.reload().status)
        self.assertFalse(allowed, 'A different HR must not override the frozen reviewer')
        self.assertEqual(leave.custom_sr_policy_approver,reviewer.name,
            'Comp-off leave bypassed the configured leave approval route')
        frappe.set_user(reviewer.name)
        leave.approve('Assigned reviewer approves')
        self.assertEqual(leave.reload().status,'Approved')
        leave.cancel_application('Named reviewer cancels approved leave')
        self.assertEqual(leave.reload().status,'Cancelled')

    def test_hr_entered_historical_punch_time_is_preserved(self):
        frappe.set_user(self.hr_user.name)
        stamp=datetime.combine(self.day,datetime.strptime('10:00','%H:%M').time())
        doc=gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,
            company=self.f.company.name,time=stamp,log_type='IN'))
        self.trace('hr_punch_permissions',time_permlevel=doc.meta.get_field('time').permlevel,
            writable_levels=doc.get_permlevel_access(),roles=frappe.get_roles())
        doc.insert();doc.reload()
        self.trace('hr_punch_time',requested=stamp,stored=doc.time)
        self.assertEqual(doc.time,stamp,'HR entered historical time silently reset to current time')

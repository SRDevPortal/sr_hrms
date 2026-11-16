"""Independent monthly permission integration: no leave policy dependency."""
import json
from unittest.mock import patch
import frappe
from frappe.utils import add_days, add_months
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_optional_policies import TestOptionalPolicies
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.attendance.processor import process_employee_attendance
from sr_hrms.services.attendance_permission import DT, quota, policy_rules, charge


class TestAttendancePermission(FrappeTestCase):
    setUp = TestOptionalPolicies.setUp
    working_schedule = TestOptionalPolicies.working_schedule

    def configure(self, **values):
        self.shift, _ = self.working_schedule()
        options=dict(ap_enabled=1, ap_mode='HR', short_leave_enabled=0)
        options.update(values)
        self.policy=self.f.version('Carry Forward', **options)
        return self.policy

    def request(self, offset=0, minutes=90, kind='Early Departure', day=None):
        doc=frappe.get_doc(dict(doctype=DT, employee=self.f.employee.name, company=self.f.company.name,
            attendance_date=day or add_days(self.f.start, offset), permission_type=kind,
            requested_minutes=minutes, reason='Synthetic permission UAT')).insert()
        doc.submit_for_approval()
        return doc

    def punch(self, offset=0, start='10:00:00', end='17:30:00'):
        day=add_days(self.f.start,offset)
        for kind,time in [('IN',start),('OUT',end)]:
            gateway.get_doc(dict(doctype='Employee Checkin', employee=self.f.employee.name,
                company=self.f.company.name, time=f'{day} {time}', log_type=kind)).insert(ignore_permissions=True)
        process_employee_attendance(self.f.employee.name,day)
        return gateway.get_doc('Attendance', gateway.get_value('Attendance',
            dict(employee=self.f.employee.name,attendance_date=day),'name'))

    def test_manual_late_and_early_shared_quota_balance_and_payroll_mapping(self):
        self.configure()
        before=self.f.allocation.reload().balance_leaves
        from sr_hrms.services.payroll import _attendance_map, _present_fraction
        for offset,kind,start,end in [(0,'Late Arrival','11:30:00','19:00:00'),(1,'Early Departure','10:00:00','17:30:00')]:
            row=self.punch(offset,start,end)
            self.assertEqual(row.attendance_status,'Half Day')
            req=self.request(offset,kind=kind);req.approve()
            row.reload()
            self.assertEqual((row.attendance_status,row.working_hours,row.overtime_minutes),('Present',7.5,0))
        statuses=_attendance_map(self.f.employee.name,self.f.start,add_days(self.f.start,1))
        self.assertEqual(sum(_present_fraction(s) for s in statuses.values()),2)
        self.assertEqual(self.f.allocation.reload().balance_leaves,before)
        self.assertEqual(frappe.db.count('Short Leave Request',dict(employee=self.f.employee.name)),0)
        with self.assertRaises(frappe.ValidationError): self.request(2)

    def test_boundary_reset_reject_cancel_and_replay(self):
        self.configure(ap_maximum=120,ap_minutes=240)
        with self.assertRaises(frappe.ValidationError): self.request(minutes=121)
        first=self.request(minutes=120);first.reject('Release reservation')
        second=self.request(1,120);second.approve()
        with self.assertRaises(frappe.ValidationError): second.approve()
        second.cancel_request('Undo synthetic approval')
        self.request(2,120);self.request(3,120)
        with self.assertRaises(frappe.ValidationError): self.request(4,1)
        self.request(minutes=120,day=add_months(self.f.start,1))

    def test_separate_quota_and_minutes_cap(self):
        self.configure(ap_quota='Separate',ap_count=2,ap_maximum=120,ap_minutes=180)
        self.request(minutes=120,kind='Late Arrival')
        with self.assertRaises(frappe.ValidationError): self.request(1,61,kind='Late Arrival')
        self.request(1,60,kind='Late Arrival')
        self.request(2,120)

    def test_automatic_off_short_leave_idempotent_and_overflow(self):
        self.configure(ap_mode='Automatic')
        for i in (0,1):
            row=self.punch(i,'11:30:00','19:00:00')
            self.assertEqual((row.attendance_status,row.working_hours),('Present',7.5))
            process_employee_attendance(self.f.employee.name,add_days(self.f.start,i))
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name,status='Approved')),2)
        row=self.punch(2,'11:30:00','19:00:00')
        self.assertEqual(row.attendance_status,'Half Day')

    def test_grace_does_not_consume_quota_and_excess_only(self):
        self.configure(ap_mode='Automatic',ap_grace='Excess beyond grace')
        frappe.db.set_value('Attendance Policy',self.shift.attendance_policy,
            dict(grace_counts_as_work=1,late_entry_grace_minutes=15,early_exit_grace_minutes=15))
        row=self.punch(0,'10:15:00','18:45:00')
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name)),0)
        row=self.punch(1,'11:45:00','19:00:00')
        self.assertEqual((row.attendance_status,row.working_hours),('Present',7.25))
        self.assertEqual(frappe.db.get_value(DT,dict(employee=self.f.employee.name),'requested_minutes'),90)
        self.assertEqual(charge(91*60,15*60,'Whole gap'),91*60)

    def test_changed_punches_require_review_without_quota_duplication(self):
        self.configure(ap_mode='Automatic')
        row=self.punch()
        punch=frappe.db.get_value('Employee Checkin',dict(employee=self.f.employee.name,log_type='OUT'),'name')
        frappe.db.set_value('Employee Checkin',punch,'time',f'{self.f.start} 17:00:00')
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(row.reload().processing_status,'Exception')
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name)),1)

    def test_pending_blocks_payroll_and_cancel_reverses_attendance(self):
        self.configure()
        row=self.punch()
        req=self.request()
        from sr_hrms.services.payroll import calculate_employee_payroll_detail
        with self.assertRaises(frappe.ValidationError):
            calculate_employee_payroll_detail(self.f.employee.name,frappe._dict(company=self.f.company.name,
                start_date=self.f.start,end_date=self.f.end))
        req.approve();self.assertEqual(row.reload().attendance_status,'Present')
        req.cancel_request('Reversal');self.assertEqual(row.reload().attendance_status,'Half Day')

    def test_overlap_and_disabled_legacy_are_guarded(self):
        with self.assertRaises(frappe.ValidationError): self.configure(ed_enabled=1)

    def test_preview_is_read_only(self):
        self.configure(ap_mode='Automatic')
        from sr_hrms.services.attendance.time_marking import context
        from sr_hrms.services.attendance_permission import credits
        from datetime import datetime, timedelta
        start=datetime.combine(self.f.start,datetime.min.time()).replace(hour=10)
        policy=frappe.get_doc('Attendance Policy',self.shift.attendance_policy)
        with context(preview=True):
            result=credits(self.f.employee.name,self.f.company.name,self.f.start,self.policy,policy,
                start,start+timedelta(hours=9),start+timedelta(minutes=90),start+timedelta(hours=9),7.5*3600)
        self.assertTrue(result['handled'])
        self.assertEqual(result['late'],90*60)
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name)),0)

    def test_payroll_day_reconciliation(self):
        self.configure(ap_mode='Automatic')
        self.punch(0,'11:30:00','19:00:00')
        from sr_hrms.services.payroll import calculate_employee_payroll_detail
        with patch('sr_hrms.services.payroll.get_salary_assignment_segments',return_value=[]), \
             patch('sr_hrms.services.payroll.get_active_payroll_profile',return_value=frappe._dict(pf_applicable=0,tds_applicable=0)):
            detail=calculate_employee_payroll_detail(self.f.employee.name,frappe._dict(company=self.f.company.name,
                start_date=self.f.start,end_date=self.f.start))
        self.assertEqual((detail['present_days'],detail['payable_days'],detail['unpaid_days']), (1,1,0))

    def test_disabled_preserves_existing_behavior(self):
        self.configure(ap_enabled=0)
        row=self.punch(0,'11:30:00','19:00:00')
        self.assertEqual(row.attendance_status,'Half Day')
        with self.assertRaises(frappe.ValidationError): self.request()
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name,status='Approved')),0)

    def test_both_endpoints_share_budget_same_day(self):
        self.configure(ap_mode='Automatic')
        row=self.punch(0,'10:45:00','18:15:00')
        self.assertEqual((row.attendance_status,row.working_hours),('Present',7.5))
        remaining=quota(self.f.employee.name,self.f.company.name,self.f.start,'Late Arrival',policy_rules(self.policy))
        self.assertEqual(remaining,dict(remaining_count=0,remaining_minutes=90))

    def test_review_overflow_and_type_restriction(self):
        self.configure(ap_mode='Automatic',ap_overflow='HR review',ap_types='Early Departure')
        row=self.punch(0,'10:00:00','17:29:00')
        self.assertEqual(row.processing_status,'Exception')
        late=self.punch(1,'11:30:00','19:00:00')
        self.assertEqual(late.attendance_status,'Half Day')

    def test_short_leave_enabled_does_not_get_duplicate_request(self):
        self.configure(ap_mode='Automatic',short_leave_enabled=1,sl_leave_type=self.f.leave.name,sl_long_counts='No')
        row=self.punch()
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(frappe.db.count('Short Leave Request',dict(employee=self.f.employee.name)),0)

    def test_legacy_request_and_leave_overlap_blocked(self):
        self.configure()
        self.request()
        from sr_hrms.services.short_leave import assert_no_overlap
        with self.assertRaises(frappe.ValidationError): assert_no_overlap(self.f.employee.name,self.f.start,self.f.start)

    def test_closed_payroll_guard_is_called_for_actions(self):
        self.configure();request=self.request()
        with patch('sr_hrms.services.attendance.automation.financial_lock',side_effect=frappe.ValidationError('Covering payroll')):
            with self.assertRaises(frappe.ValidationError): request.approve()
        self.assertEqual(request.reload().status,'Pending Approval')

    def test_request_scope_and_unassigned_reviewer(self):
        self.configure()
        request=self.request()
        from sr_hrms.services.policy_requests import request_permission, request_query
        with patch('sr_hrms.access.policies.get_user_company',return_value='Different company'), \
             patch('sr_hrms.services.policy_requests.employee_user',return_value='owner@example.invalid'):
            self.assertFalse(request_permission(request,user='other@example.invalid',ptype='read'))
            self.assertIn('Different company',request_query(user='other@example.invalid',doctype=DT))
        rules=json.loads(request.rules_snapshot);rules.update(mode='Named User',allow_self=0)
        request.rules_snapshot=json.dumps(rules);request.approver='manager@example.invalid'
        with self.assertRaises(frappe.PermissionError): request.review_permission()

    def test_short_leave_overflow_uses_configured_deduction(self):
        self.configure(ap_mode='Automatic',ap_overflow='Short Leave',short_leave_enabled=1,
            sl_leave_type=self.f.leave.name,sl_long_counts='No',sl_free_count=0,
            attendance_mode='Fully automatic',auto_short_leave=1,attendance_hr_controls=1)
        self.punch(0);self.punch(1)
        row=self.punch(2)
        self.assertEqual(row.attendance_status,'Present')
        request=frappe.get_doc('Short Leave Request',dict(employee=self.f.employee.name,
            attendance_date=add_days(self.f.start,2),status='Approved'))
        self.assertEqual(request.deduction_days,.25)
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name,status='Approved')),2)

    def test_incomplete_pair_does_not_reserve_permission(self):
        self.configure(ap_mode='Automatic')
        frappe.db.set_value('Attendance Policy',self.shift.attendance_policy,'checkin_pairing_method','Every Valid IN / OUT Pair')
        for kind,time in [('IN','10:00:00')]:
            gateway.get_doc(dict(doctype='Employee Checkin',employee=self.f.employee.name,company=self.f.company.name,
                time=f'{self.f.start} {time}',log_type=kind)).insert(ignore_permissions=True)
        process_employee_attendance(self.f.employee.name,self.f.start)
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name)),0)

    def test_hr_time_preview_matches_save_and_cancellation(self):
        self.configure(ap_mode='Automatic',attendance_mode='Fully automatic',auto_short_leave=0,
            attendance_hr_controls=1,attendance_time_based_marking=1,attendance_hr_actions='Present\nAbsent\nCalculate from times')
        from sr_hrms.tests.attendance.test_time_marking import TestTimeMarking
        preview=TestTimeMarking.mark(self,minutes=450,start='11:30:00')
        self.assertEqual(preview['preview'][0]['new']['status'],'Present')
        row=frappe.get_doc('Attendance',dict(employee=self.f.employee.name,attendance_date=self.f.start))
        self.assertEqual((row.attendance_status,row.working_hours),('Present',7.5))
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name,status='Approved')),1)
        req=frappe.get_doc(DT,dict(employee=self.f.employee.name,status='Approved'))
        req.cancel_request('Review corrected hours')
        self.assertNotEqual(row.reload().attendance_status,'Present')

    def test_existing_manual_short_leave_is_not_replaced(self):
        self.configure(ap_mode='Automatic',short_leave_enabled=1,sl_leave_type=self.f.leave.name,sl_long_counts='No')
        from sr_hrms.tests.leave.test_short_leave_premium import TestShortLeavePremium
        request=TestShortLeavePremium.request(self)
        request.approve()
        row=self.punch()
        self.assertEqual(row.attendance_status,'Present')
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name)),0)
        self.assertEqual(request.reload().status,'Approved')

    def test_permission_waits_for_configured_finalization(self):
        self.configure(ap_mode='Automatic')
        from sr_hrms.services.attendance_permission import credits
        from datetime import datetime,timedelta
        start=datetime.combine(self.f.start,datetime.min.time()).replace(hour=10)
        end=start+timedelta(hours=9)
        policy=frappe.get_doc('Attendance Policy',self.shift.attendance_policy)
        with patch('sr_hrms.services.attendance_permission.now_datetime',return_value=end+timedelta(minutes=10)):
            result=credits(self.f.employee.name,self.f.company.name,self.f.start,self.policy,policy,
                start,end,start,end-timedelta(minutes=90),7.5*3600,ready_at=end+timedelta(minutes=30))
        self.assertFalse(result['handled'])
        self.assertEqual(frappe.db.count(DT,dict(employee=self.f.employee.name)),0)


class TestPermissionSummary(FrappeTestCase):
    setUp=TestAttendancePermission.setUp
    working_schedule=TestAttendancePermission.working_schedule
    configure=TestAttendancePermission.configure
    request=TestAttendancePermission.request

    def summary(self, **values):
        from sr_hrms.services.attendance_permission import allowance_summary
        args=dict(employee=self.f.employee.name,company=self.f.company.name,
                  attendance_date=self.f.start,permission_type='Late Arrival')
        args.update(values)
        return allowance_summary(**args)

    def test_month_switch_returns_current_quota_without_reserving(self):
        self.configure();self.request(minutes=45,kind='Late Arrival')
        before=frappe.db.count(DT)
        self.assertEqual(self.summary(),dict(enabled=True,remaining_count=1,remaining_minutes=135))
        self.assertEqual(self.summary(attendance_date=add_months(self.f.start,1)),dict(enabled=True,remaining_count=2,remaining_minutes=180))
        self.assertEqual(self.summary()['remaining_count'],1)
        self.assertEqual(frappe.db.count(DT),before)

    def test_separate_endpoint_quota(self):
        self.configure(ap_quota='Separate');self.request(minutes=45,kind='Late Arrival')
        self.assertEqual(self.summary()['remaining_count'],1)
        self.assertEqual(self.summary(permission_type='Early Departure')['remaining_count'],2)

    def test_summary_does_not_lock_quota_rows(self):
        self.configure()
        with patch.object(frappe.db,'sql',wraps=frappe.db.sql) as sql:
            self.summary()
        quota_queries=[str(call.args[0]) for call in sql.call_args_list if call.args and 'FROM `tabAttendance Permission Request` WHERE' in str(call.args[0])]
        self.assertTrue(quota_queries)
        self.assertFalse(any('FOR UPDATE' in query for query in quota_queries))

    def test_wrong_company_and_unauthorized_employee_are_rejected(self):
        self.configure()
        with self.assertRaises(frappe.PermissionError):self.summary(company='Unrelated company')
        with patch('sr_hrms.services.attendance.rules.can_submit_employee_request',return_value=False):
            with self.assertRaises(frappe.PermissionError):self.summary()

    def test_disabled_policy_summary_and_required_fields(self):
        self.configure(ap_enabled=0)
        self.assertEqual(self.summary(),dict(enabled=False,remaining_count=0,remaining_minutes=0))
        with self.assertRaises(frappe.ValidationError):self.summary(permission_type='')

    def test_read_only_action_endpoint_returns_workflow_rights(self):
        self.configure();request=self.request()
        from sr_hrms.services.attendance_permission import request_actions
        actions=request_actions(request.name)
        self.assertTrue(actions['review'])
        self.assertFalse(actions['submit'])
        self.assertEqual(request.reload().status,'Pending Approval')

    def test_authorized_historical_request_retains_its_frozen_summary(self):
        self.configure();request=self.request(kind='Late Arrival');request.approve()
        # An authorized reader of posted history need not reassign the employee
        # back to the historical company merely to view the frozen allowance.
        with patch('sr_hrms.services.employee_gateway.get_value',return_value='New company'):
            self.assertEqual(self.summary(request_name=request.name)['remaining_count'],1)

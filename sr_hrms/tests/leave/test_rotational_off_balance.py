import json
from unittest.mock import patch
import frappe
from frappe.utils import add_days, add_months
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_optional_policies import TestOptionalPolicies
from sr_hrms.tests.shared.factories import create_user, assign_company
from sr_hrms.services import employee_gateway as g
from sr_hrms.services.rotational_off import month_balance, preview


class TestRotationalOffBalance(FrappeTestCase):
    def setUp(self):
        TestOptionalPolicies.setUp(self)
        self.shift,self.schedule=TestOptionalPolicies.working_schedule(self)
        self.schedule.db_set('weekly_off_mode','Rotational')
        self.policy=self.f.version('Carry Forward',rotation_enabled=1,rotation_monthly_days=4,
            rotation_paid_fallback=int(self._testMethodName != 'test_no_paid_entitlement_excess_unpaid_and_month_reset'),
            rotation_half_day=int(self._testMethodName == 'test_half_day_can_be_enabled'),rotation_partial_month='Full Quota')
        self.f.leave_policy.db_set('credit_at_month_start',1)
        from sr_hrms.services.leave_accrual import accrue_policy
        accrue_policy(self.f.leave_policy.name,as_of=self.f.start)

    def request(self,offset=0,days=1,**values):
        return g.get_doc(dict(doctype='Leave Application',employee=self.f.employee.name,leave_type=self.f.leave.name,
            from_date=add_days(self.f.start,offset),to_date=add_days(self.f.start,offset+days-1),
            reason='Synthetic rotational balance UAT',**values)).insert()

    def balance(self,day=None):
        return month_balance(self.f.employee.name,self.f.company.name,day or self.f.start)

    def test_weekly_then_paid_then_unpaid_and_native_balance_cancellation(self):
        from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
        self.assertEqual(self.f.allocation.reload().balance_leaves,1.5)
        req=self.request(days=6);req.submit_for_approval()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days,req.unpaid_leave_days),(4,1.5,.5))
        self.assertEqual((self.balance()['reserved'],self.balance()['available']),(4,0))
        req.approve()
        self.assertEqual(self.balance()['used'],4)
        self.assertEqual(self.f.allocation.reload().balance_leaves,0)
        self.assertEqual(get_leave_balance_on(self.f.employee.name,self.f.leave.name,self.f.end,to_date=self.f.end),0)
        from sr_hrms.services.payroll import _leave_map
        rows=_leave_map(self.f.employee.name,self.f.start,self.f.end)
        self.assertEqual(sum(x.get('weekly_off') or 0 for x in rows.values()),4)
        self.assertEqual(sum(x.paid for x in rows.values()),1.5)
        self.assertEqual(sum(x.lwp for x in rows.values()),.5)
        req.cancel_application('UAT reversal')
        self.assertEqual(self.balance()['available'],4)
        self.assertEqual(self.f.allocation.reload().balance_leaves,1.5)
        self.assertEqual(get_leave_balance_on(self.f.employee.name,self.f.leave.name,self.f.end,to_date=self.f.end),1.5)
        with self.assertRaises(frappe.ValidationError):req.cancel_application('No double restore')

    def test_pending_reservation_rejection_and_stale_draft_recalculation(self):
        first=self.request(days=4);stale=self.request(offset=6,days=2)
        first.submit_for_approval();stale.submit_for_approval()
        self.assertEqual((stale.weekly_off_days,stale.paid_leave_days,stale.unpaid_leave_days),(0,1.5,.5))
        first.reject('Release reservation')
        self.assertEqual(self.balance()['available'],4)
        stale.approve() # Submitted allocation is frozen; it must not silently grab freed off.
        self.assertEqual(stale.weekly_off_days,0)

    def test_fixed_schedule_and_disabled_policy_keep_legacy_balance_validation(self):
        self.schedule.db_set('weekly_off_mode','Fixed')
        self.assertIsNone(self.balance())
        req=self.request(days=2)
        self.assertEqual(req.weekly_off_days,0)
        with self.assertRaises(frappe.ValidationError):req.submit_for_approval()
        self.schedule.db_set('weekly_off_mode','Rotational')
        with patch('sr_hrms.services.rotational_off.context',return_value=None):
            req=self.request(offset=5,days=2)
            with self.assertRaises(frappe.ValidationError):req.submit_for_approval()

    def test_no_paid_entitlement_excess_unpaid_and_month_reset(self):
        req=self.request(days=6);req.submit_for_approval();req.approve()
        self.assertEqual(req.weekly_off_days,4)
        self.assertEqual((req.paid_leave_days,req.unpaid_leave_days),(0,2))
        self.assertEqual(self.balance(add_months(self.f.start,1))['available'],4)

    def test_half_day_can_be_enabled(self):
        req=self.request(half_day=1,half_day_date=self.f.start)
        req.submit_for_approval();req.approve()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days),(.5,0))
        self.assertEqual(self.balance()['available'],3.5)

    def test_scheduled_off_and_holiday_do_not_double_charge(self):
        day=add_days(self.f.start,1)
        frappe.get_doc(dict(doctype='Work Schedule Exception',employee=self.f.employee.name,company=self.f.company.name,
            attendance_date=day,day_type='Weekly Off',reason='Synthetic planned weekly off')).insert().db_set('status','Active')
        req=self.request(days=3)
        self.assertEqual(req.total_leave_days,2)
        self.assertEqual(self.balance()['scheduled'],1)
        req.submit_for_approval();req.approve()
        self.assertEqual(self.balance()['available'],1)

    def test_half_day_opt_in_and_cross_month_guard(self):
        req=self.request(half_day=1,half_day_date=self.f.start)
        self.assertEqual(req.weekly_off_days,0)
        self.assertEqual(req.paid_leave_days,.5)
        with self.assertRaisesRegex(frappe.ValidationError,'calendar month'):
            self.request(offset=29,days=5)

    def test_employee_preview_hr_approval_and_other_employee_denied(self):
        user=create_user('Employee HRO');assign_company(user,self.f.company)
        self.f.employee.user_id=user.name;self.f.employee.save()
        hr=create_user('HR HRO');assign_company(hr,self.f.company)
        frappe.set_user(user.name)
        self.assertEqual(preview(self.f.employee.name,self.f.start)['available'],4)
        req=self.request();req.submit_for_approval()
        with self.assertRaises(frappe.PermissionError):req.approve()
        frappe.set_user(hr.name);req.approve()
        from sr_hrms.services.attendance.processor import process_employee_attendance
        process_employee_attendance(self.f.employee.name,self.f.start)
        row=g.get_doc('Attendance',{'employee':self.f.employee.name,'attendance_date':self.f.start})
        self.assertEqual(row.attendance_status,'Weekly Off')
        frappe.set_user('Administrator')
        other=create_user('Employee HRO');assign_company(other,self.f.company)
        frappe.set_user(other.name)
        with self.assertRaises(frappe.PermissionError):preview(self.f.employee.name,self.f.start)

    def test_assigned_schedule_mode_cannot_rewrite_history(self):
        self.schedule.reload();self.schedule.weekly_off_mode='Fixed'
        with self.assertRaises(frappe.ValidationError):self.schedule.save()

    def test_joining_exit_month_quota_is_configurable(self):
        self.f.employee.db_set('current_company_joining_date',add_days(self.f.start,15))
        self.assertEqual(self.balance()['quota'],4)
        self.policy.db_set('rotation_partial_month','Prorate Calendar Days')
        frappe.clear_cache()
        import math
        from frappe.utils import get_last_day
        days=get_last_day(self.f.start).day
        self.assertEqual(self.balance()['quota'],math.floor(4*(days-15)/days*2)/2)

    def test_holiday_is_not_charged_as_weekly_off(self):
        from sr_hrms.services.rotational_off import context as real_context
        holiday=str(add_days(self.f.start,1))
        def with_holiday(employee,company,day):
            info=real_context(employee,company,day)
            if str(day)==holiday:info.holiday=True;info.working=False
            return info
        with patch('sr_hrms.services.rotational_off.context',side_effect=with_holiday):
            self.assertEqual(self.balance()['scheduled'],0)

    def test_zero_quota_falls_back_to_paid_then_unpaid(self):
        self.policy.db_set('rotation_monthly_days',0)
        req=self.request(days=2);req.submit_for_approval();req.approve()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days,req.unpaid_leave_days),(0,1.5,.5))

    def test_client_cannot_override_derived_split(self):
        req=self.request(days=6,weekly_off_days=99,paid_leave_days=99,unpaid_leave_days=0,
                         paid_unpaid_split='{}')
        req.submit_for_approval()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days,req.unpaid_leave_days),(4,1.5,.5))
        req.weekly_off_days=99;req.paid_leave_days=99;req.save();req.reload()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days),(4,1.5))

    def test_repeated_approval_does_not_debit_twice(self):
        req=self.request(days=5);req.submit_for_approval();req.approve()
        with self.assertRaises(frappe.ValidationError):req.approve()
        self.assertEqual(self.balance()['used'],4)
        self.assertEqual(self.f.allocation.reload().balance_leaves,.5)

    def test_pending_and_approved_dates_cannot_overlap(self):
        req=self.request(days=2);req.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):self.request(offset=1)
        req.approve()
        with self.assertRaises(frappe.ValidationError):self.request(offset=1)

    def test_unused_off_does_not_credit_paid_leave(self):
        self.assertEqual(self.balance()['available'],4)
        self.assertEqual(self.balance(add_months(self.f.start,1))['available'],4)
        self.assertEqual(self.f.allocation.reload().balance_leaves,1.5)

    def test_reduced_quota_blocks_reserved_request_approval(self):
        req=self.request(days=4);req.submit_for_approval()
        self.policy.db_set('rotation_monthly_days',3)
        with self.assertRaisesRegex(frappe.ValidationError,'quota changed'):req.approve()

    def test_disabled_policy_preserves_legacy_flow_on_rotational_schedule(self):
        self.policy.db_set('rotation_enabled',0)
        self.assertIsNone(self.balance())
        req=self.request(days=2)
        with self.assertRaises(frappe.ValidationError):req.submit_for_approval()

    def test_fresh_request_cannot_override_pending_paid_split(self):
        req=self.request(days=6);req.submit_for_approval()
        fresh=g.get_doc('Leave Application',req.name)
        fresh.weekly_off_days=99;fresh.paid_leave_days=99;fresh.unpaid_leave_days=0
        fresh.paid_unpaid_split='{}';fresh.save()
        self.assertEqual((fresh.weekly_off_days,fresh.paid_leave_days,fresh.unpaid_leave_days),(4,1.5,.5))

    def test_no_active_paid_allocation_still_allows_weekly_off(self):
        self.f.allocation.db_set('status','Cancelled')
        req=self.request(days=5);req.submit_for_approval();req.approve()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days,req.unpaid_leave_days),(4,0,1))

    def test_approval_save_error_does_not_leave_recalculation_permission(self):
        req=self.request(days=5);req.submit_for_approval()
        frappe.db.savepoint('approval_save_failure')
        with patch.object(req,'save',side_effect=RuntimeError('Synthetic failed save')):
            with self.assertRaises(RuntimeError):req.approve()
        self.assertFalse(req.flags.get('saving_approved_leave_split'))
        frappe.db.rollback(save_point='approval_save_failure')
        req.reload();req.paid_leave_days=99;req.save();req.reload()
        self.assertEqual((req.weekly_off_days,req.paid_leave_days),(4,1))

    def test_approved_split_and_dates_remain_derived_after_repeated_save(self):
        req=self.request(days=6);req.submit_for_approval();req.approve()
        self.assertFalse(req.flags.get('saving_approved_leave_split'))
        for _ in range(2):
            req.weekly_off_days=99;req.paid_leave_days=99;req.unpaid_leave_days=0
            req.paid_unpaid_split='{}';req.chargeable_dates='{}';req.total_leave_days=99
            req.save();req.reload()
            self.assertEqual((req.weekly_off_days,req.paid_leave_days,req.unpaid_leave_days,req.total_leave_days),(4,1.5,.5,6))
        self.assertEqual(self.f.allocation.reload().balance_leaves,0)

    def test_submission_does_not_authorize_later_direct_status_change(self):
        req=self.request(days=5);req.submit_for_approval()
        self.assertFalse(req.flags.get('workflow_action'))
        self.assertFalse(req.flags.get('freeze_policy_routing'))
        req.status='Approved'
        with self.assertRaises(frappe.ValidationError):req.save()
        self.assertFalse(req.flags.get('workflow_action'))
        req.reload();self.assertEqual(req.status,'Pending Approval')
        self.assertEqual(self.f.allocation.reload().balance_leaves,1.5)

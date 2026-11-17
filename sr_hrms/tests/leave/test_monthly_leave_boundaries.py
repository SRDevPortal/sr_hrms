"""Monthly leave boundary UAT using disposable transactional employee fixtures."""
import frappe
from frappe.utils import add_days, getdate
from sr_hrms.services import employee_gateway as g
from sr_hrms.services.leave_accrual import accrue_policy
from sr_hrms.services.leave_settlement import close_month, cancel_settlement
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_policy_settlement import TestPolicySettlement

class TestMonthlyLeaveBoundaries(FrappeTestCase):
    setUp = TestPolicySettlement.setUp
    tearDown = TestPolicySettlement.tearDown
    version = TestPolicySettlement.version

    def test_month_start_lapse_preserves_next_month_credit(self):
        self.leave_policy.db_set('credit_at_month_start',1)
        self.version('Monthly Lapse')
        row=g.get_doc('Leave Monthly Settlement',close_month(self.allocation.name,self.start))
        self.assertEqual(row.expired_days,1.5)
        self.assertEqual(self.allocation.reload().balance_leaves,1.5)
        self.assertEqual(close_month(self.allocation.name,self.start),row.name)
        self.assertEqual(self.allocation.reload().balance_leaves,1.5)

    def test_period_end_carry_cap_expires_excess(self):
        self.leave_policy.leave_policy_details[0].db_set('max_carry_forward',1)
        self.version('Carry Forward')
        self.allocation.db_set('to_date',self.end);self.period.db_set('to_date',self.end)
        g.get_doc(dict(doctype='Leave Period',company=self.company.name,period_name='Next',from_date=add_days(self.end,1),to_date='2027-12-31')).insert()
        row=g.get_doc('Leave Monthly Settlement',close_month(self.allocation.name,self.start))
        self.assertEqual(row.carry_forward_days,1)
        self.assertEqual(row.expired_days,.5)
        self.assertEqual(g.get_value('Leave Allocation',row.target_allocation,'balance_leaves'),1)
        cancel_settlement(row.name,'UAT undo')
        self.assertEqual(self.allocation.reload().balance_leaves,1.5)

    def test_year_end_encashment_consumes_balance(self):
        self.version('Year-end Encashment')
        self.allocation.db_set('to_date',self.end)
        row=g.get_doc('Leave Monthly Settlement',close_month(self.allocation.name,self.start))
        self.assertEqual(row.encashed_days,1.5)
        self.assertEqual(row.amount,1500)
        self.assertEqual(self.allocation.reload().balance_leaves,0)
        self.assertEqual(row.carry_forward_days,0)

    def test_non_encashable_type_never_gets_cash(self):
        self.leave_policy.leave_policy_details[0].db_set('encashable',0)
        self.version('Monthly Encashment')
        row=g.get_doc('Leave Monthly Settlement',close_month(self.allocation.name,self.start))
        self.assertEqual(row.encashed_days,0)
        self.assertEqual(row.amount,0)
        self.assertEqual(self.allocation.reload().balance_leaves,1.5)

    def test_disabled_policy_posts_no_credit(self):
        self.leave_policy.db_set('disabled',1)
        self.assertEqual(accrue_policy(self.leave_policy.name)['days_credited'],0)
        self.assertEqual(self.allocation.reload().balance_leaves,0)

    def test_future_cutoff_rejected(self):
        from frappe.utils import today
        with self.assertRaises(frappe.ValidationError):
            accrue_policy(self.leave_policy.name,add_days(today(),1))
        self.assertEqual(self.allocation.reload().balance_leaves,0)

    def test_month_end_credit_due_only_next_day(self):
        self.assertEqual(accrue_policy(self.leave_policy.name,self.end)['days_credited'],0)
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,1))['days_credited'],1.5)
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,1))['days_credited'],0)

    def test_same_policy_contiguous_assignments_keep_full_month_credit(self):
        assignment=g.get_value('Leave Policy Assignment',{'employee':self.employee.name,'leave_policy':self.leave_policy.name},'name')
        g.get_doc('Leave Policy Assignment',assignment).db_set('to_date',add_days(self.start,14))
        g.get_doc(dict(doctype='Leave Policy Assignment',employee=self.employee.name,leave_policy=self.leave_policy.name,from_date=add_days(self.start,15),status='Active')).insert()
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,1))['days_credited'],1.5)

    def test_leap_february_credits_one_installment(self):
        self.leave_policy.db_set('accrual_start_date','2024-02-01')
        g.get_doc('Leave Policy Assignment',g.get_value('Leave Policy Assignment',{'employee':self.employee.name},'name')).db_set('from_date','2024-02-01')
        self.employee.db_set('current_company_joining_date','2024-02-01')
        self.period.db_set({'from_date':'2024-02-01','to_date':'2024-02-29'})
        self.allocation.db_set({'from_date':'2024-02-01','to_date':'2024-02-29'})
        self.assertEqual(accrue_policy(self.leave_policy.name,'2024-02-29')['days_credited'],0)
        self.assertEqual(accrue_policy(self.leave_policy.name,'2024-03-01')['days_credited'],1.5)
        self.assertEqual(accrue_policy(self.leave_policy.name,'2024-03-01')['days_credited'],0)

    def test_mid_month_exit_stops_full_month_credit(self):
        self.employee.db_set('last_working_date',add_days(self.start,14))
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,1))['days_credited'],0)
        self.assertEqual(self.allocation.reload().balance_leaves,0)

    def full_month_policy(self, probation=.5, confirmed=1.5, **kwargs):
        return self.version('Carry Forward', probation_credit_enabled=1,
            probation_leave_type=self.leave.name, probation_monthly_credit=probation,
            confirmed_monthly_credit=confirmed, probation_partial_month='Full Month',
            probation_credit_timing='Month Start', **kwargs)

    def test_last_day_joiner_receives_full_1_5_on_joining_day(self):
        self.employee.db_set('current_company_joining_date',self.end)
        self.full_month_policy(1.5,1.5)
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,-1))['days_credited'],0)
        self.assertEqual(accrue_policy(self.leave_policy.name,self.end)['days_credited'],1.5)
        self.assertEqual(accrue_policy(self.leave_policy.name,self.end)['days_credited'],0)

    def test_last_day_joiner_probation_receives_full_half_day(self):
        self.employee.db_set('current_company_joining_date',self.end)
        self.full_month_policy()
        self.assertEqual(accrue_policy(self.leave_policy.name,self.end)['days_credited'],.5)

    def test_probation_confirmation_next_month_rate(self):
        self.employee.db_set('current_company_joining_date',self.start)
        self.employee.db_set('probation_end_date',add_days(self.start,14))
        self.full_month_policy(probation_transition='Probation End Date',probation_transition_month='Next Month')
        self.assertEqual(accrue_policy(self.leave_policy.name,self.start)['days_credited'],.5)
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,1))['days_credited'],1.5)
        self.assertEqual(self.allocation.reload().balance_leaves,2)

    def test_joining_day_policy_assignment_applies_full_month_rule(self):
        from unittest.mock import patch
        self.employee.db_set('current_company_joining_date',self.end)
        policy=self.full_month_policy(1.5,1.5,assignment_only=1)
        assignment=g.get_doc(dict(doctype='HR Policy Assignment',company=self.company.name,
            policy=policy.name,assignment_type='Employee Override',from_date=self.end,
            members=[dict(employee=self.employee.name)])).insert()
        with patch('sr_hrms.services.policy_assignment.today',return_value=self.end):
            assignment.activate_assignment(date_override=1,reason='Initial joining-day UAT policy assignment')
        self.assertEqual(accrue_policy(self.leave_policy.name,self.end)['days_credited'],1.5)

    def test_true_assignment_gap_is_not_merged(self):
        assignment=g.get_value('Leave Policy Assignment',{'employee':self.employee.name},'name')
        g.get_doc('Leave Policy Assignment',assignment).db_set('to_date',add_days(self.start,13))
        g.get_doc(dict(doctype='Leave Policy Assignment',employee=self.employee.name,leave_policy=self.leave_policy.name,from_date=add_days(self.start,15),status='Active')).insert()
        self.assertEqual(accrue_policy(self.leave_policy.name,add_days(self.end,1))['days_credited'],0)

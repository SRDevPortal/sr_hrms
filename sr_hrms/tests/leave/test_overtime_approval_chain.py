import json
from unittest.mock import patch
import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios as Fixture
from sr_hrms.tests.shared.factories import create_user,assign_company,create_comp_off_attendance,create_employee,create_company_masters
from sr_hrms.services.policy_overtime import overtime_hours


class TestOvertimeApprovalChain(FrappeTestCase):
    setUp=Fixture.setUp

    def setup_chain(self,same_user=False,accounts=False,manager=False,fallback=False):
        a=create_user('Employee HRO' if manager else 'HR HRO');assign_company(a,self.f.company)
        b=a if same_user else create_user('Accounts Manager HRO' if accounts else 'HR HRO')
        if b!=a:assign_company(b,self.f.company)
        if accounts:
            # An operational reviewer needs an enabled employee login in this
            # company; a legacy role label alone is not a company identity.
            b.add_roles('Employee HRO')
            create_employee(self.f.company,create_company_masters(self.f.company),user_id=b.name)
        if manager:
            person=create_employee(self.f.company,create_company_masters(self.f.company),user_id=a.name)
            self.f.employee.db_set('reports_to',person.name)
        policy=self.f.version('Carry Forward',ot_payroll_enabled=1,ot_allow_off_days=1,
            ot_approval_mode='Approval Chain',ot_approval_stages=[
                dict(stage_label='Manager',approver_mode='Reporting Manager' if manager else 'Named User',named_user=None if manager else a.name,fallback_user=b.name if fallback else None),
                dict(stage_label='Accounts',approver_mode='Named User',named_user=b.name)])
        att=create_comp_off_attendance(self.f.employee,self.f.start,hours=9)
        att.db_set('overtime_minutes',60)
        req=frappe.get_doc(dict(doctype='Overtime Approval',company=self.f.company.name,
            employee=self.f.employee.name,attendance_date=self.f.start,approved_minutes=60,reason='Chain test')).insert()
        req.submit_for_approval()
        return a,b,req,att,policy

    def test_ordered_approval_and_frozen_audit(self):
        a,b,req,att,policy=self.setup_chain()
        frappe.set_user(b.name)
        with self.assertRaises(frappe.PermissionError):req.approve(expected_stage=0)
        frappe.set_user(a.name);req.approve('Stage one',expected_stage=0)
        self.assertEqual(req.reload().status,'Pending Approval')
        self.assertEqual(req.approval_stage,'Accounts')
        self.assertEqual(overtime_hours(self.f.employee.name,self.f.company.name,self.f.start,self.f.end),0)
        frappe.set_user(b.name)
        with patch('sr_hrms.services.hr_policy.policy_for',side_effect=AssertionError('Do not reroute submitted decisions')):
            req.approve('Stage two',expected_stage=1)
        self.assertEqual(req.reload().status,'Approved')
        self.assertEqual(len(json.loads(req.approval_history)),2)
        self.assertEqual(overtime_hours(self.f.employee.name,self.f.company.name,self.f.start,self.f.end),1)

    def test_same_reviewer_cannot_double_click_through_stages(self):
        a,b,req,_,_=self.setup_chain(same_user=True)
        frappe.set_user(a.name);req.approve(expected_stage=0)
        with self.assertRaises(frappe.ValidationError):req.approve(expected_stage=0)
        with self.assertRaises(frappe.ValidationError):req.reject('Stale',expected_stage=0)
        self.assertEqual(req.reload().status,'Pending Approval')
        req.reject('Rejected at final stage',expected_stage=1)
        self.assertEqual(req.reload().status,'Rejected')
        self.assertEqual(len(json.loads(req.approval_history)),2)

    def test_invalid_actual_ot_blocks_approval_and_payroll(self):
        a,b,req,att,_=self.setup_chain()
        att.db_set('working_hours',.25)
        frappe.set_user(a.name)
        with self.assertRaises(frappe.ValidationError):req.approve(expected_stage=0)
        with self.assertRaises(frappe.ValidationError):overtime_hours(self.f.employee.name,self.f.company.name,self.f.start,self.f.end)

    def test_missing_stages_and_cross_company_approver_rejected(self):
        with self.assertRaises(frappe.ValidationError):self.f.version(ot_approval_mode='Approval Chain')
        user=create_user('HR HRO')
        with self.assertRaises(frappe.ValidationError):
            self.f.version(ot_approval_mode='Approval Chain',ot_approval_stages=[
                dict(stage_label='Accounts',approver_mode='Named User',named_user=user.name)])

    def test_policy_rate_inputs_and_quantity_options_validate(self):
        for values in [dict(ot_hour_divisor=0),dict(ot_fixed_days=0),dict(ot_normal_hours=-1),
                       dict(ot_multiplier=-1),dict(ot_weekly_off_hours=25),dict(ot_eligibility_mode='Invalid')]:
            with self.subTest(values=values),self.assertRaises(frappe.ValidationError):self.f.version(**values)

    def test_accounts_reviewer_can_read_only_assigned_request_and_approve(self):
        a,b,req,_,_=self.setup_chain(accounts=True)
        frappe.set_user(a.name);req.approve(expected_stage=0)
        frappe.set_user(b.name)
        req.check_permission('read')
        self.assertIn(req.name,frappe.get_list('Overtime Approval',pluck='name'))
        req.approve(expected_stage=1)
        self.assertEqual(req.reload().status,'Approved')

    def test_reporting_manager_without_hr_role_can_review(self):
        a,b,req,_,_=self.setup_chain(manager=True)
        frappe.set_user(a.name)
        req.check_permission('read')
        self.assertIn(req.name,frappe.get_list('Overtime Approval',pluck='name'))
        req.approve(expected_stage=0)
        self.assertEqual(req.reload().status,'Pending Approval')

    def test_disabled_primary_uses_frozen_fallback(self):
        a,b,req,_,_=self.setup_chain(fallback=True)
        frappe.db.set_value('User',a.name,'enabled',0)
        frappe.set_user(a.name)
        with self.assertRaises(frappe.PermissionError):req.approve(expected_stage=0)
        frappe.set_user(b.name);req.approve(expected_stage=0)
        self.assertEqual(req.reload().approval_stage,'Accounts')
        req.approve(expected_stage=1)
        self.assertEqual(req.reload().status,'Approved')

    def test_self_approval_is_blocked_by_default(self):
        a,b,req,_,_=self.setup_chain()
        self.f.employee.db_set('user_id',a.name)
        frappe.set_user(a.name)
        with self.assertRaises(frappe.PermissionError):req.approve(expected_stage=0)

    def test_draft_cannot_forge_stage_or_history(self):
        a,b,req,_,_=self.setup_chain()
        req.rules_snapshot='{}';req.approval_history='[]';req.approval_stage='Fake'
        req.flags.policy_action=False
        with self.assertRaises(frappe.ValidationError):req.save(ignore_permissions=True)
        self.assertEqual(req.reload().approval_stage,'Manager')

    def test_rate_bases_divisors_and_day_multipliers(self):
        from sr_hrms.services.overtime_policy import hourly_rate
        context=frappe._dict(basic=12000,monthly_gross=24000,annual_ctc=360000)
        p=frappe._dict(name='TEST',ot_payroll_enabled=1,ot_hour_divisor=6,ot_multiplier=1,
            ot_weekly_off_multiplier=2,ot_holiday_multiplier=3,ot_divisor_mode='Calendar Days')
        for basis,monthly in [('Basic',12000),('Monthly Gross',24000),('Monthly TCTC',30000)]:
            p.ot_salary_basis=basis
            for event,multiplier in [('Additional Date',1),('Weekly Off',2),('Holiday',3)]:
                rate,evidence=hourly_rate(p,context,'2024-02-29',event)
                self.assertAlmostEqual(rate,monthly/29/6*multiplier)
                self.assertEqual(evidence['month_divisor'],29)
        p.ot_divisor_mode='Fixed Days';p.ot_fixed_days=26
        self.assertAlmostEqual(hourly_rate(p,context,'2024-02-29','Weekly Off')[0],30000/26/6*2)

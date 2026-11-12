"""Configurable overtime requirements, using rollback-only synthetic fixtures."""
from datetime import datetime, timedelta
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_eternity_scenarios import TestEternityScenarios as Scenarios
from sr_hrms.tests.payroll.test_configurable_payroll import TestConfigurablePayroll as Payroll
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.policy_overtime import overtime_hours


class TestRequirementProbes(FrappeTestCase):
    setUp = Scenarios.setUp
    schedule = Scenarios.schedule
    punch = Scenarios.punch

    def test_normal_eight_hour_boundary_and_one_hour_ot(self):
        self.schedule('10:00:00', '18:00:00', 8, True)
        for offset, minutes, expected in [(0, 479, 0), (1, 480, 0), (2, 481, 1), (3, 540, 60)]:
            row = self.punch(add_days(self.f.start, offset), '10:00:00', minutes)
            self.assertEqual(row.overtime_minutes, expected)

    def test_late_arrival_must_complete_eight_worked_hours_before_ot(self):
        self.schedule('10:00:00', '18:00:00', 8, True)
        self.f.version('Carry Forward',ot_eligibility_mode='After Worked Hours',ot_normal_hours=8)
        row = self.punch(self.f.start, '13:00:00', 360)
        self.assertEqual(row.working_hours, 6)
        self.assertEqual(row.overtime_minutes, 0, '13:00-19:00 is only six worked hours; clock-based OT currently pays 60 minutes')

    def test_overtime_cannot_exceed_all_actual_work(self):
        self.schedule('10:00:00','18:00:00',8,True)
        self.f.version('Carry Forward',ot_payroll_enabled=1,ot_approval_mode='Recorded Attendance')
        row=self.punch(self.f.start,'18:30:00',30)
        hours=overtime_hours(self.f.employee.name,self.f.company.name,self.f.start,self.f.end)
        self.assertEqual(row.working_hours,.5)
        self.assertLessEqual(hours,.5,'18:30-19:00 is only 30 minutes work, but payroll receives 60 minutes OT')

    def test_breaks_must_not_create_ot_before_eight_worked_hours(self):
        from sr_hrms.api.manual_attendance import review_changes
        self.schedule('10:00:00', '18:00:00', 8, True)
        self.f.version('Carry Forward',ot_payroll_enabled=1,ot_approval_mode='Recorded Attendance')
        row=self.punch(self.f.start,'10:00:00',540)
        with patch('sr_hrms.api.manual_attendance.allowed_company',return_value=self.f.company.name):
            result=review_changes(self.f.start,[dict(employee=self.f.employee.name,
                modified=str(row.modified),status='Calculate from times',
                manual_in=f'{self.f.start} 10:00:00',manual_out=f'{self.f.start} 19:00:00',
                break_minutes=180,reason='Audit three-hour break')],1)
        self.assertEqual(result['saved'],1,result)
        row.reload()
        self.assertEqual(row.working_hours, 6)
        self.assertEqual(row.overtime_minutes, 0, 'Six actual hours with a three-hour break currently produce 60 minutes OT')

    def test_six_hour_weekly_off_required_work_starts_ot(self):
        day = getdate(self.f.start).strftime('%A')
        self.schedule('10:00:00', '18:00:00', 8, True, (day,))
        self.f.version('Carry Forward', weekly_off_full_benefit_hours=6,
            ot_eligibility_mode='After Worked Hours',ot_weekly_off_hours=6,
            weekly_off_benefit='Double pay', ot_payroll_enabled=1,
            ot_approval_mode='Recorded Attendance', ot_allow_off_days=1, ot_allow_with_benefit=1)
        row = self.punch(self.f.start, '10:00:00', 420)
        self.assertEqual(row.attendance_status, 'Weekly Off')
        self.assertEqual(row.overtime_minutes, 60, 'Seven hours on weekly off should yield one hour OT under requested six-hour rule')

    def test_weekly_off_policy_shift_override(self):
        day = getdate(self.f.start).strftime('%A')
        shift, schedule = self.schedule('10:00:00', '16:00:00', 6, True, (day,))
        self.f.version('Carry Forward',weekly_off_shift_type=shift.name)
        attendance=self.punch(self.f.start,'10:00:00',420)
        self.assertEqual(attendance.shift_type,shift.name)
        self.assertEqual(attendance.overtime_minutes,60)

    def test_default_six_hour_shift_and_explicit_eight_hour_working_rows(self):
        day = getdate(self.f.start).strftime('%A')
        shift, schedule = self.schedule('10:00:00','18:00:00',8,True,(day,))
        rest_shift = frappe.get_doc(dict(doctype='Shift Type',company=self.f.company.name,
            shift_name='Audit six-hour rest shift '+frappe.generate_hash(),start_time='10:00:00',
            end_time='16:00:00',attendance_policy=shift.attendance_policy,
            allow_check_out_after_shift_end_time=180)).insert()
        schedule.default_shift_type = rest_shift.name
        schedule.save()
        off = self.punch(self.f.start,'10:00:00',420)
        work = self.punch(add_days(self.f.start,1),'10:00:00',540)
        self.assertEqual(off.shift_type,rest_shift.name)
        self.assertEqual(off.overtime_minutes,60)
        self.assertEqual(work.shift_type,shift.name)
        self.assertEqual(work.overtime_minutes,60)

    def test_double_pay_and_tctc_ot_together_with_explicit_six_hour_shift(self):
        f = self.f
        day = getdate(f.start).strftime('%A')
        self.schedule('10:00:00', '16:00:00', 6, True, (day,))
        f.version('Carry Forward', weekly_off_full_benefit_hours=6, weekly_off_benefit='Double pay',
            total_pay_multiplier=2, ordinary_pay_included=1, ot_payroll_enabled=1,
            ot_approval_mode='HR Approval Required', ot_allow_off_days=1, ot_allow_with_benefit=1)
        row = self.punch(f.start, '10:00:00', 480)
        self.assertEqual(row.overtime_minutes, 120)
        benefit = frappe.get_doc(dict(doctype='Holiday Work Request', employee=f.employee.name,
            work_date=f.start, comp_off_days=1, reason='Requirement audit')).insert()
        benefit.submit_for_approval()
        benefit.approve()
        self.assertEqual(benefit.extra_pay_amount, 1000)
        self.assertFalse(benefit.comp_off_ledger_entry)
        self.assertEqual(overtime_hours(f.employee.name, f.company.name, f.start, f.end), 0)
        approval = frappe.get_doc(dict(doctype='Overtime Approval', company=f.company.name,
            employee=f.employee.name, attendance_date=f.start, approved_minutes=120, reason='Requirement audit')).insert()
        approval.submit_for_approval()
        approval.approve()
        hours = overtime_hours(f.employee.name, f.company.name, f.start, f.end)
        self.assertEqual(hours, 2)
        helper = Payroll(methodName='runTest')
        helper.company, helper.effective_from = f.company, f.start
        component = helper._component('Audit OT', 'AUDOT')
        rule = helper._rule(component, '0')
        rule.calculation_method = 'Quantity x Rate'
        rule.quantity_variable = 'overtime_hours'
        rule.proration_method = 'None'
        rule.use_recorded_overtime = 1
        rule.overtime_rate_formula = 'annual_ctc / 12 / payroll_month_days / 8'
        rule.save()
        helper._approve(rule)
        from sr_hrms.services.payroll_rules import calculate_effective_rule
        context = frappe._dict(annual_ctc=360000, overtime_hours=hours, payroll_month_days=31,
            salary_proration_factor=.5, calendar_proration_factor=1)
        result = calculate_effective_rule(f.company.name, component.name, context,
            frappe._dict(name='AUDIT', rule_overrides=[]), f.employee.name, f.start, f.end)[1]
        self.assertAlmostEqual(result.amount, 241.94, places=2)
        self.assertAlmostEqual(benefit.extra_pay_amount + result.amount, 1241.94, places=2)
        for off_days, with_benefit in [(0,1),(1,0)]:
            policy = frappe.get_doc('HR Policy Settings', benefit.policy_version)
            policy.ot_allow_off_days, policy.ot_allow_with_benefit = off_days, with_benefit
            with patch('sr_hrms.services.hr_policy.policy_for', return_value=policy):
                self.assertEqual(overtime_hours(f.employee.name,f.company.name,f.start,f.end),0)

    def test_tctc_formula_handles_all_month_lengths_without_double_multiplier(self):
        from sr_hrms.services.payroll_rules import evaluate_expression
        for days in (28,29,30,31):
            context = dict(annual_ctc=360000,payroll_month_days=days,overtime_hours=2)
            result = evaluate_expression('annual_ctc / 12 / payroll_month_days / 8 * overtime_hours',context)
            self.assertAlmostEqual(result,30000/days/8*2)

    def test_hr_department_comp_off_overrides_company_double_pay(self):
        from sr_hrms.tests.leave.test_optional_policies import TestOptionalPolicies
        from sr_hrms.services.hr_policy import comp_expiry, compensation_rule, policy_for
        from frappe.utils import add_months
        f = self.f
        f.version('Carry Forward',weekly_off_benefit='Double pay',holiday_benefit='Double pay')
        hr = f.version('Carry Forward',assignment_only=1,weekly_off_benefit='Comp-off leave',
            holiday_benefit='Comp-off leave',comp_off_expiry_mode='Calendar Months',comp_off_months=3,expiry_inclusive=1)
        TestOptionalPolicies.assignment(self,hr,'Department')
        actual = policy_for(f.company.name,f.start,f.employee.name)
        self.assertEqual(actual.name,hr.name)
        for event in ('Weekly Off','Holiday'):
            self.assertEqual(compensation_rule(actual,event).benefit,'Comp-off leave')
        self.assertEqual(getdate(comp_expiry(f.company.name,f.start,f.employee.name)),getdate(add_months(f.start,3)))


class TestPayslipRequirement(FrappeTestCase):
    def test_approved_ot_and_double_pay_reach_salary_slip_once(self):
        self.payslip_case()

    def test_midmonth_salary_revision_uses_salary_on_ot_work_date(self):
        self.payslip_case(revision=True)

    def test_policy_tctc_rate_reaches_payslip(self):
        self.payslip_case(policy_rate=True)

    def test_policy_tctc_rate_uses_work_date_salary_revision(self):
        self.payslip_case(revision=True,policy_rate=True)

    def test_annual_ctc_assignment_uses_policy_rate(self):
        self.payslip_case(policy_rate=True,annual_basis=True)

    def payslip_case(self, revision=False,policy_rate=False,annual_basis=False):
        from sr_hrms.tests.payroll.test_payroll import TestPayroll
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        p = TestPayroll(methodName='runTest')
        p.setUp()
        employee = p._employee_with_payroll()
        if annual_basis:
            assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
            assignment.salary_basis='Annual CTC'
            assignment.annual_ctc=1200000
            assignment.save()
        leave = gateway.get_doc(dict(doctype='Leave Type',company=p.company.name,
            leave_type_name='Audit leave '+frappe.generate_hash())).insert()
        lp = gateway.get_doc(dict(doctype='Leave Policy',company=p.company.name,policy_name='Audit LP',
            leave_policy_details=[dict(leave_type=leave.name,annual_allocation=12)])).insert()
        policy = frappe.get_doc(dict(doctype='HR Policy Settings',company=p.company.name,
            policy_title='Audit OT and weekly off',effective_from=p.period_start,leave_policy=lp.name,
            weekly_off_benefit='Double pay',weekly_off_full_benefit_hours=6,
            ot_salary_basis='Monthly TCTC',ot_divisor_mode='Calendar Days',ot_hour_divisor=8,ot_multiplier=1,
            comp_off_credit_mode='Application + HR Approval',ot_payroll_enabled=1,
            ot_allow_off_days=1,ot_allow_with_benefit=1,ot_approval_mode='HR Approval Required')).insert()
        with patch('sr_hrms.sr_hrms.doctype.hr_policy_settings.hr_policy_settings.today',return_value=p.period_start):
            policy.activate_policy()
        component = p._component('Audit overtime','Earning',depends_on_payment_days=0)
        p.structure.append('earnings',dict(salary_component=component.name,component_type='Earning',
            formula='annual_ctc / 12 / payroll_month_days / 8 * overtime_hours',depends_on_payment_days=0))
        if policy_rate:
            helper=Payroll(methodName='runTest');helper.company=p.company;helper.effective_from=p.period_start
            rule=helper._rule(component,'0')
            rule.update(dict(calculation_method='Quantity x Rate',quantity_variable='overtime_hours',
                use_recorded_overtime=1,overtime_rate_method='Policy Rate',proration_method='None'))
            rule.save();helper._approve(rule)
            p.structure.earnings[-1].rule_mode='Approved Payroll Rule'
            p.structure.earnings[-1].formula=''
        p.structure.save()
        day = p._first_weekly_off()
        attendance = create_comp_off_attendance(employee,day,hours=8)
        attendance.db_set('overtime_minutes',120)
        benefit=frappe.get_doc(dict(doctype='Holiday Work Request',employee=employee.name,
            work_date=day,comp_off_days=1,reason='Audit final slip')).insert()
        benefit.submit_for_approval()
        benefit.approve()
        ot=frappe.get_doc(dict(doctype='Overtime Approval',employee=employee.name,company=p.company.name,
            attendance_date=day,approved_minutes=120,reason='Audit final slip')).insert()
        ot.submit_for_approval()
        ot.approve()
        if revision:
            assignment=gateway.get_doc('Salary Structure Assignment',{'employee':employee.name})
            assignment.to_date=add_days(p.period_start,14)
            assignment.save()
            gateway.get_doc(dict(doctype='Salary Structure Assignment',employee=employee.name,
                salary_structure=p.structure.name,base_salary=200000,
                from_date=add_days(p.period_start,15))).insert(ignore_permissions=True)
        slip=gateway.get_doc('Salary Slip',p._payroll_entry().generate_salary_slips()[0])
        days=getdate(p.period_end).day
        expected_ot=round(100000/days/8*2,2)
        expected_benefit=round(100000/days,2)
        lines=[r for r in slip.earnings if r.salary_component==component.name]
        self.assertEqual(len(lines),1)
        self.assertEqual(lines[0].amount,expected_ot)
        self.assertEqual(benefit.extra_pay_amount,expected_benefit)
        if not revision:
            self.assertEqual(slip.gross_pay,100000+expected_ot+expected_benefit)
        self.assertAlmostEqual(slip.net_pay,slip.gross_pay-slip.total_deduction,places=2)
        self.assertEqual(len([r for r in slip.earnings if r.holiday_work_request==benefit.name]),1)
        before=slip.gross_pay
        slip.save(ignore_permissions=True)
        self.assertEqual(slip.reload().gross_pay,before)

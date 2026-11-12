"""Database-backed integration tests; all employees and policies are synthetic."""
import json
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days, get_first_day, get_last_day, add_months, today
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.leave.test_policy_settlement import TestPolicySettlement as Fixture
from sr_hrms.services import employee_gateway
from sr_hrms.services.hr_policy import policy_for
from sr_hrms.services.leave_accrual import accrue_policy
from sr_hrms.services.leave_settlement import close_month, cancel_settlement


class TestOptionalPolicies(FrappeTestCase):
    def setUp(self):
        self.invitation = patch('sr_hrms.services.employee_activation.invite_on_activation')
        self.invitation.start()
        self.addCleanup(self.invitation.stop)
        self.f = Fixture(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.tearDown)

    def assignment(self, policy, kind='Policy Group', employee=None):
        f = self.f
        doc = frappe.get_doc(dict(doctype='HR Policy Assignment', company=f.company.name,
            policy=policy.name, assignment_type=kind, from_date=f.start,
            department=f.employee.department if kind == 'Department' else None,
            members=[dict(employee=employee or f.employee.name)])).insert()
        with patch('sr_hrms.services.policy_assignment.today', return_value=f.start):
            doc.activate_assignment()
        return doc

    def test_unassigned_policy_never_changes_company_or_employee(self):
        f = self.f
        baseline = f.version('Carry Forward')
        f.version('Monthly Lapse', assignment_only=1)
        self.assertEqual(policy_for(f.company.name, f.start).name, baseline.name)
        self.assertEqual(policy_for(f.company.name, f.start, f.employee.name).name, baseline.name)
        row = frappe.get_doc('Leave Monthly Settlement', close_month(f.allocation.name, f.start))
        self.assertEqual(row.expired_days, 0)
        self.assertEqual(row.closing, 1.5)

    def test_assignment_priority_and_date_boundaries(self):
        f = self.f
        baseline = f.version('Carry Forward')
        department = f.version('Monthly Lapse', assignment_only=1)
        group = f.version('Monthly Encashment', assignment_only=1)
        override = f.version('Period-end Lapse', assignment_only=1)
        self.assignment(department, 'Department')
        self.assertEqual(policy_for(f.company.name, f.start, f.employee.name).name, department.name)
        self.assignment(group)
        self.assertEqual(policy_for(f.company.name, f.start, f.employee.name).name, group.name)
        self.assignment(override, 'Employee Override')
        self.assertEqual(policy_for(f.company.name, f.start, f.employee.name).name, override.name)
        self.assertEqual(policy_for(f.company.name, f.start).name, baseline.name)
        self.assertIsNone(policy_for(f.company.name, add_days(f.start, -1), f.employee.name))

    def test_same_priority_overlap_and_active_edit_are_rejected(self):
        policy = self.f.version(assignment_only=1)
        assignment = self.assignment(policy)
        with self.assertRaises(frappe.ValidationError): self.assignment(policy)
        assignment.to_date = self.f.end
        with self.assertRaises(frappe.ValidationError): assignment.save()

    def test_monthly_lapse_replay_and_reversal(self):
        f = self.f
        policy = f.version('Monthly Lapse', assignment_only=1)
        self.assignment(policy)
        name = close_month(f.allocation.name, f.start)
        row = frappe.get_doc('Leave Monthly Settlement', name)
        self.assertEqual((row.expired_days, row.encashed_days, row.amount), (1.5, 0, 0))
        self.assertEqual(close_month(f.allocation.name, f.start), name)
        f.allocation.reload()
        self.assertEqual(f.allocation.balance_leaves, 0)
        cancel_settlement(name, 'Synthetic reversal')
        f.allocation.reload()
        self.assertEqual(f.allocation.balance_leaves, 1.5)

    def test_probation_credit_and_replay(self):
        f = self.f
        f.employee.db_set('current_company_joining_date', f.start)
        f.version('Carry Forward', probation_credit_enabled=1, probation_leave_type=f.leave.name,
                  probation_monthly_credit=.5, confirmed_monthly_credit=1.5)
        first = accrue_policy(f.leave_policy.name)
        self.assertEqual(first['days_credited'], .5)
        self.assertEqual(accrue_policy(f.leave_policy.name)['days_credited'], 0)
        f.allocation.reload()
        self.assertEqual(f.allocation.balance_leaves, .5)

    def test_disabled_probation_preserves_existing_rate(self):
        f = self.f
        f.version('Carry Forward', probation_credit_enabled=0, probation_monthly_credit=0)
        self.assertEqual(accrue_policy(f.leave_policy.name)['days_credited'], 1.5)

    def test_invalid_options_rejected(self):
        for values in ({'ed_enabled': 1, 'ed_monthly_count': 0},
                       {'ot_payroll_enabled': 1, 'ot_round_minutes': 0},
                       {'ot_payroll_enabled': 1, 'ot_min_minutes': 90, 'ot_max_minutes': 60},
                       {'off_quota_enabled': 1, 'off_quota_count': 32},
                       {'leave_approval_mode': 'Named User'}):
            with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
                self.f.version(**values)

    def test_ot_disabled_is_zero_even_with_recorded_hours(self):
        from sr_hrms.services.policy_overtime import overtime_hours
        f = self.f
        f.version()
        row = frappe._dict(attendance_date=f.start, overtime_minutes=120)
        with patch('sr_hrms.services.policy_overtime.frappe.get_all', return_value=[row]):
            # Resolve policy separately because both modules share frappe.
            with patch('sr_hrms.services.hr_policy.policy_for', return_value=frappe._dict(ot_payroll_enabled=0)):
                self.assertEqual(overtime_hours(f.employee.name, f.company.name, f.start, f.end), 0)

    def test_ot_requires_approval_and_caps_to_actual_attendance(self):
        from sr_hrms.services.policy_overtime import overtime_hours
        f = self.f
        policy = frappe._dict(ot_payroll_enabled=1, ot_approval_mode='HR Approval Required',
            ot_allow_off_days=0, ot_allow_with_benefit=1, ot_min_minutes=0, ot_max_minutes=0,
            ot_round_minutes=15, ot_rounding='Down')
        row = frappe._dict(attendance_date=f.start, overtime_minutes=75)
        for approved, expected in [([], 0), ([60], 1), ([120], 1.25)]:
            with patch('sr_hrms.services.hr_policy.policy_for', return_value=policy), \
                 patch('sr_hrms.services.holiday_benefits.work_event', return_value='Additional Date'), \
                 patch('sr_hrms.services.policy_overtime.frappe.get_all', side_effect=[[row], approved]):
                self.assertEqual(overtime_hours(f.employee.name, f.company.name, f.start, f.end), expected)

    def test_ed_does_not_inflate_worked_hours_or_credit_after_shift(self):
        from datetime import datetime
        from sr_hrms.services.policy_requests import apply_ed
        f = self.f
        rows = [frappe._dict(requested_minutes=120, rules_snapshot=json.dumps({'treatment': 'Credit Approved Minutes'}))]
        end = datetime(2026, 1, 1, 19)
        with patch('sr_hrms.services.policy_requests.frappe.get_all', return_value=rows):
            self.assertEqual(apply_ed(f.employee.name, f.company.name, f.start, end, datetime(2026, 1, 1, 17), 7*3600), 7200)
            self.assertEqual(apply_ed(f.employee.name, f.company.name, f.start, end, datetime(2026, 1, 1, 18), 8*3600), 3600)
            self.assertEqual(apply_ed(f.employee.name, f.company.name, f.start, end, datetime(2026, 1, 1, 20), 10*3600), 0)
            self.assertEqual(apply_ed(f.employee.name, f.company.name, f.start, end, None, 0), 0)

    def test_named_approval_blocks_other_hr_and_self(self):
        from sr_hrms.services.policy_approvals import is_routed_reviewer
        doc = frappe._dict(company=self.f.company.name, employee=self.f.employee.name,
            custom_sr_approval_policy='P', custom_sr_policy_approver='manager@example.test',
            custom_sr_policy_fallback='backup@example.test', custom_sr_policy_self_approval=0)
        with patch('sr_hrms.services.policy_approvals.valid_user', return_value=True), \
             patch('sr_hrms.services.policy_approvals.employee_gateway.get_value', return_value='employee@example.test'):
            self.assertTrue(is_routed_reviewer(doc, 'manager@example.test'))
            self.assertTrue(is_routed_reviewer(doc, 'backup@example.test'))
            self.assertFalse(is_routed_reviewer(doc, 'Administrator'))
            self.assertFalse(is_routed_reviewer(doc, 'employee@example.test'))

    def working_schedule(self):
        f = self.f
        attendance_policy = frappe.get_doc(dict(doctype='Attendance Policy', company=f.company.name,
            policy_name=frappe.generate_hash(), full_day_work_percentage=0, minimum_hours_present=9,
            minimum_hours_half_day=4, overtime_enabled=1)).insert()
        shift = frappe.get_doc(dict(doctype='Shift Type', company=f.company.name, shift_name=frappe.generate_hash(),
            start_time='10:00:00', end_time='19:00:00', attendance_policy=attendance_policy.name)).insert()
        schedule = frappe.get_doc(dict(doctype='Work Schedule', company=f.company.name,
            schedule_name=frappe.generate_hash(), schedule_type='Weekly', cycle_length_weeks=1,
            default_shift_type=shift.name, schedule_days=[dict(cycle_week_number=1, day_of_week=day,
                is_working_day=1, expected_working_hours=9, shift_type=shift.name)
                for day in ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')])).insert()
        frappe.get_doc(dict(doctype='Work Schedule Assignment', employee=f.employee.name, company=f.company.name,
            work_schedule=schedule.name, from_date=f.start, status='Active')).insert()
        return shift, schedule

    def test_ed_reservation_rejection_releases_allowance_and_replay(self):
        f = self.f
        self.working_schedule()
        f.version('Carry Forward', ed_enabled=1)
        def request(day, minutes=120):
            return frappe.get_doc(dict(doctype='Early Departure Request', company=f.company.name,
                employee=f.employee.name, attendance_date=day, requested_minutes=minutes, reason='Synthetic ED')).insert()
        first = request(f.start)
        first.submit_for_approval()
        second = request(add_days(f.start, 1))
        with self.assertRaises(frappe.ValidationError): second.submit_for_approval()
        first.reject('Not required')
        second.submit_for_approval()
        second.approve()
        with self.assertRaises(frappe.ValidationError): second.approve()
        second.cancel_request('Undo test')
        third = request(add_days(f.start, 2))
        third.submit_for_approval()
        self.assertEqual(third.status, 'Pending Approval')

    def test_ed_updates_attendance_without_changing_worked_hours(self):
        from sr_hrms.services.attendance.processor import process_employee_attendance
        f = self.f
        self.working_schedule()
        f.version('Carry Forward', ed_enabled=1, ed_attendance_treatment='Credit Approved Minutes')
        for kind, time in [('IN', '10:00:00'), ('OUT', '17:00:00')]:
            employee_gateway.get_doc(dict(doctype='Employee Checkin', employee=f.employee.name,
                company=f.company.name, time=f'{f.start} {time}', log_type=kind)).insert(ignore_permissions=True)
        process_employee_attendance(f.employee.name, f.start)
        attendance = employee_gateway.get_doc('Attendance', employee_gateway.get_value('Attendance',
            {'employee': f.employee.name, 'attendance_date': f.start}, 'name'))
        self.assertEqual(attendance.attendance_status, 'Half Day')
        req = frappe.get_doc(dict(doctype='Early Departure Request', company=f.company.name,
            employee=f.employee.name, attendance_date=f.start, requested_minutes=120, reason='Synthetic ED')).insert()
        req.submit_for_approval()
        req.approve()
        attendance.reload()
        self.assertEqual((attendance.attendance_status, attendance.working_hours, attendance.overtime_minutes), ('Present', 7, 0))
        req.cancel_request('Reverse approved ED')
        attendance.reload()
        self.assertEqual(attendance.attendance_status, 'Half Day')

    def test_ot_approval_rejects_excess_duplicate_and_cancelled_quantity(self):
        from sr_hrms.services.policy_overtime import overtime_hours
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        f = self.f
        f.version('Carry Forward', ot_payroll_enabled=1, ot_allow_off_days=1)
        att = create_comp_off_attendance(f.employee, f.start, hours=10)
        att.db_set('overtime_minutes', 60)
        def request(minutes):
            return frappe.get_doc(dict(doctype='Overtime Approval', company=f.company.name, employee=f.employee.name,
                attendance_date=f.start, approved_minutes=minutes, reason='Synthetic OT')).insert()
        too_much = request(61)
        with self.assertRaises(frappe.ValidationError): too_much.submit_for_approval()
        first = request(60)
        first.submit_for_approval()
        with self.assertRaises(frappe.ValidationError): request(30).submit_for_approval()
        self.assertEqual(overtime_hours(f.employee.name, f.company.name, f.start, f.end), 0)
        first.approve()
        self.assertEqual(overtime_hours(f.employee.name, f.company.name, f.start, f.end), 1)
        first.cancel_request('No longer payable')
        self.assertEqual(overtime_hours(f.employee.name, f.company.name, f.start, f.end), 0)

    def test_roster_exception_future_only_and_quota(self):
        from sr_hrms.services.schedule_exceptions import effective_day, validate_monthly_quota
        f = self.f
        shift, schedule = self.working_schedule()
        f.version('Carry Forward', off_quota_enabled=1, off_quota_count=1)
        exception = frappe.get_doc(dict(doctype='Work Schedule Exception', company=f.company.name,
            employee=f.employee.name, attendance_date=f.start, day_type='Weekly Off', reason='Synthetic rotation')).insert()
        with self.assertRaises(frappe.ValidationError): exception.activate_exception()
        with patch('sr_hrms.services.schedule_exceptions.today', return_value=add_days(f.start, -1)):
            exception.activate_exception()
        self.assertFalse(effective_day(f.employee.name, f.start, frappe._dict(is_working_day=True)).is_working_day)
        validate_monthly_quota(f.employee.name, f.company.name, f.start, f.end)
        with self.assertRaises(frappe.ValidationError): exception.save()

    def test_probation_partial_joining_month_and_first_confirmed_day(self):
        f = self.f
        joined = add_days(f.start, 14)
        f.employee.db_set('current_company_joining_date', joined)
        f.employee.db_set('probation_end_date', add_days(f.start, 19))
        f.version('Carry Forward', probation_credit_enabled=1, probation_leave_type=f.leave.name,
            probation_monthly_credit=.5, confirmed_monthly_credit=1.5,
            probation_transition='Probation End Date', probation_partial_month='Prorate',
            probation_transition_month='Daily Proration')
        expected = round((6 * .5 + (getdate(f.end).day - 20) * 1.5) / getdate(f.end).day, 2)
        self.assertEqual(accrue_policy(f.leave_policy.name)['days_credited'], expected)

    def test_monthly_lapse_blocks_pending_leave(self):
        f = self.f
        f.version('Monthly Lapse')
        accrue_policy(f.leave_policy.name)
        leave = employee_gateway.get_doc(dict(doctype='Leave Application', employee=f.employee.name,
            leave_type=f.leave.name, from_date=f.start, to_date=f.start, reason='Pending')).insert()
        leave.submit_for_approval()
        with self.assertRaises(frappe.ValidationError): close_month(f.allocation.name, f.start)

    def test_manager_without_hr_role_can_only_review_assigned_leave(self):
        from sr_hrms.tests.shared.factories import create_user, create_employee
        f = self.f
        login = create_user('Employee HRO')
        masters = frappe._dict(**{key: frappe._dict(name=f.employee.get(field)) for key, field in (
            ('department','department'), ('designation','designation'), ('employment_type','employment_type'),
            ('location','work_location'), ('grade','employee_grade'))})
        manager = create_employee(f.company, masters, user_id=login.name)
        f.employee.db_set('reports_to', manager.name)
        self.working_schedule()
        f.version('Carry Forward', leave_approval_mode='Reporting Manager', ed_enabled=1,
                  ed_approval_mode='Reporting Manager')
        accrue_policy(f.leave_policy.name)
        leave = employee_gateway.get_doc(dict(doctype='Leave Application', employee=f.employee.name,
            leave_type=f.leave.name, from_date=f.start, to_date=f.start, reason='Manager workflow')).insert()
        leave.submit_for_approval()
        self.assertEqual(leave.custom_sr_policy_approver, login.name)
        with self.assertRaises(frappe.PermissionError): leave.approve()
        frappe.set_user(login.name)
        self.assertTrue(frappe.has_permission('Leave Application', 'read', doc=leave))
        self.assertIn(leave.name, [r.name for r in frappe.get_list('Leave Application',
            fields=['name', 'employee.employee_name as employee_title'])])
        self.assertFalse(frappe.has_permission('Leave Application', 'write', doc=leave))
        unrelated = leave.as_dict()
        unrelated.custom_sr_policy_approver = 'Administrator'
        self.assertFalse(frappe.has_permission('Leave Application', 'read', doc=frappe.get_doc(unrelated)))
        leave.approve()
        self.assertEqual(leave.reload().status, 'Approved')
        frappe.set_user('Administrator')
        ed = frappe.get_doc(dict(doctype='Early Departure Request', company=f.company.name,
            employee=f.employee.name, attendance_date=add_days(f.start, 1),
            requested_minutes=60, reason='Manager ED')).insert()
        ed.submit_for_approval()
        frappe.set_user(login.name)
        self.assertTrue(frappe.has_permission(ed.doctype, 'read', doc=ed))
        self.assertFalse(frappe.has_permission(ed.doctype, 'write', doc=ed))
        self.assertIn(ed.name, [r.name for r in frappe.get_list(ed.doctype,
            fields=['name', 'employee.employee_name as employee_title'])])
        ed.approve()
        self.assertEqual(ed.reload().status, 'Approved')
        frappe.set_user('Administrator')

    def test_period_closure_requires_ed_and_ot_decisions(self):
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        f = self.f
        self.working_schedule()
        f.version('Carry Forward', ed_enabled=1, ot_payroll_enabled=1, ot_allow_off_days=1)
        period = frappe.get_doc(dict(doctype='Attendance Period', company=f.company.name,
            period_name='Decision gate', from_date=f.start, to_date=f.end)).insert()
        ed = frappe.get_doc(dict(doctype='Early Departure Request', company=f.company.name,
            employee=f.employee.name, attendance_date=f.start, requested_minutes=60, reason='ED gate')).insert()
        ed.submit_for_approval()
        with self.assertRaisesRegex(frappe.ValidationError, 'Early Departure Request'):
            period._validate_ready_to_close()
        ed.reject('No longer needed')
        period._validate_ready_to_close()
        att = create_comp_off_attendance(f.employee, add_days(f.start, 1), hours=10)
        att.db_set('overtime_minutes', 60)
        with self.assertRaisesRegex(frappe.ValidationError, 'Review recorded overtime'):
            period._validate_ready_to_close()
        ot = frappe.get_doc(dict(doctype='Overtime Approval', company=f.company.name,
            employee=f.employee.name, attendance_date=add_days(f.start, 1), approved_minutes=60, reason='OT gate')).insert()
        ot.submit_for_approval()
        with self.assertRaisesRegex(frappe.ValidationError, 'Overtime Approval'):
            period._validate_ready_to_close()
        ot.reject('Not authorized')
        period._validate_ready_to_close()

    def test_department_membership_is_not_recomputed_for_historical_dates(self):
        f = self.f
        policy = f.version('Monthly Lapse', assignment_only=1)
        assignment = self.assignment(policy, 'Department')
        # The assignment's member list, not today's department, controls history.
        with patch('sr_hrms.services.policy_assignment.employee_gateway.get_value', return_value='Different Department'):
            self.assertEqual(policy_for(f.company.name, f.start, f.employee.name).name, policy.name)
        self.assertEqual(assignment.reload().members[0].employee, f.employee.name)

    def test_closed_attendance_period_blocks_ed_and_ot_actions(self):
        f = self.f
        self.working_schedule()
        f.version('Carry Forward', ed_enabled=1)
        request = frappe.get_doc(dict(doctype='Early Departure Request', company=f.company.name,
            employee=f.employee.name, attendance_date=f.start, requested_minutes=120, reason='Closed test')).insert()
        period = frappe.get_doc(dict(doctype='Attendance Period', company=f.company.name,
            period_name='Synthetic period', from_date=f.start, to_date=f.end)).insert()
        period.db_set('status', 'Closed')
        with self.assertRaises(frappe.ValidationError): request.submit_for_approval()
        self.assertEqual(request.reload().status, 'Draft')

    def test_assignment_end_date_inclusive_and_company_fallback(self):
        f = self.f
        company_policy = f.version('Carry Forward')
        policy = f.version('Monthly Lapse', assignment_only=1)
        assignment = self.assignment(policy)
        with patch('sr_hrms.services.policy_assignment.today', return_value=f.start):
            assignment.end_assignment(f.end)
        self.assertEqual(policy_for(f.company.name, f.end, f.employee.name).name, policy.name)
        self.assertEqual(policy_for(f.company.name, add_days(f.end, 1), f.employee.name).name, company_policy.name)

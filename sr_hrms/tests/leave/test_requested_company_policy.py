"""Requested company policy audited with synthetic users, groups and real payroll."""
import calendar
import json
from datetime import datetime, timedelta
from unittest.mock import patch
import frappe
from frappe.utils import getdate, add_days, add_months, get_first_day, get_last_day
from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_user, assign_company, create_employee, create_company_masters
from sr_hrms.tests.leave.test_policy_settlement import TestPolicySettlement
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.leave_accrual import accrue_policy
from sr_hrms.services.leave_settlement import close_month
from sr_hrms.services.attendance.processor import process_employee_attendance

GROUPS = ('Doctors', 'HR', 'OPD', 'Exceptional', 'Sales', 'Marketing Paid', 'Marketing Organic')
DAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


class TestRequestedCompanyPolicy(FrappeTestCase):
    def setUp(self):
        self.invite = patch('sr_hrms.services.employee_activation.invite_on_activation')
        self.invite.start(); self.addCleanup(self.invite.stop)
        self.f = TestPolicySettlement(methodName='runTest'); self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.f.leave_policy.db_set('credit_at_month_start', 1)
        self.f.leave_policy.reload()
        self.hr = create_user('HR HRO'); assign_company(self.hr, self.f.company)
        self.departments = {}; self.profiles = []; self.evidence = []
        self.festival = self.date('Wednesday', 1)
        self.national = self.date('Sunday', 2)
        self.calendar = gateway.get_doc(dict(doctype='Holiday List', company=self.f.company.name,
            holiday_list_name='Synthetic policy audit ' + frappe.generate_hash(), from_date=self.f.start,
            to_date=get_last_day(add_months(self.f.start, 3)), holidays=[
                dict(holiday_date=self.festival, description='Synthetic festival', holiday_type='Company'),
                dict(holiday_date=self.national, description='Synthetic national holiday', holiday_type='Company')])).insert()

    def tearDown(self):
        frappe.set_user('Administrator')
        print('REQUESTED_POLICY_EVIDENCE ' + json.dumps(self.evidence, default=str), flush=True)

    def date(self, weekday, occurrence=1):
        return add_days(self.f.start, (DAYS.index(weekday) - getdate(self.f.start).weekday()) % 7 + (occurrence - 1) * 7)

    def profile(self, group, lapse_scope='Current Month Credit', weekly_benefit='No benefit', automatic=False):
        frappe.set_user('Administrator')
        masters = create_company_masters(self.f.company)
        department = 'Marketing' if group.startswith('Marketing') else group
        if department not in self.departments:
            self.departments[department] = gateway.get_doc(dict(doctype='Department', company=self.f.company.name,
                department_name='QA ' + department + ' ' + frappe.generate_hash(length=5), is_group=0)).insert()
        masters.department = self.departments[department]
        user = create_user('Employee HRO')
        employee = create_employee(self.f.company, masters, user_id=user.name, first_name='QA ' + group)
        hours = 8 if group in ('OPD', 'Marketing Paid') else 9
        shifts = {}
        for h, start in [(hours, '10:00:00')] + ([(6, '11:00:00')] if group == 'Marketing Paid' else []):
            attendance = gateway.get_doc(dict(doctype='Attendance Policy', company=self.f.company.name,
                policy_name='QA ' + group + ' ' + str(h), full_day_work_percentage=0,
                minimum_hours_present=h, minimum_hours_half_day=5, duration_comparison='Exact duration',
                late_entry_grace_minutes=15, early_exit_grace_minutes=15, grace_counts_as_work=1, overtime_enabled=0)).insert()
            end_hour = int(start[:2]) + h
            shifts[h] = gateway.get_doc(dict(doctype='Shift Type', company=self.f.company.name,
                shift_name='QA ' + group + ' ' + str(h), start_time=start, end_time=f'{end_hour:02}:00:00',
                attendance_policy=attendance.name)).insert()
        rows = []
        cycles = 2 if group == 'Sales' else 1
        for week in range(1, cycles + 1):
            for day in DAYS:
                off = (day in ('Saturday', 'Sunday') if group == 'Marketing Organic' else
                       day == ('Tuesday' if week == 1 else 'Wednesday') if group == 'Sales' else
                       False if group == 'Exceptional' else day == 'Sunday')
                h = 6 if group == 'Marketing Paid' and day == 'Saturday' else hours
                rows.append(dict(cycle_week_number=week, day_of_week=day, is_working_day=int(not off),
                    expected_working_hours=h if not off else 0, shift_type=shifts[h].name if not off else None))
        schedule = gateway.get_doc(dict(doctype='Work Schedule', company=self.f.company.name,
            schedule_name='QA ' + group, cycle_length_weeks=cycles, default_shift_type=shifts[hours].name,
            holiday_list=self.calendar.name, schedule_days=rows)).insert()
        gateway.get_doc(dict(doctype='Work Schedule Assignment', employee=employee.name,
            company=self.f.company.name, work_schedule=schedule.name, from_date=self.f.start, status='Active')).insert()
        leave_policy = self.f.leave_policy
        if group == 'Exceptional':
            leave_policy = gateway.get_doc(dict(doctype='Leave Policy', company=self.f.company.name,
                policy_name='QA non-encashable', enable_monthly_accrual=1, credit_at_month_start=1,
                accrual_start_date=self.f.start, leave_policy_details=[dict(leave_type=self.f.leave.name,
                    annual_allocation=18, monthly_earned_leave=1.5, encashable=0, carry_forward=0)])).insert()
        elif group == 'Sales':
            leave_policy = gateway.get_doc(dict(doctype='Leave Policy', company=self.f.company.name,
                policy_name='QA Sales no monthly leave', enable_monthly_accrual=0,
                leave_policy_details=[dict(leave_type=self.f.leave.name, annual_allocation=0,
                    monthly_earned_leave=0, encashable=0, carry_forward=0)])).insert()
        allocation = None
        if group != 'Sales':
            allocation = gateway.get_doc(dict(doctype='Leave Allocation', employee=employee.name,
                leave_type=self.f.leave.name, leave_period=self.f.period.name, from_date=self.f.start,
                to_date=self.f.period.to_date, allocated_leaves=0)).insert()
        gateway.get_doc(dict(doctype='Leave Policy Assignment', employee=employee.name,
            leave_policy=leave_policy.name, from_date=self.f.start, status='Active')).insert()
        policy = self.f.version('Monthly Lapse' if group == 'Exceptional' else 'Monthly Encashment',
            attendance_mode='Fully automatic' if automatic else 'Existing flow', auto_short_leave=int(automatic),
            assignment_only=1, leave_policy=leave_policy.name, monthly_lapse_scope=lapse_scope,
            comp_off_benefit='No benefit', holiday_benefit='Double pay' if group == 'Sales' else 'No benefit',
            weekly_off_benefit=weekly_benefit, attendance_benefit_workflow='Automatic Approval',
            full_day_hours=hours, half_day_hours=5, weekday_premium_enabled=int(group == 'Sales'),
            premium_weekdays='Sunday', premium_overlap='Weekday Premium First' if weekly_benefit == 'Comp-off leave' else 'Highest Pay Only', premium_multiplier=2,
            premium_full_hours=9, premium_half_hours=5,
            short_leave_enabled=1, sl_leave_type=self.f.leave.name, sl_free_count=2,
            sl_threshold_minutes=90, sl_short_days=.25, sl_long_days=.5, sl_max_minutes=240,
            sl_long_counts='No', sl_insufficient_balance='Unpaid', sl_approval_mode='HR')
        assignment = frappe.get_doc(dict(doctype='HR Policy Assignment', company=self.f.company.name,
            policy=policy.name, assignment_type='Policy Group', from_date=self.f.start,
            members=[dict(employee=employee.name)])).insert()
        with patch('sr_hrms.services.policy_assignment.today', return_value=self.f.start): assignment.activate_assignment()
        profile = frappe._dict(group=group, user=user, employee=employee, schedule=schedule, shifts=shifts,
            hours=hours, policy=policy, leave_policy=leave_policy, allocation=allocation)
        self.profiles.append(profile)
        return profile

    def row(self, profile, day):
        from sr_hrms.services.attendance.processor import _schedule_day
        return _schedule_day(profile.schedule, self.f.start, getdate(day))

    def punch(self, profile, day, minutes=None, late=0):
        row = self.row(profile, day)
        h = 6 if profile.group == 'Marketing Paid' and getdate(day).weekday() == 5 else profile.hours
        shift = profile.shifts[h]
        start = datetime.combine(getdate(day), datetime.strptime(str(shift.start_time), '%H:%M:%S').time()) + timedelta(minutes=late)
        duration = h * 60 - late if minutes is None else minutes
        for kind, stamp in [('IN', start), ('OUT', start + timedelta(minutes=duration))]:
            gateway.get_doc(dict(doctype='Employee Checkin', employee=profile.employee.name,
                company=self.f.company.name, time=stamp, log_type=kind)).insert(ignore_permissions=True)
        process_employee_attendance(profile.employee.name, day)
        return frappe.get_doc('Attendance', {'employee': profile.employee.name, 'attendance_date': day})

    def test_all_department_schedules_and_holiday_benefits(self):
        dates = [self.date('Friday'), self.date('Saturday'), self.date('Sunday'), self.date('Tuesday'),
                 self.festival, self.national, self.date('Wednesday', 2)]
        for group in GROUPS:
            profile = self.profile(group)
            for day in dates:
                with self.subTest(group=group, day=str(day)):
                    row = self.punch(profile, day)
                    holiday = getdate(day) in (getdate(self.festival), getdate(self.national))
                    expected = 'Holiday HRO' if holiday else 'Present' if self.row(profile, day).is_working_day else 'Weekly Off'
                    self.assertEqual(row.attendance_status, expected)
                    benefits = frappe.get_all('Holiday Work Request', filters={'employee': profile.employee.name,
                        'work_date': day, 'status': 'Approved'}, fields=['extra_pay_amount', 'benefit_type'])
                    paid = group == 'Sales' and (holiday or getdate(day).weekday() == 6)
                    self.assertEqual(len(benefits), int(paid))
                    if paid: self.assertEqual(benefits[0].extra_pay_amount, 1000)
                    self.evidence.append(dict(case='schedule_and_benefit', group=group, day=str(day),
                        status=row.attendance_status, hours=row.working_hours, extra_pay=sum(x.extra_pay_amount for x in benefits)))

    def test_month_start_credit_encashment_lapse_and_next_month_balance(self):
        for group in GROUPS:
            if group == 'Sales': continue
            with self.subTest(group=group):
                profile = self.profile(group)
                accrue_policy(profile.leave_policy.name, as_of=self.f.start)
                self.assertEqual(profile.allocation.reload().balance_leaves, 1.5)
                settlement = frappe.get_doc('Leave Monthly Settlement', close_month(profile.allocation.name, self.f.start))
                self.assertEqual(settlement.closing, 0)
                self.assertEqual(settlement.encashed_days, 0 if group == 'Exceptional' else 1.5)
                self.assertEqual(settlement.expired_days, 1.5 if group == 'Exceptional' else 0)
                self.assertEqual(settlement.amount, 0 if group == 'Exceptional' else 1500)
                self.assertEqual(profile.allocation.reload().balance_leaves, 1.5, 'Next month credit must survive prior month closing')
                self.evidence.append(dict(case='monthly_leave', group=group, encashed=settlement.encashed_days,
                    expired=settlement.expired_days, closing=settlement.closing, next_month_balance=profile.allocation.balance_leaves))

    def test_all_balance_lapse_must_not_expire_next_month_credit(self):
        profile = self.profile('Exceptional', lapse_scope='All Remaining Balance')
        accrue_policy(profile.leave_policy.name, as_of=self.f.start)
        settlement = frappe.get_doc('Leave Monthly Settlement', close_month(profile.allocation.name, self.f.start))
        self.evidence.append(dict(case='all_balance_lapse', expired=settlement.expired_days,
            closing=settlement.closing, actual_balance=profile.allocation.reload().balance_leaves))
        self.assertEqual(settlement.expired_days, 1.5, 'Closing October must not expire November credit')
        self.assertEqual(profile.allocation.balance_leaves, 1.5)
        self.assertEqual(close_month(profile.allocation.name, self.f.start), settlement.name)
        self.assertEqual(profile.allocation.reload().balance_leaves, 1.5)
        from sr_hrms.services.leave_settlement import cancel_settlement
        cancel_settlement(settlement.name, 'Synthetic cancellation and replay verification')
        self.assertEqual(profile.allocation.reload().balance_leaves, 3)
        replacement = frappe.get_doc('Leave Monthly Settlement', close_month(profile.allocation.name, self.f.start))
        self.assertEqual(replacement.expired_days, 1.5)
        self.assertEqual(replacement.closing, 0)
        self.assertEqual(profile.allocation.reload().balance_leaves, 1.5)

    def test_shift_specific_full_half_day_and_grace_boundaries(self):
        for group in ('Doctors', 'OPD', 'Marketing Paid'):
            profile = self.profile(group)
            days = [self.date('Thursday'), self.date('Friday'), self.date('Monday'), self.date('Thursday', 2)]
            for day, minutes, expected in zip(days, [299, 300, profile.hours * 60 - 1, profile.hours * 60],
                    ['Absent', 'Half Day', 'Present', 'Present']):
                with self.subTest(group=group, minutes=minutes):
                    row = self.punch(profile, day, minutes=minutes)
                    self.assertEqual(row.attendance_status, expected)
            for occurrence, late, flag in [(2, 15, 0), (3, 16, 1)]:
                row = self.punch(profile, self.date('Friday', occurrence), late=late)
                self.assertEqual(row.late_entry, flag)
                self.assertEqual(row.attendance_status, 'Present' if late == 15 else 'Half Day')
            self.evidence.append(dict(case='thresholds', group=group, full_hours=profile.hours, half_hours=5,
                grace_minutes=15, grace_credit_enabled=True))

    def test_sales_rotational_off_benefit_is_independently_configurable(self):
        for benefit in ('No benefit', 'Double pay', 'Comp-off leave'):
            with self.subTest(benefit=benefit):
                frappe.db.savepoint('rotational_benefit')
                self.departments = {}
                profile = self.profile('Sales', weekly_benefit=benefit)
                day = self.date('Tuesday')
                attendance = self.punch(profile, day)
                self.assertEqual(attendance.attendance_status, 'Weekly Off')
                requests = frappe.get_all('Holiday Work Request', filters={'employee': profile.employee.name,
                    'work_date': day, 'status': 'Approved'}, fields=['benefit_type', 'extra_pay_amount', 'comp_off_days'])
                self.assertEqual(len(requests), 0 if benefit == 'No benefit' else 1)
                if requests:
                    self.assertEqual(requests[0].benefit_type, benefit)
                    self.assertEqual(requests[0].extra_pay_amount, 1000 if benefit == 'Double pay' else 0)
                    self.assertEqual(requests[0].comp_off_days, 1)
                self.evidence.append(dict(case='rotational_off_option', benefit=benefit, approved_requests=len(requests)))
                frappe.db.rollback(save_point='rotational_benefit')

    def test_real_users_monthly_payroll_short_leave_and_sales_premiums(self):
        self.real_monthly_payroll()

    def test_automatic_punch_shortage_flows_into_actual_monthly_payroll(self):
        self.real_monthly_payroll(automatic=True)

    def real_monthly_payroll(self, automatic=False):
        doctor, sales = self.profile('Doctors',automatic=automatic), self.profile('Sales',automatic=automatic)
        self.f.rate_patch.stop()  # This test uses real salary assignments and actual payslips.
        basic = gateway.get_doc(dict(doctype='Salary Component', company=self.f.company.name,
            component_name='QA Basic', component_type='Earning', depends_on_payment_days=1,
            affects_gross=1, affects_net_pay=1, is_basic=1, is_taxable=1)).insert()
        structure = gateway.get_doc(dict(doctype='Salary Structure', company=self.f.company.name,
            structure_name='QA salary 30000', payroll_frequency='Monthly', earnings=[dict(
                salary_component=basic.name, component_type='Earning', formula='base_salary', depends_on_payment_days=1)])).insert()
        gateway.get_doc(dict(doctype='Company Payroll Settings', company=self.f.company.name,
            proration_basis='Calendar Days', maker_checker_required=0)).insert()
        # The original leave-fixture employee also needs a roster for period processing.
        gateway.get_doc(dict(doctype='Work Schedule Assignment', employee=self.f.employee.name,
            company=self.f.company.name, work_schedule=doctor.schedule.name, from_date=self.f.start, status='Active')).insert()
        for profile in (doctor, sales, frappe._dict(employee=self.f.employee)):
            gateway.get_doc(dict(doctype='Salary Structure Assignment', employee=profile.employee.name,
                salary_structure=structure.name, base_salary=30000, from_date=self.f.start)).insert()
            gateway.get_doc(dict(doctype='Employee Payroll Profile', employee=profile.employee.name,
                effective_from=self.f.start, pf_applicable=0, tds_applicable=0)).insert()
        accrue_policy(doctor.leave_policy.name, as_of=self.f.start)
        short_dates = {getdate(self.date(d)) for d in ('Thursday', 'Friday', 'Monday')}
        for profile in (doctor, sales):
            for offset in range(calendar.monthrange(getdate(self.f.start).year, getdate(self.f.start).month)[1]):
                day = getdate(add_days(self.f.start, offset))
                holiday = day in (getdate(self.festival), getdate(self.national))
                if not self.row(profile, day).is_working_day or (holiday and profile.group != 'Sales'):
                    continue
                self.punch(profile, day, minutes=450 if day in short_dates else None)
                if day in short_dates and not automatic:
                    frappe.set_user(profile.user.name)
                    request = frappe.get_doc(dict(doctype='Short Leave Request', company=self.f.company.name,
                        employee=profile.employee.name, attendance_date=day, request_type='Early Departure',
                        from_time=f'{day} 17:30:00', to_time=f'{day} 19:00:00', reason='Employee requested short leave')).insert()
                    request.submit_for_approval()
                    with self.assertRaises(frappe.PermissionError): request.approve()
                    frappe.set_user(self.hr.name); request.approve()
                    frappe.set_user('Administrator')
            self.evidence.append(dict(case='real_employee_requests', group=profile.group, requests=3,
                user=profile.user.name, employee=profile.employee.name))
        from sr_hrms.tests.payroll.test_payroll import TestPayroll
        proxy = frappe._dict(company=self.f.company, period_start=self.f.start, period_end=self.f.end)
        try:
            entry = TestPayroll._payroll_entry(proxy)
        except frappe.ValidationError:
            for name in frappe.get_all('Attendance Processing Log', filters={'company':self.f.company.name}, pluck='name'):
                log=frappe.get_doc('Attendance Processing Log',name)
                print('PAYROLL_ATTENDANCE_ERRORS '+json.dumps([r.as_dict() for r in log.processing_errors],default=str),flush=True)
            raise
        slips = {doc.employee: doc for doc in
                 [gateway.get_doc('Salary Slip', name) for name in entry.generate_salary_slips()]}
        doctor_slip = slips[doctor.employee.name]
        self.assertAlmostEqual(doctor_slip.gross_pay, 31250, places=2)
        self.assertEqual(doctor_slip.leave_without_pay_days, 0)
        self.assertEqual(doctor_slip.paid_leave_days, .25)
        sales_slip = slips[sales.employee.name]
        total_days = calendar.monthrange(getdate(self.f.start).year, getdate(self.f.start).month)[1]
        sundays = sum(getdate(add_days(self.f.start, i)).weekday() == 6 for i in range(total_days))
        premium = (sundays + 1) * 1000  # Festival plus Sundays; national holiday overlaps a Sunday.
        expected = round(30000 * (total_days - .25) / total_days + premium, 2)
        self.assertAlmostEqual(sales_slip.gross_pay, expected, places=2)
        self.assertEqual(sales_slip.leave_without_pay_days, .25)
        self.assertEqual(sales_slip.absent_days, 0)
        entry.submit_payroll()
        doctor_slip.reload(); sales_slip.reload()
        frappe.set_user(doctor.user.name)
        doctor_slip.check_permission('read')
        with self.assertRaises(frappe.PermissionError): sales_slip.check_permission('read')
        frappe.set_user('Administrator')
        if automatic:
            with self.assertRaises(frappe.ValidationError):
                process_employee_attendance(doctor.employee.name,self.f.start)
            self.evidence.append(dict(case='automatic_shortage_payroll_lock', reprocessing_blocked=True))
        self.evidence.append(dict(case='actual_monthly_payroll', doctor_gross=doctor_slip.gross_pay,
            sales_gross=sales_slip.gross_pay, sales_expected=expected, sales_unpaid_days=sales_slip.leave_without_pay_days,
            sales_premium=premium, cross_employee_payslip_access='denied'))

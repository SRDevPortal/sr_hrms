import json

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, add_months, date_diff, get_first_day, get_last_day, today

from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


class TestPayroll(FrappeTestCase):
    def test_browser_serialized_dates_generate_and_replay_without_duplicates(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.calculate_salary_days()
        payload = json.loads(frappe.as_json(entry.reload().as_dict()))
        self.assertIsInstance(payload['start_date'], str)
        browser = frappe.get_doc(payload)
        slips = browser.generate_salary_slips()
        self.assertEqual(len(slips), 1)
        browser = frappe.get_doc(json.loads(frappe.as_json(browser.reload().as_dict())))
        self.assertEqual(browser.generate_salary_slips(), [])
        self.assertEqual(frappe.db.count('Salary Slip', {'payroll_entry':entry.name}), 1)
        browser.submit_payroll()
        browser.mark_paid_and_lock()
        self.assertEqual(browser.reload().status, 'Paid/Locked')

    def test_calculated_selection_and_date_changes_still_rejected(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.calculate_salary_days()
        for key, value in [('department', 'different-department'),
                           ('start_date', str(get_first_day(add_months(self.period_start, -1))))]:
            browser = frappe.get_doc(json.loads(frappe.as_json(entry.reload().as_dict())))
            browser.set(key, value)
            with self.assertRaises(frappe.ValidationError):
                browser.save()

    def test_monthly_period_fills_dates_and_preserves_explicit_payment_date(self):
        period = employee_gateway.get_doc(dict(doctype="Payroll Cycle", company=self.company.name,
            period_name="Monthly autofill", from_date=self.period_start, to_date=self.period_end)).insert()
        entry = employee_gateway.get_doc(dict(doctype="Payroll Entry", company=self.company.name,
            payroll_period=period.name, payment_date=today())).insert()
        self.assertEqual(str(entry.start_date), str(self.period_start))
        self.assertEqual(str(entry.end_date), str(self.period_end))
        self.assertEqual(str(entry.payment_date), today())
        self.assertEqual(str(entry.posting_date), today())

    def test_annual_period_does_not_guess_payroll_month(self):
        period = employee_gateway.get_doc(dict(doctype="Payroll Cycle", company=self.company.name,
            period_name="Annual", from_date="2025-01-01", to_date="2025-12-31")).insert()
        entry = employee_gateway.get_doc(dict(doctype="Payroll Entry", company=self.company.name,
            payroll_period=period.name))
        with self.assertRaises(frappe.ValidationError):
            entry.insert()

    def test_empty_payroll_cannot_be_generated(self):
        entry = self._payroll_entry()
        with self.assertRaisesRegex(frappe.ValidationError, "No eligible employees"):
            entry.generate_salary_slips()
        self.assertEqual(employee_gateway.get_value("Payroll Entry", entry.name, "status"), "Draft")

    def test_fixed_pf_salary_saves_without_percentage_and_reaches_payslip(self):
        employee = self._employee_with_payroll()
        assignment = employee_gateway.get_doc('Salary Structure Assignment',
            employee_gateway.get_value('Salary Structure Assignment', {'employee': employee.name}, 'name'))
        assignment.update(dict(manage_payroll_profile=1, payroll_payment_mode='Bank Transfer',
            payroll_pf_applicable=1, payroll_pf_percent=0, payroll_pf_wage_limit=0,
            payroll_pf_wage_limit_applicable=1, pf_override_method='Fixed Employee Contribution',
            pf_override_amount=1800))
        assignment.save()
        profile = employee_gateway.get_doc('Employee Payroll Profile', {'employee': employee.name, 'status': 'Active'})
        self.assertEqual(profile.pf_calculation_method, 'Fixed Amount')
        self.assertEqual(profile.pf_fixed_amount, 1800)
        self.assertEqual(profile.pf_percent, 0)
        self.assertEqual(profile.pf_wage_limit_applicable, 0)
        slip = employee_gateway.get_doc('Salary Slip', self._payroll_entry().generate_salary_slips()[0])
        self.assertEqual(slip.pf_employee_contribution, 1800)
        self.assertEqual(slip.pf_employer_contribution, 0)
        self.assertEqual(slip.net_pay, slip.gross_pay - 1800)
        pf_line = next(row for row in slip.deductions
                       if employee_gateway.get_value('Salary Component', row.salary_component, 'is_pf'))
        self.assertEqual(pf_line.monthly_amount, 1800)
        self.assertFalse(pf_line.formula)
        self.assertIn('Fixed monthly employee PF', pf_line.calculation_explanation)

    def test_fixed_pf_prorates_and_rejects_negative_amount(self):
        from sr_hrms.services.payroll import calculate_deduction_amount
        employee = self._employee_with_payroll()
        profile = employee_gateway.get_doc('Employee Payroll Profile', {'employee': employee.name, 'status': 'Active'})
        profile.update(dict(pf_calculation_method='Fixed Amount', pf_fixed_amount=1800, pf_percent=0))
        profile.save()
        slip = frappe._dict(salary_proration_factor=.5)
        self.assertEqual(calculate_deduction_amount(frappe._dict(is_pf=1), 0, None, slip, profile), 900)
        profile.pf_fixed_amount = -1
        with self.assertRaises(frappe.ValidationError):
            profile.save()
        profile.pf_fixed_amount = 1800
        profile.pf_calculation_method = 'Percentage'
        with self.assertRaises(frappe.ValidationError):
            profile.save()

    def test_manual_attendance_table_updates_payroll_days(self):
        from unittest.mock import patch
        from sr_hrms.api.manual_attendance import review_changes
        employee = self._employee_with_payroll()
        record = employee_gateway.get_doc('Attendance', employee_gateway.get_value('Attendance',
            {'employee': employee.name, 'attendance_status': 'Present'}, 'name'))
        with patch('sr_hrms.api.manual_attendance.allowed_company', return_value=self.company.name):
            result = review_changes(record.attendance_date, [dict(employee=employee.name,
                modified=str(record.modified), status='Absent', reason='HR HRO verified absence-hro')], 1)
        self.assertEqual(result['saved'], 1)
        entry = self._payroll_entry()
        slip = employee_gateway.get_doc('Salary Slip', entry.generate_salary_slips()[0])
        self.assertEqual(slip.absent_days, 1)
        self.assertLess(slip.gross_pay, 100000)

    def setUp(self):
        # These historical salary fixtures intentionally omit login/onboarding.
        # Activation and invitation behavior has its own integration suite.
        from unittest.mock import patch
        invitation = patch('sr_hrms.services.employee_activation.invite_on_activation')
        invitation.start()
        self.addCleanup(invitation.stop)
        frappe.set_user("Administrator")
        self.company = create_company("Payroll")
        self.masters = create_company_masters(self.company)
        self.period_start = get_first_day(add_months(today(), -1))
        self.period_end = get_last_day(self.period_start)
        self.policy = employee_gateway.get_doc(
            {
                "doctype": "Attendance Policy",
                "policy_name": "Payroll Attendance Policy",
                "company": self.company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        self.shift = employee_gateway.get_doc(
            {
                "doctype": "Shift Type",
                "shift_name": "Payroll General Shift",
                "company": self.company.name,
                "attendance_policy": self.policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        self.schedule = self._create_schedule({"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"})
        self.structure = self._create_structure()

    def _create_schedule(self, working_days):
        return employee_gateway.get_doc(
            {
                "doctype": "Work Schedule",
                "schedule_name": f"Payroll Schedule {frappe.generate_hash(length=5)}",
                "company": self.company.name,
                "schedule_type": "Weekly",
                "cycle_length_weeks": 1,
                "default_shift_type": self.shift.name,
                "schedule_days": [
                    {
                        "cycle_week_number": 1,
                        "day_of_week": day,
                        "is_working_day": int(day in working_days),
                        "shift_type": self.shift.name if day in working_days else None,
                        "expected_working_hours": 8 if day in working_days else 0,
                    }
                    for day in (
                        "Monday",
                        "Tuesday",
                        "Wednesday",
                        "Thursday",
                        "Friday",
                        "Saturday",
                        "Sunday",
                    )
                ],
            }
        ).insert(ignore_permissions=True)

    def _component(self, label, component_type, **values):
        data = {
            "doctype": "Salary Component",
            "company": self.company.name,
            "component_name": f"{label} {frappe.generate_hash(length=5)}",
            "component_type": component_type,
            "abbr": label[:5].upper(),
        }
        data.update(values)
        return employee_gateway.get_doc(data).insert(ignore_permissions=True)

    def _create_structure(self):
        basic = self._component("Basic", "Earning", depends_on_payment_days=1, is_basic=1)
        hra = self._component("HRA", "Earning", depends_on_payment_days=1)
        pf = self._component("PF", "Deduction", depends_on_payment_days=1, is_pf=1)
        tds = self._component("TDS", "Deduction", depends_on_payment_days=0, is_tds=1)
        return employee_gateway.get_doc(
            {
                "doctype": "Salary Structure",
                "company": self.company.name,
                "structure_name": f"Payroll Salary {frappe.generate_hash(length=5)}",
                "payroll_frequency": "Monthly",
                "earnings": [
                    {
                        "salary_component": basic.name,
                        "component_type": "Earning",
                        "formula": "base_salary * 0.5",
                    },
                    {
                        "salary_component": hra.name,
                        "component_type": "Earning",
                        "formula": "base_salary * 0.5",
                    },
                ],
                "deductions": [
                    {"salary_component": pf.name, "component_type": "Deduction", "formula": "basic * 0.12"},
                    {"salary_component": tds.name, "component_type": "Deduction", "formula": "0"},
                ],
            }
        ).insert(ignore_permissions=True)

    def _employee_with_payroll(self, **employee_values):
        tds_applicable = employee_values.pop("tds_applicable", 0)
        tds_monthly_amount = employee_values.pop("tds_monthly_amount", 0)
        employee = create_employee(self.company, self.masters, **employee_values)
        from_date = employee.current_company_joining_date or employee.original_joining_date
        employee_gateway.get_doc(
            {
                "doctype": "Work Schedule Assignment",
                "employee": employee.name,
                "work_schedule": self.schedule.name,
                "from_date": from_date,
                "status": "Active",
            }
        ).insert(ignore_permissions=True)
        employee_gateway.get_doc(
            {
                "doctype": "Salary Structure Assignment",
                "employee": employee.name,
                "salary_structure": self.structure.name,
                # This legacy fixture uses a formula PF row, without paired approved rules.
                # Opt out of the newer cost recovery defaults for this scenario only.
                "pf_cost_mode": "Use existing setup",
                "esi_cost_mode": "Use existing setup",
                "base_salary": 100000,
                "from_date": from_date,
            }
        ).insert(ignore_permissions=True)
        employee_gateway.get_doc(
            {
                "doctype": "Employee Payroll Profile",
                # This helper owns a synthetic company; don't inherit a prior
                # suite's site/company defaults when composing nested fixtures.
                "company": self.company.name,
                "employee": employee.name,
                "effective_from": from_date,
                "pf_applicable": 1,
                "pf_percent": 12,
                "pf_wage_limit_applicable": 1,
                "pf_wage_limit": 15000,
                "tds_applicable": tds_applicable,
                "tds_monthly_amount": tds_monthly_amount,
            }
        ).insert(ignore_permissions=True)
        self._mark_present(employee, from_date)
        return employee

    def _mark_present(self, employee, from_date=None):
        from_date = from_date or self.period_start
        working_days = {
            row.day_of_week
            for row in self.schedule.schedule_days
            if row.cycle_week_number == 1 and row.is_working_day
        }
        current = max(frappe.utils.getdate(from_date), frappe.utils.getdate(self.period_start))
        end = frappe.utils.getdate(self.period_end)
        while current <= end:
            if current.strftime("%A") in working_days:
                employee_gateway.get_doc(
                    {
                        "doctype": "Attendance",
                        "employee": employee.name,
                        "attendance_date": current,
                        "attendance_status": "Present",
                        "source": "Manual",
                        "processing_status": "Processed",
                    }
                ).insert(ignore_permissions=True)
            current = add_days(current, 1)

    def _payroll_entry(self):
        attendance_period = employee_gateway.get_doc(
            {
                "doctype": "Attendance Period",
                "company": self.company.name,
                "period_name": f"Payroll Attendance {frappe.generate_hash(length=5)}",
                "from_date": self.period_start,
                "to_date": self.period_end,
            }
        ).insert(ignore_permissions=True)
        employee_gateway.get_doc(
            {
                "doctype": "Attendance Processing Log",
                "company": self.company.name,
                "from_date": self.period_start,
                "to_date": self.period_end,
                "trigger_type": "Manual",
                "status": "Completed",
                "started_on": frappe.utils.now_datetime(),
                "completed_on": frappe.utils.now_datetime(),
            }
        ).insert(ignore_permissions=True)
        from sr_hrms.tests.shared.factories import close_attendance_period
        close_attendance_period(attendance_period)
        period = employee_gateway.get_doc(
            {
                "doctype": "Payroll Cycle",
                "company": self.company.name,
                "period_name": f"Payroll Cycle {frappe.generate_hash(length=5)}",
                "from_date": add_months(self.period_start, -1),
                "to_date": add_months(self.period_end, 1),
            }
        ).insert(ignore_permissions=True)
        return employee_gateway.get_doc(
            {
                "doctype": "Payroll Entry",
                "company": self.company.name,
                "payroll_period": period.name,
                "start_date": self.period_start,
                "end_date": self.period_end,
                "payment_date": today(),
            }
        ).insert(ignore_permissions=True)

    def test_regular_payroll_requires_full_month(self):
        for start, end in ((add_days(self.period_start, 1), self.period_end),
                           (self.period_start, add_days(self.period_end, -1)),
                           (self.period_start, add_months(self.period_end, 1))):
            with self.subTest(start=start, end=end):
                with self.assertRaisesRegex(frappe.ValidationError, "complete calendar month"):
                    employee_gateway.get_doc({"doctype": "Payroll Entry", "company": self.company.name,
                                    "payroll_type": "Regular", "start_date": start,
                                    "end_date": end}).insert(ignore_permissions=True)

    def test_legacy_partial_payroll_blocks_overlapping_month(self):
        entry = self._payroll_entry()
        # Simulate a legacy record saved before full-month validation existed.
        frappe.db.set_value("Payroll Entry", entry.name, {
            "start_date": add_days(self.period_start, 4),
            "end_date": add_days(self.period_start, 9),
        })
        with self.assertRaisesRegex(frappe.ValidationError, "already exists"):
            employee_gateway.get_doc({"doctype": "Payroll Entry", "company": self.company.name,
                            "payroll_type": "Regular", "start_date": self.period_start,
                            "end_date": self.period_end}).insert(ignore_permissions=True)

    def test_missing_salary_setup_blocks_instead_of_skipping_employee(self):
        self._employee_with_payroll()
        missing = self._employee_with_payroll()
        entry = self._payroll_entry()
        assignment = employee_gateway.get_value("Salary Structure Assignment", {"employee": missing.name}, "name")
        frappe.db.set_value("Salary Structure Assignment", assignment, "status", "Retired")
        with self.assertRaisesRegex(frappe.ValidationError, missing.name):
            entry.calculate_salary_days()
        self.assertEqual(employee_gateway.get_value("Payroll Entry", entry.name, "status"), "Draft")

    def test_missing_expired_or_partial_profile_blocks_payroll(self):
        employee = self._employee_with_payroll()
        profile = employee_gateway.get_value("Employee Payroll Profile", {"employee": employee.name}, "name")
        entry = self._payroll_entry()
        for values in ({"status": "Inactive"},
                       {"status": "Active", "effective_to": add_days(self.period_start, -1)},
                       {"effective_to": add_days(self.period_start, 9)}):
            frappe.db.set_value("Employee Payroll Profile", profile, values)
            with self.assertRaisesRegex(frappe.ValidationError, "Payroll Profile"):
                entry.calculate_salary_days()
        frappe.db.set_value("Employee Payroll Profile", profile, "effective_to", None)
        self.assertEqual(entry.calculate_salary_days(), [employee.name])

    def test_mid_period_profiles_block_and_explicit_zero_profile_is_valid(self):
        from sr_hrms.services.payroll import get_active_payroll_profile
        employee = self._employee_with_payroll()
        profile = employee_gateway.get_doc("Employee Payroll Profile",
                                {"employee": employee.name})
        profile.effective_to = add_days(self.period_start, 9)
        profile.save()
        second = employee_gateway.get_doc({"doctype": "Employee Payroll Profile", "employee": employee.name,
                                 "effective_from": add_days(self.period_start, 10),
                                 "pf_applicable": 0, "tds_applicable": 0}).insert()
        with self.assertRaisesRegex(frappe.ValidationError, "mid-period"):
            get_active_payroll_profile(employee.name, self.company.name, self.period_start, self.period_end)
        result = get_active_payroll_profile(employee.name, self.company.name,
                                           second.effective_from, self.period_end)
        self.assertEqual(result.name, second.name)
        self.assertEqual(result.pf_applicable, 0)

    def test_readiness_accepts_approved_and_rejects_foreign_company_setup(self):
        from sr_hrms.sr_hrms.report.payroll_readiness_hro.payroll_readiness_hro import execute
        employee = self._employee_with_payroll()
        assignment = employee_gateway.get_value("Salary Structure Assignment", {"employee": employee.name}, "name")
        profile = employee_gateway.get_value("Employee Payroll Profile", {"employee": employee.name}, "name")
        frappe.db.set_value("Salary Structure Assignment", assignment, "status", "Approved")
        filters = {"company": self.company.name, "as_on_date": self.period_end, "show": "All Employees"}
        _, rows = execute(filters)
        self.assertEqual(next(row for row in rows if row.employee == employee.name).status, "Ready")
        foreign = create_company("Foreign Readiness")
        # Legacy foreign-company history fixture; normal validation prevents mismatched links.
        frappe.db.set_value("Salary Structure Assignment", assignment, "company", foreign.name)
        frappe.db.set_value("Employee Payroll Profile", profile, "company", foreign.name)
        _, rows = execute(filters)
        row = next(row for row in rows if row.employee == employee.name)
        self.assertFalse(row.has_salary_structure)
        self.assertFalse(row.has_payroll_profile)

    def test_replacement_payroll_can_generate_new_slips(self):
        from sr_hrms.api.payroll import create_replacement

        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.generate_salary_slips()
        entry.submit_payroll()
        entry.cancel_payroll()
        frappe.set_user("Guest")
        try:
            with self.assertRaises(frappe.PermissionError):
                create_replacement(entry.name)
        finally:
            frappe.set_user("Administrator")
        replacement = employee_gateway.get_doc("Payroll Entry", create_replacement(entry.name))
        self.assertEqual(replacement.status, "Draft")
        self.assertEqual(len(replacement.generate_salary_slips()), 1)
        with self.assertRaises(frappe.ValidationError):
            create_replacement(entry.name)

    def test_off_cycle_does_not_silently_pay_regular_salary_again(self):
        employee = self._employee_with_payroll()
        entry = self._payroll_entry()
        off_cycle = employee_gateway.get_doc({"doctype": "Payroll Entry", "company": self.company.name,
                                    "employee": employee.name, "payroll_type": "Off-cycle",
                                    "start_date": entry.start_date, "end_date": entry.end_date,
                                    "payment_date": today()}).insert()
        with self.assertRaises(frappe.ValidationError):
            off_cycle.generate_salary_slips()
        self.assertFalse(employee_gateway.exists("Salary Slip", {"payroll_entry": off_cycle.name}))

    def test_manager_can_withdraw_draft_slips(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.generate_salary_slips()
        manager = create_user("HR HRO")
        assign_company(manager, self.company)
        frappe.set_user(manager.name)
        try:
            entry.withdraw_for_recalculation("Correct salary inputs")
            self.assertEqual(entry.status, "Calculated")
            self.assertFalse(employee_gateway.exists("Salary Slip", {"payroll_entry": entry.name}))
        finally:
            frappe.set_user("Administrator")

    def test_slip_cannot_submit_before_required_payroll_approval(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        from unittest.mock import patch
        with patch("sr_hrms.services.transaction_rules.salary_slip.company_payroll_settings",
                   return_value=frappe._dict(maker_checker_required=True)):
            with self.assertRaises(frappe.ValidationError):
                employee_gateway.get_doc("Salary Slip", slips[0]).submit_slip()

    def test_monthly_payroll_generates_salary_slip_after_month_end(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.calculate_salary_days()
        entry.reload()
        self.assertEqual(entry.status, "Calculated")
        self.assertEqual(entry.total_employees, 1)
        slips = entry.generate_salary_slips()
        entry.reload()
        self.assertEqual(len(slips), 1)
        self.assertEqual(entry.status, "Generated")
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        self.assertEqual(slip.currency, "INR")
        from frappe.model.meta import get_field_currency
        self.assertEqual(get_field_currency(slip.meta.get_field("net_pay"), slip), "INR")
        self.assertEqual(get_field_currency(slip.earnings[0].meta.get_field("amount"), slip.earnings[0]), "INR")
        entry.submit_payroll()
        self.assertEqual(employee_gateway.get_value("Salary Slip", slips[0], "status"), "Submitted")

        # Migration fills old slips without changing finalized payroll values.
        from sr_hrms.install import backfill_salary_slip_currency
        frappe.db.set_value("Salary Slip", slip.name, "currency", None, update_modified=False)
        backfill_salary_slip_currency()
        backfill_salary_slip_currency()
        slip.reload()
        self.assertEqual(slip.currency, "INR")
        self.assertEqual(slip.status, "Submitted")

    def test_employee_leave_to_hr_approval_payroll_and_employee_payslip(self):
        from sr_hrms.services.attendance.processor import run_attendance_processing

        employee_user = create_user("Employee HRO")
        manager = create_user("HR HRO")
        hr_user = create_user("HR User HRO")
        assign_company(manager, self.company)
        assign_company(hr_user, self.company)
        employee = self._employee_with_payroll(user_id=employee_user.name)
        leave_day = frappe.utils.getdate(self.period_start)
        while leave_day.weekday() > 4:
            leave_day = add_days(leave_day, 1)
        # Native Attendance is submitted. Leave approval must reprocess the
        # existing record rather than deleting a submitted attendance fixture.
        leave_type = employee_gateway.get_doc({
            "doctype": "Leave Type", "company": self.company.name,
            "leave_type_name": "Workflow unpaid leave", "is_leave_without_pay": 1,
        }).insert(ignore_permissions=True)
        employee_gateway.get_doc({
            "doctype": "Leave Period", "company": self.company.name,
            "period_name": "Workflow leave period", "from_date": self.period_start,
            "to_date": self.period_end,
        }).insert(ignore_permissions=True)
        employee_gateway.get_doc({
            "doctype": "Company Payroll Settings", "company": self.company.name,
            "maker_checker_required": 1, "configurable_engine_enabled": 0,
        }).insert(ignore_permissions=True)

        frappe.set_user(employee_user.name)
        request = employee_gateway.get_doc({
            "doctype": "Leave Application", "employee": employee.name,
            "leave_type": leave_type.name, "from_date": leave_day, "to_date": leave_day,
            "reason": "End-to-end role workflow",
        }).insert()
        request.submit_for_approval()
        self.assertEqual(request.status, "Pending Approval")
        with self.assertRaises(frappe.PermissionError):
            request.approve()
        frappe.set_user(hr_user.name)
        with self.assertRaises(frappe.PermissionError):
            request.approve()
        frappe.set_user(manager.name)
        request = employee_gateway.get_doc("Leave Application", request.name)
        request.approve()
        log = run_attendance_processing(self.company.name, leave_day, leave_day, employee=employee.name)
        self.assertEqual(employee_gateway.get_value("Attendance Processing Log", log, "failed_count"), 0)

        frappe.set_user("Administrator")
        entry = self._payroll_entry()
        frappe.set_user(hr_user.name)
        with self.assertRaises(frappe.PermissionError):
            entry.generate_salary_slips()
        frappe.set_user(manager.name)
        slips = entry.generate_salary_slips()
        self.assertEqual(len(slips), 1)
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        self.assertEqual(slip.leave_without_pay_days, 1)
        self.assertEqual(slip.payable_days, date_diff(self.period_end, self.period_start))
        self.assertLess(slip.gross_pay, 100000)
        frappe.set_user(employee_user.name)
        self.assertFalse(employee_gateway.has_permission("Salary Slip", "read", slip))
        frappe.set_user(manager.name)
        entry.mark_reviewed("Checked unpaid leave and salary proration.")
        entry.approve_payroll()
        entry.submit_payroll()
        entry.mark_paid_and_lock()
        self.assertEqual(entry.status, "Paid/Locked")
        with self.assertRaises(frappe.ValidationError):
            entry.reverse_payroll("Must not reverse paid payroll")
        frappe.set_user(employee_user.name)
        slip.reload()
        self.assertTrue(employee_gateway.has_permission("Salary Slip", "read", slip))
        self.assertFalse(employee_gateway.has_permission("Salary Slip", "write", slip))
        self.assertEqual(employee_gateway.get_list("Salary Slip", pluck="name"), slips)
        frappe.set_user("Administrator")

    def test_employee_list_hides_draft_and_cancelled_slips(self):
        employee_user = create_user("Employee HRO")
        self._employee_with_payroll(user_id=employee_user.name)
        accounts_user = create_user("HR HRO")
        assign_company(accounts_user, self.company)
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()

        frappe.set_user(employee_user.name)
        self.assertEqual(employee_gateway.get_list("Salary Slip", pluck="name"), [])
        frappe.set_user(accounts_user.name)
        self.assertEqual(employee_gateway.get_list("Salary Slip", pluck="name"), slips)
        frappe.set_user("Administrator")
        entry.submit_payroll()
        frappe.set_user(employee_user.name)
        self.assertEqual(employee_gateway.get_list("Salary Slip", pluck="name"), slips)

        frappe.set_user("Administrator")
        entry.reverse_payroll("Regression: hide reversed payslips from self-service")
        frappe.set_user(employee_user.name)
        self.assertEqual(employee_gateway.get_list("Salary Slip", pluck="name"), [])
        frappe.set_user(accounts_user.name)
        self.assertEqual(employee_gateway.get_list("Salary Slip", pluck="name"), slips)
        frappe.set_user("Administrator")

    def test_submitted_payroll_cancellation_cascades_to_slips(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        entry.submit_payroll()
        entry.cancel_payroll()

        self.assertEqual(entry.status, "Cancelled")
        self.assertEqual(employee_gateway.get_value("Salary Slip", slips[0], "status"), "Cancelled")

    def test_employee_can_select_only_references_printed_on_own_submitted_slip(self):
        employee_user = create_user("Employee HRO")
        self._employee_with_payroll(user_id=employee_user.name)
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        entry.submit_payroll()
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        referenced_component = employee_gateway.get_doc("Salary Component", slip.earnings[0].salary_component)

        other_structure = self._create_structure()
        other_component = employee_gateway.get_doc("Salary Component", other_structure.earnings[0].salary_component)
        other_department = employee_gateway.get_doc(
            {
                "doctype": "Department",
                "department_name": f"Other Payroll {frappe.generate_hash(length=5)}",
                "company": self.company.name,
            }
        ).insert(ignore_permissions=True)

        frappe.clear_cache(user=employee_user.name)
        frappe.set_user(employee_user.name)

        self.assertTrue(employee_gateway.has_permission("Salary Slip", "read", slip, user=employee_user.name))
        self.assertTrue(
            employee_gateway.has_permission("Salary Structure", "select", self.structure, user=employee_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Salary Structure", "read", self.structure, user=employee_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Salary Structure", "select", other_structure, user=employee_user.name)
        )
        self.assertTrue(
            employee_gateway.has_permission("Salary Component", "select", referenced_component, user=employee_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Salary Component", "select", other_component, user=employee_user.name)
        )
        self.assertTrue(
            employee_gateway.has_permission("Department", "select", self.masters.department, user=employee_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Department", "select", other_department, user=employee_user.name)
        )

    def test_calculation_requires_closed_attendance_period(self):
        self._employee_with_payroll()
        payroll_period = employee_gateway.get_doc(
            {
                "doctype": "Payroll Cycle",
                "company": self.company.name,
                "period_name": f"Unclosed Attendance {frappe.generate_hash(length=5)}",
                "from_date": add_months(self.period_start, -1),
                "to_date": add_months(self.period_end, 1),
            }
        ).insert(ignore_permissions=True)
        entry = employee_gateway.get_doc(
            {
                "doctype": "Payroll Entry",
                "company": self.company.name,
                "payroll_period": payroll_period.name,
                "start_date": self.period_start,
                "end_date": self.period_end,
                "payment_date": today(),
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            entry.calculate_salary_days()

    def test_current_month_payroll_is_blocked(self):
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc(
                {
                    "doctype": "Payroll Entry",
                    "company": self.company.name,
                    "start_date": get_first_day(today()),
                    "end_date": get_last_day(today()),
                    "payment_date": today(),
                }
            ).insert(ignore_permissions=True)

    def test_mid_month_joining_prorates_salary_and_pf(self):
        joining_date = add_days(self.period_start, 14)
        self._employee_with_payroll(
            original_joining_date=joining_date,
            current_company_joining_date=joining_date,
        )
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        # The stored display factor is rounded; calculate the expectation from
        # the actual employment dates to check money at full precision.
        expected_factor = (date_diff(self.period_end, joining_date) + 1) / (date_diff(self.period_end, self.period_start) + 1)
        self.assertLess(slip.gross_pay, 100000)
        self.assertAlmostEqual(slip.gross_pay, 100000 * expected_factor, places=0)
        # Company Rule is 12% of Basic + HRA, without the legacy profile's cap.
        # This fixture has Basic 100000 and no HRA component.
        self.assertAlmostEqual(slip.pf_wages, 100000 * expected_factor, places=0)
        self.assertAlmostEqual(slip.pf_employee_contribution, slip.pf_wages * 0.12, places=0)
        self.assertEqual(slip.pf_employer_contribution, 0)

    def test_tds_is_employee_specific(self):
        self._employee_with_payroll(tds_applicable=1, tds_monthly_amount=5000)
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        self.assertEqual(slip.tds_applicable, 1)
        self.assertEqual(slip.tds_amount, 5000)
        self.assertGreater(slip.total_deduction, slip.pf_employee_contribution)

    def test_configurable_rules_generate_explained_salary_slip(self):
        self._employee_with_payroll()
        employee_gateway.get_doc(
            {
                "doctype": "Company Payroll Settings",
                "company": self.company.name,
                "maker_checker_required": 1,
                "configurable_engine_enabled": 1,
            }
        ).insert(ignore_permissions=True)
        formulas = {}
        for row in self.structure.earnings:
            component = employee_gateway.get_doc("Salary Component", row.salary_component)
            formulas[component.name] = "monthly_gross * 0.5"
            row.rule_mode = "Approved Payroll Rule"
            row.formula = None
        for row in self.structure.deductions:
            component = employee_gateway.get_doc("Salary Component", row.salary_component)
            row.rule_mode = "Approved Payroll Rule"
            row.formula = None
            formulas[component.name] = "basic * configurable_rate / 100" if component.is_pf else "0"
        self.structure.save(ignore_permissions=True)

        for component_name, formula in formulas.items():
            component = employee_gateway.get_doc("Salary Component", component_name)
            rule = employee_gateway.get_doc(
                {
                    "doctype": "Payroll Rule",
                    "rule_name": f"Configurable {component.component_name}",
                    "company": self.company.name,
                    "salary_component": component.name,
                    "category": "Employee Deduction"
                    if component.type == "Deduction"
                    else "Earning",
                    "effective_from": self.period_start,
                    "calculation_method": "Formula",
                    "formula": formula,
                    "proration_method": "Attendance" if component.depends_on_payment_days else "None",
                    "affects_gross": int(component.type == "Earning"),
                    "affects_net_pay": int(component.type == "Deduction"),
                    "affects_ctc": int(component.type == "Earning"),
                    "affects_taxable_income": int(component.type == "Earning"),
                    "change_reason": "Test configurable payroll",
                    "parameters": (
                        [{"parameter_name": "configurable_rate", "value": 10}] if component.is_pf else []
                    ),
                }
            ).insert(ignore_permissions=True)
            rule.activate()

        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        pf_line = next(row for row in slip.deductions if row.component_name.startswith("PF"))
        self.assertEqual(pf_line.amount, 5000)
        self.assertNotEqual(pf_line.amount, 15000 * 0.12)
        self.assertIn("configurable_rate", pf_line.rule_snapshot)
        self.assertIn("result", pf_line.calculation_explanation)
        self.assertTrue(json.loads(slip.calculation_snapshot)["rules"])
        with self.assertRaises(frappe.ValidationError):
            entry.submit_payroll()
        entry.mark_reviewed("Totals reconciled in test.")
        entry.approve_payroll()
        entry.submit_payroll()
        entry.mark_paid_and_lock()
        self.assertEqual(entry.status, "Paid/Locked")

        self.assertEqual(employee_gateway.get_value("Salary Slip", slip.name, "status"), "Submitted")

    def test_template_edit_does_not_relax_shared_salary_detail_permissions(self):
        original = frappe.get_meta('Salary Detail').get_field('formula').allow_on_submit
        self.structure.earnings[0].formula = 'base_salary * 0.4'
        self.structure.save(ignore_permissions=True)
        self.assertEqual(self.structure.docstatus, 1)
        self.assertEqual(frappe.get_meta('Salary Detail').get_field('formula').allow_on_submit, original)
        self.structure.reload()
        self.assertEqual(self.structure.earnings[0].formula, 'base_salary * 0.4')

    def test_direct_native_cancel_cannot_skip_application_workflow(self):
        employee = self._employee_with_payroll()
        attendance = employee_gateway.get_doc('Attendance', employee_gateway.get_value(
            'Attendance', {'employee': employee.name}, 'name'))
        with self.assertRaisesRegex(frappe.ValidationError, 'application workflow'):
            attendance.cancel()
        self.assertEqual(frappe.db.get_value('Attendance', attendance.name, 'docstatus'), 1)

    def test_comp_off_earns_credit_without_extra_pay(self):
        employee = self._employee_with_payroll()
        weekly_off = self._first_weekly_off()
        # An approved request must be backed by actual eligible off-day work.
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        create_comp_off_attendance(employee, weekly_off)
        request = employee_gateway.get_doc(
            {
                "doctype": "Holiday Work Request",
                "employee": employee.name,
                "work_date": weekly_off,
                "comp_off_days": 1,
                "reason": "Worked on weekly off.",
            }
        ).insert(ignore_permissions=True)
        request.submit_for_approval()
        request.approve()
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        slip = employee_gateway.get_doc("Salary Slip", slips[0])
        self.assertEqual(slip.comp_off_earned, 1)
        self.assertEqual(slip.approved_weekly_off_holiday_work_days, 0)
        self.assertEqual(slip.gross_pay, 100000)

    def test_double_pay_flows_into_salary_once_and_blocks_cancellation(self):
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        from sr_hrms.services.holiday_benefits import extra_pay
        employee = self._employee_with_payroll()
        weekly_off = self._first_weekly_off()
        frappe.db.set_value("Company", self.company.name, "off_day_work_benefit", "Double pay")
        create_comp_off_attendance(employee, weekly_off)
        request = employee_gateway.get_doc({"doctype": "Holiday Work Request", "employee": employee.name,
            "work_date": weekly_off, "comp_off_days": 1, "reason": "Worked on weekly off"}).insert(ignore_permissions=True)
        request.submit_for_approval()
        request.approve()
        entry = self._payroll_entry()
        slip = employee_gateway.get_doc("Salary Slip", entry.generate_salary_slips()[0])
        self.assertEqual(slip.gross_pay, 100000 + extra_pay(100000, weekly_off, 1))
        self.assertEqual(slip.comp_off_earned, 0)
        self.assertEqual(len([r for r in slip.earnings if r.holiday_work_request == request.name]), 1)
        original = slip.gross_pay
        slip.save(ignore_permissions=True)
        self.assertEqual(slip.gross_pay, original)
        with self.assertRaises(frappe.ValidationError):
            request.cancel_request("Already in draft payroll")

    def _first_weekly_off(self):
        working_days = {
            row.day_of_week
            for row in self.schedule.schedule_days
            if row.cycle_week_number == 1 and row.is_working_day
        }
        current = frappe.utils.getdate(self.period_start)
        while current <= frappe.utils.getdate(self.period_end):
            if current.strftime("%A") not in working_days:
                return current
            current = add_days(current, 1)
        return self.period_start

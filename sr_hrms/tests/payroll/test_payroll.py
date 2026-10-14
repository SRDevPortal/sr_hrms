import json

import frappe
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
    def test_fixed_pf_salary_saves_without_percentage_and_reaches_payslip(self):
        employee = self._employee_with_payroll()
        assignment = frappe.get_doc('Salary Structure Assignment HRO',
            frappe.db.get_value('Salary Structure Assignment HRO', {'employee': employee.name}, 'name'))
        assignment.update(dict(manage_payroll_profile=1, payroll_payment_mode='Bank Transfer',
            payroll_pf_applicable=1, payroll_pf_percent=0, payroll_pf_wage_limit=0,
            payroll_pf_wage_limit_applicable=1, pf_override_method='Fixed Employee Contribution',
            pf_override_amount=1800))
        assignment.save()
        profile = frappe.get_doc('Employee Payroll Profile HRO', {'employee': employee.name, 'status': 'Active'})
        self.assertEqual(profile.pf_calculation_method, 'Fixed Amount')
        self.assertEqual(profile.pf_fixed_amount, 1800)
        self.assertEqual(profile.pf_percent, 0)
        self.assertEqual(profile.pf_wage_limit_applicable, 0)
        slip = frappe.get_doc('Salary Slip HRO', self._payroll_entry().generate_salary_slips()[0])
        self.assertEqual(slip.pf_employee_contribution, 1800)
        self.assertEqual(slip.pf_employer_contribution, 0)
        self.assertEqual(slip.net_pay, slip.gross_pay - 1800)
        pf_line = next(row for row in slip.deductions
                       if frappe.db.get_value('Salary Component HRO', row.salary_component, 'is_pf'))
        self.assertEqual(pf_line.monthly_amount, 1800)
        self.assertFalse(pf_line.formula)
        self.assertIn('Fixed monthly employee PF', pf_line.calculation_explanation)

    def test_fixed_pf_prorates_and_rejects_negative_amount(self):
        from sr_hrms.services.payroll import calculate_deduction_amount
        employee = self._employee_with_payroll()
        profile = frappe.get_doc('Employee Payroll Profile HRO', {'employee': employee.name, 'status': 'Active'})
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
        record = frappe.get_doc('Attendance HRO', frappe.db.get_value('Attendance HRO',
            {'employee': employee.name, 'attendance_status': 'Present'}, 'name'))
        with patch('sr_hrms.api.manual_attendance.allowed_company', return_value=self.company.name):
            result = review_changes(record.attendance_date, [dict(employee=employee.name,
                modified=str(record.modified), status='Absent', reason='HR HRO verified absence-hro')], 1)
        self.assertEqual(result['saved'], 1)
        entry = self._payroll_entry()
        slip = frappe.get_doc('Salary Slip HRO', entry.generate_salary_slips()[0])
        self.assertEqual(slip.absent_days, 1)
        self.assertLess(slip.gross_pay, 100000)

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Payroll")
        self.masters = create_company_masters(self.company)
        self.period_start = get_first_day(add_months(today(), -1))
        self.period_end = get_last_day(self.period_start)
        self.policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy HRO",
                "policy_name": "Payroll Attendance Policy HRO",
                "company": self.company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        self.shift = frappe.get_doc(
            {
                "doctype": "Shift Type HRO",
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
        return frappe.get_doc(
            {
                "doctype": "Work Schedule HRO",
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
            "doctype": "Salary Component HRO",
            "company": self.company.name,
            "component_name": f"{label} {frappe.generate_hash(length=5)}",
            "component_type": component_type,
            "abbr": label[:5].upper(),
        }
        data.update(values)
        return frappe.get_doc(data).insert(ignore_permissions=True)

    def _create_structure(self):
        basic = self._component("Basic", "Earning", depends_on_payment_days=1, is_basic=1)
        hra = self._component("HRA", "Earning", depends_on_payment_days=1)
        pf = self._component("PF", "Deduction", depends_on_payment_days=1, is_pf=1)
        tds = self._component("TDS", "Deduction", depends_on_payment_days=0, is_tds=1)
        return frappe.get_doc(
            {
                "doctype": "Salary Structure HRO",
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
        frappe.get_doc(
            {
                "doctype": "Work Schedule Assignment HRO",
                "employee": employee.name,
                "work_schedule": self.schedule.name,
                "from_date": from_date,
                "status": "Active",
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Salary Structure Assignment HRO",
                "employee": employee.name,
                "salary_structure": self.structure.name,
                "base_salary": 100000,
                "from_date": from_date,
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Employee Payroll Profile HRO",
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
                frappe.get_doc(
                    {
                        "doctype": "Attendance HRO",
                        "employee": employee.name,
                        "attendance_date": current,
                        "attendance_status": "Present",
                        "source": "Manual",
                        "processing_status": "Processed",
                    }
                ).insert(ignore_permissions=True)
            current = add_days(current, 1)

    def _payroll_entry(self):
        attendance_period = frappe.get_doc(
            {
                "doctype": "Attendance Period HRO",
                "company": self.company.name,
                "period_name": f"Payroll Attendance HRO {frappe.generate_hash(length=5)}",
                "from_date": self.period_start,
                "to_date": self.period_end,
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Attendance Processing Log HRO",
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
        period = frappe.get_doc(
            {
                "doctype": "Payroll Period HRO",
                "company": self.company.name,
                "period_name": f"Payroll Period HRO {frappe.generate_hash(length=5)}",
                "from_date": add_months(self.period_start, -1),
                "to_date": add_months(self.period_end, 1),
            }
        ).insert(ignore_permissions=True)
        return frappe.get_doc(
            {
                "doctype": "Payroll Entry HRO",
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
                    frappe.get_doc({"doctype": "Payroll Entry HRO", "company": self.company.name,
                                    "payroll_type": "Regular", "start_date": start,
                                    "end_date": end}).insert(ignore_permissions=True)

    def test_legacy_partial_payroll_blocks_overlapping_month(self):
        entry = self._payroll_entry()
        # Simulate a legacy record saved before full-month validation existed.
        frappe.db.set_value("Payroll Entry HRO", entry.name, {
            "start_date": add_days(self.period_start, 4),
            "end_date": add_days(self.period_start, 9),
        })
        with self.assertRaisesRegex(frappe.ValidationError, "already exists"):
            frappe.get_doc({"doctype": "Payroll Entry HRO", "company": self.company.name,
                            "payroll_type": "Regular", "start_date": self.period_start,
                            "end_date": self.period_end}).insert(ignore_permissions=True)

    def test_missing_salary_setup_blocks_instead_of_skipping_employee(self):
        self._employee_with_payroll()
        missing = self._employee_with_payroll()
        entry = self._payroll_entry()
        assignment = frappe.db.get_value("Salary Structure Assignment HRO", {"employee": missing.name}, "name")
        frappe.db.set_value("Salary Structure Assignment HRO", assignment, "status", "Retired")
        with self.assertRaisesRegex(frappe.ValidationError, missing.name):
            entry.calculate_salary_days()
        self.assertEqual(frappe.db.get_value("Payroll Entry HRO", entry.name, "status"), "Draft")

    def test_missing_expired_or_partial_profile_blocks_payroll(self):
        employee = self._employee_with_payroll()
        profile = frappe.db.get_value("Employee Payroll Profile HRO", {"employee": employee.name}, "name")
        entry = self._payroll_entry()
        for values in ({"status": "Inactive"},
                       {"status": "Active", "effective_to": add_days(self.period_start, -1)},
                       {"effective_to": add_days(self.period_start, 9)}):
            frappe.db.set_value("Employee Payroll Profile HRO", profile, values)
            with self.assertRaisesRegex(frappe.ValidationError, "Payroll Profile"):
                entry.calculate_salary_days()
        frappe.db.set_value("Employee Payroll Profile HRO", profile, "effective_to", None)
        self.assertEqual(entry.calculate_salary_days(), [employee.name])

    def test_mid_period_profiles_block_and_explicit_zero_profile_is_valid(self):
        from sr_hrms.services.payroll import get_active_payroll_profile
        employee = self._employee_with_payroll()
        profile = frappe.get_doc("Employee Payroll Profile HRO",
                                {"employee": employee.name})
        profile.effective_to = add_days(self.period_start, 9)
        profile.save()
        second = frappe.get_doc({"doctype": "Employee Payroll Profile HRO", "employee": employee.name,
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
        assignment = frappe.db.get_value("Salary Structure Assignment HRO", {"employee": employee.name}, "name")
        profile = frappe.db.get_value("Employee Payroll Profile HRO", {"employee": employee.name}, "name")
        frappe.db.set_value("Salary Structure Assignment HRO", assignment, "status", "Approved")
        filters = {"company": self.company.name, "as_on_date": self.period_end, "show": "All Employees"}
        _, rows = execute(filters)
        self.assertEqual(next(row for row in rows if row.employee == employee.name).status, "Ready")
        foreign = create_company("Foreign Readiness")
        # Legacy foreign-company history fixture; normal validation prevents mismatched links.
        frappe.db.set_value("Salary Structure Assignment HRO", assignment, "company", foreign.name)
        frappe.db.set_value("Employee Payroll Profile HRO", profile, "company", foreign.name)
        _, rows = execute(filters)
        row = next(row for row in rows if row.employee == employee.name)
        self.assertFalse(row.has_salary_structure)
        self.assertFalse(row.has_payroll_profile)

    def test_replacement_payroll_can_generate_new_slips(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.generate_salary_slips()
        entry.submit_payroll()
        entry.cancel_payroll()
        replacement = frappe.get_doc("Payroll Entry HRO", entry.create_replacement())
        self.assertEqual(replacement.status, "Draft")
        self.assertEqual(len(replacement.generate_salary_slips()), 1)

    def test_off_cycle_does_not_silently_pay_regular_salary_again(self):
        employee = self._employee_with_payroll()
        entry = self._payroll_entry()
        off_cycle = frappe.get_doc({"doctype": "Payroll Entry HRO", "company": self.company.name,
                                    "employee": employee.name, "payroll_type": "Off-cycle",
                                    "start_date": entry.start_date, "end_date": entry.end_date,
                                    "payment_date": today()}).insert()
        with self.assertRaises(frappe.ValidationError):
            off_cycle.generate_salary_slips()
        self.assertFalse(frappe.db.exists("Salary Slip HRO", {"payroll_entry": off_cycle.name}))

    def test_manager_can_withdraw_draft_slips(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        entry.generate_salary_slips()
        manager = create_user("Accounts Manager HRO")
        assign_company(manager, self.company)
        frappe.set_user(manager.name)
        try:
            entry.withdraw_for_recalculation("Correct salary inputs")
            self.assertEqual(entry.status, "Calculated")
            self.assertFalse(frappe.db.exists("Salary Slip HRO", {"payroll_entry": entry.name}))
        finally:
            frappe.set_user("Administrator")

    def test_slip_cannot_submit_before_required_payroll_approval(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        from unittest.mock import patch
        with patch("sr_hrms.sr_hrms.doctype.salary_slip_hro.salary_slip_hro.company_payroll_settings",
                   return_value=frappe._dict(maker_checker_required=True)):
            with self.assertRaises(frappe.ValidationError):
                frappe.get_doc("Salary Slip HRO", slips[0]).submit_slip()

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
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
        self.assertEqual(slip.currency, "INR")
        from frappe.model.meta import get_field_currency
        self.assertEqual(get_field_currency(slip.meta.get_field("net_pay"), slip), "INR")
        self.assertEqual(get_field_currency(slip.earnings[0].meta.get_field("amount"), slip.earnings[0]), "INR")
        entry.submit_payroll()
        self.assertEqual(frappe.db.get_value("Salary Slip HRO", slips[0], "status"), "Submitted")

        # Migration fills old slips without changing finalized payroll values.
        from sr_hrms.install import backfill_salary_slip_currency
        frappe.db.set_value("Salary Slip HRO", slip.name, "currency", None, update_modified=False)
        backfill_salary_slip_currency()
        backfill_salary_slip_currency()
        slip.reload()
        self.assertEqual(slip.currency, "INR")
        self.assertEqual(slip.status, "Submitted")

    def test_employee_leave_to_hr_approval_payroll_and_employee_payslip(self):
        from sr_hrms.services.attendance.processor import run_attendance_processing

        employee_user = create_user("Employee HRO")
        manager = create_user("HR Manager HRO")
        hr_user = create_user("HR User HRO")
        assign_company(manager, self.company)
        assign_company(hr_user, self.company)
        employee = self._employee_with_payroll(user_id=employee_user.name)
        leave_day = frappe.utils.getdate(self.period_start)
        while leave_day.weekday() > 4:
            leave_day = add_days(leave_day, 1)
        attendance_name = frappe.db.get_value("Attendance HRO", {
            "employee": employee.name, "attendance_date": leave_day,
        })
        frappe.delete_doc("Attendance HRO", attendance_name, ignore_permissions=True)
        leave_type = frappe.get_doc({
            "doctype": "Leave Type HRO", "company": self.company.name,
            "leave_type_name": "Workflow unpaid leave", "is_leave_without_pay": 1,
        }).insert(ignore_permissions=True)
        frappe.get_doc({
            "doctype": "Leave Period HRO", "company": self.company.name,
            "period_name": "Workflow leave period", "from_date": self.period_start,
            "to_date": self.period_end,
        }).insert(ignore_permissions=True)
        frappe.get_doc({
            "doctype": "Company Payroll Settings HRO", "company": self.company.name,
            "maker_checker_required": 1, "configurable_engine_enabled": 0,
        }).insert(ignore_permissions=True)

        frappe.set_user(employee_user.name)
        request = frappe.get_doc({
            "doctype": "Leave Application HRO", "employee": employee.name,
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
        request = frappe.get_doc("Leave Application HRO", request.name)
        request.approve()
        log = run_attendance_processing(self.company.name, leave_day, leave_day, employee=employee.name)
        self.assertEqual(frappe.db.get_value("Attendance Processing Log HRO", log, "failed_count"), 0)

        frappe.set_user("Administrator")
        entry = self._payroll_entry()
        frappe.set_user(hr_user.name)
        with self.assertRaises(frappe.PermissionError):
            entry.generate_salary_slips()
        frappe.set_user(manager.name)
        slips = entry.generate_salary_slips()
        self.assertEqual(len(slips), 1)
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
        self.assertEqual(slip.leave_without_pay_days, 1)
        self.assertLess(slip.gross_pay, 100000)
        frappe.set_user(employee_user.name)
        self.assertFalse(frappe.has_permission("Salary Slip HRO", "read", slip))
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
        self.assertTrue(frappe.has_permission("Salary Slip HRO", "read", slip))
        self.assertFalse(frappe.has_permission("Salary Slip HRO", "write", slip))
        self.assertEqual(frappe.get_list("Salary Slip HRO", pluck="name"), slips)
        frappe.set_user("Administrator")

    def test_employee_list_hides_draft_and_cancelled_slips(self):
        employee_user = create_user("Employee HRO")
        self._employee_with_payroll(user_id=employee_user.name)
        accounts_user = create_user("Accounts User HRO")
        assign_company(accounts_user, self.company)
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()

        frappe.set_user(employee_user.name)
        self.assertEqual(frappe.get_list("Salary Slip HRO", pluck="name"), [])
        frappe.set_user(accounts_user.name)
        self.assertEqual(frappe.get_list("Salary Slip HRO", pluck="name"), slips)
        frappe.set_user("Administrator")
        entry.submit_payroll()
        frappe.set_user(employee_user.name)
        self.assertEqual(frappe.get_list("Salary Slip HRO", pluck="name"), slips)

        frappe.set_user("Administrator")
        entry.reverse_payroll("Regression: hide reversed payslips from self-service")
        frappe.set_user(employee_user.name)
        self.assertEqual(frappe.get_list("Salary Slip HRO", pluck="name"), [])
        frappe.set_user(accounts_user.name)
        self.assertEqual(frappe.get_list("Salary Slip HRO", pluck="name"), slips)
        frappe.set_user("Administrator")

    def test_submitted_payroll_cancellation_cascades_to_slips(self):
        self._employee_with_payroll()
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        entry.submit_payroll()
        entry.cancel_payroll()

        self.assertEqual(entry.status, "Cancelled")
        self.assertEqual(frappe.db.get_value("Salary Slip HRO", slips[0], "status"), "Cancelled")

    def test_employee_can_select_only_references_printed_on_own_submitted_slip(self):
        employee_user = create_user("Employee HRO")
        self._employee_with_payroll(user_id=employee_user.name)
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        entry.submit_payroll()
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
        referenced_component = frappe.get_doc("Salary Component HRO", slip.earnings[0].salary_component)

        other_structure = self._create_structure()
        other_component = frappe.get_doc("Salary Component HRO", other_structure.earnings[0].salary_component)
        other_department = frappe.get_doc(
            {
                "doctype": "Department HRO",
                "department_name": f"Other Payroll {frappe.generate_hash(length=5)}",
                "company": self.company.name,
            }
        ).insert(ignore_permissions=True)

        frappe.clear_cache(user=employee_user.name)
        frappe.set_user(employee_user.name)

        self.assertTrue(frappe.has_permission("Salary Slip HRO", "read", slip, user=employee_user.name))
        self.assertTrue(
            frappe.has_permission("Salary Structure HRO", "select", self.structure, user=employee_user.name)
        )
        self.assertFalse(
            frappe.has_permission("Salary Structure HRO", "read", self.structure, user=employee_user.name)
        )
        self.assertFalse(
            frappe.has_permission("Salary Structure HRO", "select", other_structure, user=employee_user.name)
        )
        self.assertTrue(
            frappe.has_permission("Salary Component HRO", "select", referenced_component, user=employee_user.name)
        )
        self.assertFalse(
            frappe.has_permission("Salary Component HRO", "select", other_component, user=employee_user.name)
        )
        self.assertTrue(
            frappe.has_permission("Department HRO", "select", self.masters.department, user=employee_user.name)
        )
        self.assertFalse(
            frappe.has_permission("Department HRO", "select", other_department, user=employee_user.name)
        )

    def test_calculation_requires_closed_attendance_period(self):
        self._employee_with_payroll()
        payroll_period = frappe.get_doc(
            {
                "doctype": "Payroll Period HRO",
                "company": self.company.name,
                "period_name": f"Unclosed Attendance HRO {frappe.generate_hash(length=5)}",
                "from_date": add_months(self.period_start, -1),
                "to_date": add_months(self.period_end, 1),
            }
        ).insert(ignore_permissions=True)
        entry = frappe.get_doc(
            {
                "doctype": "Payroll Entry HRO",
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
            frappe.get_doc(
                {
                    "doctype": "Payroll Entry HRO",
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
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
        # The stored display factor is rounded; calculate the expectation from
        # the actual employment dates to check money at full precision.
        expected_factor = (date_diff(self.period_end, joining_date) + 1) / (date_diff(self.period_end, self.period_start) + 1)
        self.assertLess(slip.gross_pay, 100000)
        self.assertAlmostEqual(slip.gross_pay, 100000 * expected_factor, places=0)
        self.assertAlmostEqual(slip.pf_wages, 15000 * expected_factor, places=0)
        self.assertAlmostEqual(slip.pf_employee_contribution, slip.pf_wages * 0.12, places=0)

    def test_tds_is_employee_specific(self):
        self._employee_with_payroll(tds_applicable=1, tds_monthly_amount=5000)
        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
        self.assertEqual(slip.tds_applicable, 1)
        self.assertEqual(slip.tds_amount, 5000)
        self.assertGreater(slip.total_deduction, slip.pf_employee_contribution)

    def test_configurable_rules_generate_explained_salary_slip(self):
        self._employee_with_payroll()
        frappe.get_doc(
            {
                "doctype": "Company Payroll Settings HRO",
                "company": self.company.name,
                "maker_checker_required": 1,
                "configurable_engine_enabled": 1,
            }
        ).insert(ignore_permissions=True)
        formulas = {}
        for row in self.structure.earnings:
            component = frappe.get_doc("Salary Component HRO", row.salary_component)
            formulas[component.name] = "monthly_gross * 0.5"
            row.rule_mode = "Approved Payroll Rule"
            row.formula = None
        for row in self.structure.deductions:
            component = frappe.get_doc("Salary Component HRO", row.salary_component)
            row.rule_mode = "Approved Payroll Rule"
            row.formula = None
            formulas[component.name] = "basic * configurable_rate / 100" if component.is_pf else "0"
        self.structure.save(ignore_permissions=True)

        for component_name, formula in formulas.items():
            component = frappe.get_doc("Salary Component HRO", component_name)
            rule = frappe.get_doc(
                {
                    "doctype": "Payroll Rule HRO",
                    "rule_name": f"Configurable {component.component_name}",
                    "company": self.company.name,
                    "salary_component": component.name,
                    "category": "Employee Deduction"
                    if component.component_type == "Deduction"
                    else "Earning",
                    "effective_from": self.period_start,
                    "calculation_method": "Formula",
                    "formula": formula,
                    "proration_method": "Attendance HRO" if component.depends_on_payment_days else "None",
                    "affects_gross": int(component.component_type == "Earning"),
                    "affects_net_pay": int(component.component_type == "Deduction"),
                    "affects_ctc": int(component.component_type == "Earning"),
                    "affects_taxable_income": int(component.component_type == "Earning"),
                    "change_reason": "Test configurable payroll",
                    "parameters": (
                        [{"parameter_name": "configurable_rate", "value": 10}] if component.is_pf else []
                    ),
                }
            ).insert(ignore_permissions=True)
            rule.submit_for_approval()
            rule.approve()

        entry = self._payroll_entry()
        slips = entry.generate_salary_slips()
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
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
        self.assertEqual(frappe.db.get_value("Salary Slip HRO", slip.name, "status"), "Submitted")

    def test_comp_off_earns_credit_without_extra_pay(self):
        employee = self._employee_with_payroll()
        weekly_off = self._first_weekly_off()
        # An approved request must be backed by actual eligible off-day work.
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        create_comp_off_attendance(employee, weekly_off)
        request = frappe.get_doc(
            {
                "doctype": "Comp Off Request HRO",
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
        slip = frappe.get_doc("Salary Slip HRO", slips[0])
        self.assertEqual(slip.comp_off_earned, 1)
        self.assertEqual(slip.approved_weekly_off_holiday_work_days, 0)
        self.assertEqual(slip.gross_pay, 100000)

    def test_double_pay_flows_into_salary_once_and_blocks_cancellation(self):
        from sr_hrms.tests.shared.factories import create_comp_off_attendance
        from sr_hrms.services.holiday_benefits import extra_pay
        employee = self._employee_with_payroll()
        weekly_off = self._first_weekly_off()
        frappe.db.set_value("Company HRO", self.company.name, "off_day_work_benefit", "Double pay")
        create_comp_off_attendance(employee, weekly_off)
        request = frappe.get_doc({"doctype": "Comp Off Request HRO", "employee": employee.name,
            "work_date": weekly_off, "comp_off_days": 1, "reason": "Worked on weekly off"}).insert(ignore_permissions=True)
        request.submit_for_approval()
        request.approve()
        entry = self._payroll_entry()
        slip = frappe.get_doc("Salary Slip HRO", entry.generate_salary_slips()[0])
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

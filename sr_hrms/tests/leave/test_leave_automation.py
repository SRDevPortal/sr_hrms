import json

import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, add_months, get_first_day, get_last_day, getdate, today

from sr_hrms.services.leave import calculate_chargeable_dates, preview_leave_days, update_allocation_balance
from sr_hrms.services.leave_accrual import accrue_policy, monthly_entitlement
from sr_hrms.services.attendance.processor import _approved_leave
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee, create_user
from sr_hrms.tests.payroll import test_payroll as payroll_fixtures


class TestLeaveAutomation(FrappeTestCase):
    def setUp(self):
        self.fixture = payroll_fixtures.TestPayroll(methodName="runTest")
        self.fixture.setUp()
        self.company = self.fixture.company
        self.company.db_set("leave_counting_basis", "Working Days")
        self.employee = create_employee(self.company, self.fixture.masters)
        frappe.get_doc({"doctype": "Work Schedule Assignment HRO", "employee": self.employee.name,
            "work_schedule": self.fixture.schedule.name, "from_date": self.employee.current_company_joining_date,
            "status": "Active"}).insert(ignore_permissions=True)
        self.start = get_first_day(add_months(today(), -1))
        self.end = get_last_day(self.start)
        self.leave_type = frappe.get_doc({"doctype": "Leave Type HRO", "company": self.company.name,
            "leave_type_name": "Earned Leave", "allow_half_day": 1}).insert(ignore_permissions=True)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_friday_to_monday_and_holiday_and_half_day(self):
        friday = next(add_days(self.start, n) for n in range(7) if getdate(add_days(self.start, n)).weekday() == 4)
        monday = add_days(friday, 3)
        days = calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday)
        self.assertEqual(sum(days.values()), 2)
        half = calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday, True, friday)
        self.assertEqual(sum(half.values()), 1.5)
        holiday = frappe.get_doc({"doctype": "Holiday List HRO", "company": self.company.name,
            "holiday_list_name": "Leave Calendar", "from_date": self.start, "to_date": add_days(self.end, 7),
            "holidays": [{"holiday_date": monday, "description": "Company HRO Holiday HRO", "holiday_type": "Public"}]}).insert()
        self.fixture.schedule.db_set("holiday_list", holiday.name)
        self.assertEqual(sum(calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday).values()), 1)
        holiday.holidays[0].holiday_type = "Optional"
        holiday.save()
        self.assertEqual(sum(calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday).values()), 2)
        with self.assertRaises(frappe.ValidationError):
            calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday, True, add_days(friday, 1))
        self.company.db_set("leave_counting_basis", "Calendar Days")
        self.assertEqual(sum(calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday).values()), 4)

    def make_allocation(self, rate=1, cap=0, assignment_start=None, opening=5, entitlement=18):
        period = frappe.get_doc({"doctype": "Leave Period HRO", "company": self.company.name,
            "period_name": "Accrual period", "from_date": self.start, "to_date": get_last_day(add_months(self.start, 3))}).insert()
        allocation = frappe.get_doc({"doctype": "Leave Allocation HRO", "employee": self.employee.name,
            "leave_type": self.leave_type.name, "leave_period": period.name, "from_date": period.from_date,
            "to_date": period.to_date, "allocated_leaves": opening}).insert()
        policy = frappe.get_doc({"doctype": "Leave Policy HRO", "company": self.company.name, "policy_name": "Monthly",
            "enable_monthly_accrual": 1, "accrual_start_date": self.start,
            "leave_policy_details": [{"leave_type": self.leave_type.name, "annual_allocation": entitlement,
                "monthly_earned_leave": rate, "max_balance": cap}]}).insert()
        frappe.get_doc({"doctype": "Leave Policy Assignment HRO", "employee": self.employee.name,
            "leave_policy": policy.name, "from_date": assignment_start or self.start, "status": "Active"}).insert()
        return allocation, policy

    def test_monthly_credit_retry_and_current_month_exclusion(self):
        allocation, policy = self.make_allocation(rate=1.25, opening=0)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 1.25)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 1.25)
        self.assertEqual(frappe.db.count("Leave Accrual HRO", {"allocation": allocation.name}), 1)
        self.assertEqual(frappe.db.count("Leave Ledger Entry HRO", {"allocation": allocation.name, "transaction_type": "Accrual"}), 1)

    def test_zero_opening_allocation_earns_first_month(self):
        allocation, policy = self.make_allocation(opening=0)
        self.assertEqual(allocation.balance_leaves, 0)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 1)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 1)

    def test_unused_monthly_leave_accumulates_and_used_leave_is_subtracted(self):
        self.start = get_first_day(add_months(today(), -3))
        allocation, policy = self.make_allocation(rate=1.5, opening=0)
        first_credit = add_months(self.start, 1)
        self.assertEqual(accrue_policy(policy.name, as_of=first_credit)["days_credited"], 1.5)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 1.5)
        self.assertEqual(accrue_policy(policy.name, as_of=add_months(first_credit, 1))["days_credited"], 1.5)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 3)
        update_allocation_balance(allocation.name, 1)
        self.assertEqual(accrue_policy(policy.name, as_of=add_months(first_credit, 2))["days_credited"], 1.5)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 3.5)
        self.assertEqual(accrue_policy(policy.name, as_of=add_months(first_credit, 2))["days_credited"], 0)

    def test_full_yearly_grant_does_not_receive_extra_monthly_leave(self):
        allocation, policy = self.make_allocation(opening=18, rate=1.5)
        # Spending leave or expiring it must not make another yearly grant available.
        allocation.used_leaves = 4
        allocation.expired_leaves = 2
        allocation.save()
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0)
        allocation.reload()
        self.assertEqual(allocation.earned_leaves, 0)
        self.assertEqual(allocation.balance_leaves, 12)

    def test_monthly_credit_stops_at_remaining_yearly_entitlement(self):
        allocation, policy = self.make_allocation(opening=17.5, rate=18)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0.5)
        allocation.reload()
        self.assertEqual(allocation.allocated_leaves + allocation.earned_leaves, 18)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0)

    def test_monthly_credit_requires_yearly_entitlement(self):
        _, policy = self.make_allocation()
        policy.leave_policy_details[0].annual_allocation = 0
        with self.assertRaises(frappe.ValidationError):
            policy.save()

    def test_cap_is_applied_once(self):
        allocation, policy = self.make_allocation(rate=2, cap=1.5, opening=0)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 1.5)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 1.5)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0)

    def test_sick_and_casual_rounding_and_august_joiner(self):
        sick = frappe._dict(annual_allocation=8, monthly_credit_from_annual=1)
        casual = frappe._dict(annual_allocation=10, monthly_credit_from_annual=1)
        for months in range(1, 13):
            self.assertAlmostEqual(monthly_entitlement(sick, months) + monthly_entitlement(casual, months), months * 1.5)
        self.assertEqual(monthly_entitlement(sick, 12), 8)
        self.assertEqual(monthly_entitlement(casual, 12), 10)
        # Two completed months: August and September, credited before October's end.
        self.start = get_first_day(add_months(today(), -2))
        allocation, policy = self.make_allocation(opening=0, entitlement=10)
        rule = policy.leave_policy_details[0]
        rule.monthly_credit_from_annual = 1
        policy.save()
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 1.67)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 1.67)

    def test_existing_advance_is_counted_towards_monthly_entitlement(self):
        self.start = get_first_day(add_months(today(), -3))
        allocation, policy = self.make_allocation(opening=2, entitlement=10)
        policy.leave_policy_details[0].monthly_credit_from_annual = 1
        policy.save()
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0.5)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 2.5)

    def test_partial_month_is_not_credited(self):
        allocation, policy = self.make_allocation(assignment_start=add_days(self.start, 1))
        self.assertEqual(accrue_policy(policy.name)["months_posted"], 0)

    def test_submitted_snapshot_survives_policy_change_and_cancel(self):
        allocation, _ = self.make_allocation()
        friday = next(add_days(self.start, n) for n in range(7) if getdate(add_days(self.start, n)).weekday() == 4)
        doc = frappe.get_doc({"doctype": "Leave Application HRO", "employee": self.employee.name,
            "leave_type": self.leave_type.name, "from_date": friday, "to_date": add_days(friday, 3), "reason": "Test"}).insert()
        doc.submit_for_approval()
        self.company.db_set("leave_counting_basis", "Calendar Days")
        doc.approve()
        self.assertEqual(doc.total_leave_days, 2)
        self.assertIsNone(_approved_leave(self.employee.name, getdate(add_days(friday, 1))))
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 3)
        doc.cancel_application("Changed plans")
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 5)

    def test_employee_cannot_preview_another_employee(self):
        user = create_user("Employee HRO")
        create_employee(self.company, self.fixture.masters, user_id=user.name)
        frappe.set_user(user.name)
        with self.assertRaises(frappe.PermissionError):
            preview_leave_days(self.employee.name, self.start, self.end)

import json

import frappe
from sr_hrms.services import employee_gateway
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
        employee_gateway.get_doc({"doctype": "Work Schedule Assignment", "employee": self.employee.name,
            "work_schedule": self.fixture.schedule.name, "from_date": self.employee.current_company_joining_date,
            "status": "Active"}).insert(ignore_permissions=True)
        self.start = get_first_day(add_months(today(), -1))
        self.end = get_last_day(self.start)
        self.leave_type = employee_gateway.get_doc({"doctype": "Leave Type", "company": self.company.name,
            "leave_type_name": "Earned Leave " + frappe.generate_hash(length=10), "allow_half_day": 1}).insert(ignore_permissions=True)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_friday_to_monday_and_holiday_and_half_day(self):
        friday = next(add_days(self.start, n) for n in range(7) if getdate(add_days(self.start, n)).weekday() == 4)
        monday = add_days(friday, 3)
        days = calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday)
        self.assertEqual(sum(days.values()), 2)
        half = calculate_chargeable_dates(self.employee.name, self.company.name, friday, monday, True, friday)
        self.assertEqual(sum(half.values()), 1.5)
        holiday = employee_gateway.get_doc({"doctype": "Holiday List", "company": self.company.name,
            "holiday_list_name": "Leave Calendar", "from_date": self.start, "to_date": add_days(self.end, 7),
            "holidays": [{"holiday_date": monday, "description": "Company Holiday HRO", "holiday_type": "Public"}]}).insert()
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
        period = employee_gateway.get_doc({"doctype": "Leave Period", "company": self.company.name,
            "period_name": "Accrual period", "from_date": self.start, "to_date": get_last_day(add_months(self.start, 3))}).insert()
        allocation = employee_gateway.get_doc({"doctype": "Leave Allocation", "employee": self.employee.name,
            "leave_type": self.leave_type.name, "leave_period": period.name, "from_date": period.from_date,
            "to_date": period.to_date, "allocated_leaves": opening}).insert()
        policy = employee_gateway.get_doc({"doctype": "Leave Policy", "company": self.company.name, "policy_name": "Monthly",
            "enable_monthly_accrual": 1, "accrual_start_date": self.start,
            "leave_policy_details": [{"leave_type": self.leave_type.name, "annual_allocation": entitlement,
                "monthly_earned_leave": rate, "max_balance": cap}]}).insert()
        employee_gateway.get_doc({"doctype": "Leave Policy Assignment", "employee": self.employee.name,
            "leave_policy": policy.name, "from_date": assignment_start or self.start, "status": "Active"}).insert()
        return allocation, policy

    def test_monthly_credit_retry_and_current_month_exclusion(self):
        allocation, policy = self.make_allocation(rate=1.25, opening=0)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 1.25)
        self.assertEqual(accrue_policy(policy.name)["days_credited"], 0)
        allocation.reload()
        self.assertEqual(allocation.balance_leaves, 1.25)
        self.assertEqual(employee_gateway.count("Leave Accrual", {"allocation": allocation.name}), 1)
        self.assertEqual(employee_gateway.count("Leave Ledger Entry", {"allocation": allocation.name, "transaction_category": "Accrual"}), 1)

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
        doc = employee_gateway.get_doc({"doctype": "Leave Application", "employee": self.employee.name,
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

    def test_native_balance_matches_monthly_credit_approval_and_cancellation(self):
        from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on
        allocation, policy = self.make_allocation(opening=0, rate=1.5)
        policy.credit_at_month_start = 1
        policy.save()
        self.assertEqual(accrue_policy(policy.name, as_of=self.start)['days_credited'], 1.5)
        native_balance = lambda: get_leave_balance_on(self.employee.name,self.leave_type.name,self.end,to_date=self.end)
        self.assertEqual(native_balance(),1.5)
        day = next(add_days(self.start,n) for n in range(7) if getdate(add_days(self.start,n)).weekday()==4)
        request = employee_gateway.get_doc(dict(doctype='Leave Application',employee=self.employee.name,
            leave_type=self.leave_type.name,from_date=day,to_date=day,half_day=1,half_day_date=day,
            reason='Native balance parity')).insert()
        request.submit_for_approval();request.approve()
        self.assertEqual(request.docstatus,1)
        self.assertEqual(native_balance(),1.0)
        request.cancel_application('Parity cancellation')
        self.assertEqual(request.docstatus,2)
        self.assertEqual(native_balance(),1.5)
        allocation.reload()
        self.assertEqual(allocation.total_leaves_allocated,1.5)
        self.assertEqual(allocation.balance_leaves,1.5)

    def test_native_scheduler_handoff_keeps_one_monthly_credit_engine(self):
        from hrms.hr.utils import allocate_earned_leaves
        from sr_hrms.patches.v1_0.native_earned_leave_ownership import execute
        allocation, policy = self.make_allocation(opening=0, rate=1.5)
        # Reproduce a pre-cutover native monthly policy without posting credit.
        frappe.db.set_value('Leave Allocation', allocation.name, 'leave_policy', policy.name)
        frappe.db.set_value('Leave Type', self.leave_type.name, dict(is_earned_leave=1,
            earned_leave_frequency='Monthly', allocate_on_day='First Day'))
        self.assertIn(policy.name, execute())
        self.assertEqual(execute(), [])
        policy.reload()
        self.assertEqual(policy.credit_at_month_start, 1)
        before = frappe.flags.current_date
        try:
            frappe.flags.current_date = getdate(self.start)
            self.assertEqual(accrue_policy(policy.name, as_of=self.start)['days_credited'], 1.5)
            allocate_earned_leaves()
            self.assertEqual(accrue_policy(policy.name, as_of=self.start)['days_credited'], 0)
        finally:
            frappe.flags.current_date = before
        allocation.reload()
        self.assertEqual(allocation.total_leaves_allocated, 1.5)
        self.assertEqual(allocation.balance_leaves, 1.5)
        self.leave_type.reload()
        self.leave_type.is_earned_leave = 1
        with self.assertRaisesRegex(frappe.ValidationError, 'must remain disabled'):
            self.leave_type.save()

    def test_handoff_preserves_existing_credit_and_posts_only_next_installment(self):
        from unittest.mock import patch
        from sr_hrms.patches.v1_0.native_earned_leave_ownership import execute
        allocation, policy = self.make_allocation(opening=3, rate=1.5)
        frappe.db.set_value('Leave Allocation', allocation.name, 'leave_policy', policy.name)
        frappe.db.set_value('Leave Type', self.leave_type.name, dict(is_earned_leave=1,
            earned_leave_frequency='Monthly', allocate_on_day='First Day'))
        execute()
        self.assertEqual(accrue_policy(policy.name)['days_credited'], 0)
        allocation.reload()
        self.assertEqual(allocation.total_leaves_allocated, 3)
        next_month = get_first_day(add_months(today(), 1))
        with patch('sr_hrms.services.leave_accrual.today', return_value=str(next_month)):
            self.assertEqual(accrue_policy(policy.name, as_of=next_month)['days_credited'], 1.5)
            self.assertEqual(accrue_policy(policy.name, as_of=next_month)['days_credited'], 0)
        allocation.reload()
        self.assertEqual(allocation.total_leaves_allocated, 4.5)

    def test_native_expiry_selector_excludes_managed_settlement_allocations(self):
        from unittest.mock import patch
        from sr_hrms.services.native_leave_scheduler import process_expired_native_allocations
        self.start = get_first_day(add_months(today(), -5))
        allocation, _ = self.make_allocation(opening=5)
        # Verify the actual SQL selector. Upstream expiry remains delegated and
        # must never receive this managed allocation, even after its end date.
        with patch('hrms.hr.doctype.leave_ledger_entry.leave_ledger_entry.create_expiry_ledger_entry') as expire:
            process_expired_native_allocations()
            selected = [row.name for call in expire.call_args_list for row in call.args[0]]
            self.assertNotIn(allocation.name, selected)
            frappe.db.set_value('Leave Allocation', allocation.name, 'custom_sr_managed', 0)
            expire.reset_mock()
            process_expired_native_allocations()
            selected = [row.name for call in expire.call_args_list for row in call.args[0]]
            self.assertIn(allocation.name, selected)

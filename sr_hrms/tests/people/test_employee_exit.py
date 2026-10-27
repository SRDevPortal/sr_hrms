import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, today

from sr_hrms.tests.payroll import test_payroll as payroll_fixtures
from sr_hrms.tests.shared.factories import assign_company, create_company, create_user


class TestEmployeeExit(FrappeTestCase):
    def setUp(self):
        self.fixture = payroll_fixtures.TestPayroll(methodName="runTest")
        self.fixture.setUp()
        self.employee = self.fixture._employee_with_payroll()
        self.exit = employee_gateway.get_doc({"doctype": "Employee Separation", "employee": self.employee.name,
            "last_working_date": add_days(self.fixture.period_start, 14), "reason": "Resignation"}).insert()

    def tearDown(self):
        frappe.set_user("Administrator")

    def prepare_settlement(self, paid=False):
        self.exit.start_clearance()
        for row in self.exit.clearance_tasks:
            row.completed = 1
        self.exit.save()
        self.exit.finish_clearance()
        entry = self.fixture._payroll_entry()
        entry.calculate_salary_days()
        names = entry.generate_salary_slips()
        entry.submit_payroll()
        if paid:
            entry.mark_paid_and_lock()
        self.exit.salary_slip = names[0]
        self.exit.append("settlement_items", {"description": "Reviewed leave encashment", "category": "Earning",
            "amount": 2000, "notes": "HR HRO approved calculation: 2 days at 1000."})
        self.exit.append("settlement_items", {"description": "Outstanding advance", "category": "Deduction",
            "amount": 500, "notes": "Accounts ledger reconciliation."})
        self.exit.save()
        return entry, employee_gateway.get_doc("Salary Slip", names[0])

    def test_clearance_is_required_and_last_working_date_is_set(self):
        self.assertEqual(len(self.exit.clearance_tasks), 5)
        self.exit.start_clearance()
        self.assertEqual(str(employee_gateway.get_value("Employee HRO", self.employee.name, "last_working_date")),
                         str(self.exit.last_working_date))
        with self.assertRaises(frappe.ValidationError):
            self.exit.finish_clearance()
        with self.assertRaises(frappe.ValidationError):
            self.exit.approve_settlement()

    def test_unpaid_salary_settlement_and_complete_exit(self):
        entry, slip = self.prepare_settlement()
        self.assertLess(slip.net_pay, 100000)
        self.assertEqual(self.exit.net_payable, slip.net_pay + 1500)
        self.exit.approve_settlement()
        with self.assertRaises(frappe.ValidationError):
            entry.reverse_payroll("Cannot reverse settled salary")
        self.exit.complete_exit("BANK-TEST-123", today())
        self.assertEqual(self.exit.status, "Completed")
        self.assertEqual(employee_gateway.get_value("Employee HRO", self.employee.name, "status"), "Exited")
        with self.assertRaises(frappe.ValidationError):
            self.exit.complete_exit("DUPLICATE", today())
        self.exit.reason = "Edit approved details"
        with self.assertRaises(frappe.ValidationError):
            self.exit.save()

    def test_already_paid_salary_is_not_paid_again(self):
        _, slip = self.prepare_settlement(paid=True)
        self.assertEqual(self.exit.salary_net_pay, slip.net_pay)
        self.assertEqual(self.exit.salary_due, 0)
        self.assertEqual(self.exit.net_payable, 1500)

    def test_changed_payment_state_requires_reapproval(self):
        entry, _ = self.prepare_settlement()
        self.exit.approve_settlement()
        entry.mark_paid_and_lock()
        with self.assertRaises(frappe.ValidationError):
            self.exit.complete_exit("TEST", today())
        self.exit.withdraw_approval()
        self.exit.save()
        self.exit.approve_settlement()
        self.assertEqual(self.exit.net_payable, 1500)

    def test_cross_company_access_and_forged_status_are_denied(self):
        other = create_company("Exit Other")
        manager = create_user("HR Manager HRO")
        assign_company(manager, other)
        frappe.set_user(manager.name)
        self.assertFalse(employee_gateway.has_permission("Employee Separation", "read", doc=self.exit))
        # Native deployments can deny the DocType entirely rather than return an empty list.
        try:
            visible = employee_gateway.get_list("Employee Separation", filters={"name": self.exit.name})
        except frappe.PermissionError:
            visible = []
        self.assertEqual(visible, [])
        with self.assertRaises(frappe.PermissionError):
            self.exit.start_clearance()
        frappe.set_user("Administrator")
        self.exit.status = "Completed"
        with self.assertRaises(frappe.ValidationError):
            self.exit.save()

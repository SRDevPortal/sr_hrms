import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, today

from sr_hrms.services.payroll import (
    consume_comp_off, create_comp_off_ledger_entry, expire_comp_off_entries,
    get_comp_off_summary, restore_comp_off_usage,
)
from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee


class TestCompOffBalance(FrappeTestCase):
    def application(self, start, end):
        leave_type = employee_gateway.get_doc({"doctype": "Leave Type", "company": self.company.name,
            "leave_type_name": "Comp off " + frappe.generate_hash(length=5)}).insert()
        return employee_gateway.get_doc({"doctype": "Leave Application", "employee": self.employee.name,
            "leave_type": leave_type.name, "from_date": start, "to_date": end,
            "reason": "Use comp off", "use_comp_off": 1}).insert()

    def test_reject_pending_request_releases_reservation(self):
        self.credit(today(), add_days(today(), 10))
        request = self.application(add_days(today(), 2), add_days(today(), 2))
        request.submit_for_approval()
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 0)
        request.reject("Not needed")
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 1)

    def test_multiday_leave_checks_expiry_on_each_date(self):
        self.credit(add_days(today(), -2), today())
        self.credit(add_days(today(), -1), today())
        request = self.application(today(), add_days(today(), 1))
        frappe.db.savepoint("comp_off_expiry_test")
        with self.assertRaises(frappe.ValidationError):
            request.submit_for_approval()
        frappe.db.rollback(save_point="comp_off_expiry_test")
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 2)

    def test_five_credits_use_earliest_first_and_partial_balance_expires(self):
        credits = [self.credit(add_days(today(), -10+i), add_days(today(), i+1)) for i in range(5)]
        used = consume_comp_off(self.employee.name, self.company.name, today(), 1.5,
                               "Employee HRO", self.employee.name)
        self.assertEqual([(r.against_entry, r.comp_off_days) for r in used],
                         [(credits[0].name, 1), (credits[1].name, .5)])
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 3.5)
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name, add_days(today(), 2)).balance, 3.5)
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name, add_days(today(), 3)).balance, 3)

    def test_future_usage_reserves_balance_against_earlier_request(self):
        self.credit(today(), add_days(today(), 10))
        consume_comp_off(self.employee.name, self.company.name, add_days(today(), 5), 1,
                        "Employee HRO", self.employee.name)
        summary = get_comp_off_summary(self.employee.name, self.company.name)
        self.assertEqual(summary.balance, 0)
        self.assertEqual(summary.reserved, 1)
        with self.assertRaises(frappe.ValidationError):
            consume_comp_off(self.employee.name, self.company.name, today(), 1,
                            "Employee HRO", self.employee.name)

    def test_restore_after_expiry_does_not_extend_credit(self):
        self.credit(add_days(today(), -10), add_days(today(), -2))
        consume_comp_off(self.employee.name, self.company.name, add_days(today(), -5), 1,
                        "Employee HRO", self.employee.name)
        restore_comp_off_usage(self.employee.name, self.company.name, add_days(today(), -5),
                              "Employee HRO", self.employee.name)
        summary = get_comp_off_summary(self.employee.name, self.company.name)
        self.assertEqual(summary.balance, 0)
        self.assertEqual(summary.expired, 1)

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Comp off balance")
        self.employee = create_employee(self.company, create_company_masters(self.company))

    def credit(self, work_date, expiry_date):
        return create_comp_off_ledger_entry(
            employee=self.employee.name, company=self.company.name, posting_date=work_date,
            work_date=work_date, transaction_type="Earned", comp_off_days=1,
            expiry_date=expiry_date, reference_doctype="Employee HRO", reference_name=self.employee.name,
        )

    def test_used_expired_credit_does_not_reduce_new_credit(self):
        self.credit(add_days(today(), -10), add_days(today(), -2))
        consume_comp_off(self.employee.name, self.company.name, add_days(today(), -5), 1,
                        "Employee HRO", self.employee.name)
        self.credit(today(), add_days(today(), 30))
        summary = get_comp_off_summary(self.employee.name, self.company.name)
        self.assertEqual(summary.balance, 1)
        self.assertEqual(summary.expired, 0)

    def test_unused_expiry_is_counted_once_and_restore_keeps_original_expiry(self):
        self.credit(add_days(today(), -10), add_days(today(), -2))
        expire_comp_off_entries(today())
        summary = get_comp_off_summary(self.employee.name, self.company.name)
        self.assertEqual(summary.expired, 1)
        self.assertEqual(summary.balance, 0)

    def test_comp_off_leave_cancellation_preserves_paid_leave_balance(self):
        leave_type = employee_gateway.get_doc({"doctype": "Leave Type", "company": self.company.name,
                                    "leave_type_name": "Comp off test"}).insert()
        period = employee_gateway.get_doc({"doctype": "Leave Period", "company": self.company.name,
                                "period_name": "Test", "from_date": add_days(today(), -30),
                                "to_date": add_days(today(), 30)}).insert()
        allocation = employee_gateway.get_doc({"doctype": "Leave Allocation", "employee": self.employee.name,
                                    "leave_type": leave_type.name, "leave_period": period.name,
                                    "from_date": period.from_date, "to_date": period.to_date,
                                    "allocated_leaves": 12}).insert()
        self.credit(today(), add_days(today(), 20))
        application = employee_gateway.get_doc({"doctype": "Leave Application", "employee": self.employee.name,
                                      "leave_type": leave_type.name, "from_date": today(), "to_date": today(),
                                      "reason": "Use earned comp off", "use_comp_off": 1}).insert()
        application.submit_for_approval()
        pending = get_comp_off_summary(self.employee.name, self.company.name)
        self.assertEqual(pending.balance, 0)
        self.assertEqual(pending.reserved, 1)
        application.approve()
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 0)
        application.cancel_application("No longer needed")
        allocation.reload()
        self.assertEqual(allocation.used_leaves, 0)
        self.assertEqual(allocation.balance_leaves, 12)
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 1)
        restore_comp_off_usage(self.employee.name, self.company.name, today(), application.doctype, application.name)
        self.assertEqual(get_comp_off_summary(self.employee.name, self.company.name).balance, 1)

"""Regression checks for the Payroll Center's review and payment boundaries."""

from unittest import TestCase
from unittest.mock import patch

import frappe

from sr_hrms.services import payroll_review as review


class PaymentControls(TestCase):
    def setUp(self):
        self.row = frappe._dict(
            employee="A", payment="Pending", received=0, payment_hold=False, actual={"net_pay": 100}
        )
        self.state = {"payments": {}, "events": []}

    def pay(self, amount="100", reference="UTR-1", employee="A"):
        entry = dict(employee=employee, amount=amount, reference=reference)
        review.payments(self.state, {"rows": [self.row]}, [entry])

    def test_exact_payment(self):
        self.pay()
        self.assertEqual(self.state["payments"]["A"], "Paid")
        self.assertEqual(self.state["events"][0]["remaining"], 0)

    def test_partial_payment(self):
        self.pay("0.01")
        self.assertEqual(self.state["payments"]["A"], "Part paid")
        self.assertEqual(self.state["events"][0]["remaining"], 99.99)

    def test_part_payment_completion(self):
        self.row.update(received=99.99, payment="Part paid")
        self.pay("0.01")
        self.assertEqual(self.state["received"]["A"], 100)

    def test_overpayment_after_partial(self):
        self.row.update(received=50, payment="Part paid")
        self.assertRaises(frappe.ValidationError, self.pay, "50.01")

    def test_invalid_amounts(self):
        for value in ("0", "-1", "0.001", "100.01", "NaN", "Infinity", "", None, "ABC"):
            with self.subTest(amount=value):
                self.assertRaises(frappe.ValidationError, self.pay, value)
        self.assertEqual(self.state["events"], [])

    def test_outside_batch(self):
        self.assertRaises(frappe.ValidationError, self.pay, employee="B")

    def test_reused_reference(self):
        self.state["references"] = {"A": ["utr-1"]}
        self.assertRaises(frappe.ValidationError, self.pay, reference="  UTR-1 ")

    def test_bank_hold(self):
        self.row.payment_hold = True
        self.assertRaises(frappe.ValidationError, self.pay)

    def test_payment_without_slip(self):
        self.row.actual = None
        self.assertRaises(frappe.ValidationError, self.pay)

    def test_non_payable_status(self):
        for value in ("Paid", "On hold", "Failed", "unknown"):
            with self.subTest(status=value):
                self.row.payment = value
                self.assertRaises(frappe.ValidationError, self.pay)

    def test_reference_required(self):
        for ref in ("", "  ", "a" * 501, None):
            self.assertRaises(frappe.ValidationError, self.pay, reference=ref)

    def test_batch_limits(self):
        for entries in ([], [{}] * 201, {}, [None]):
            self.assertRaises(frappe.ValidationError, review.payments, self.state, {"rows": [self.row]}, entries)


class ReviewScope(TestCase):
    def test_correction_opt_in(self):
        with patch.object(review, "require_company_hr_manager"), patch.object(
            review.checks, "center_config", return_value={}
        ):
            self.assertRaises(frappe.PermissionError, review._access, "A")

    def test_foreign_employee(self):
        with patch.object(frappe, "get_all", return_value=["E"]):
            self.assertRaises(frappe.PermissionError, review._people, "C", ["E", "X"])

    def test_selection_shape(self):
        for names in ([], ["E", "E"], [""], [None], ["E"] * 201, {}):
            self.assertRaises(frappe.ValidationError, review._people, "C", names)

    def test_stable_lock_order(self):
        with patch.object(frappe, "get_all", return_value=["B", "A"]):
            self.assertEqual(review._people("C", ["B", "A"]), ["A", "B"])

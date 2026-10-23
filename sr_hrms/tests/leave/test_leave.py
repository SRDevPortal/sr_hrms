import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, add_years, today

from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)
from sr_hrms.services.leave_type_rules import get_leave_type_form_defaults


class TestLeave(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Leave")
        self.masters = create_company_masters(self.company)
        self.employee = create_employee(self.company, self.masters)
        self.leave_type = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": "Casual Leave " + frappe.generate_hash(length=8),
                "company": self.company.name,
                "allow_half_day": 1,
            }
        ).insert(ignore_permissions=True)
        self.period = frappe.get_doc(
            {
                "doctype": "Leave Period",
                "period_name": "Current Leave Year",
                "company": self.company.name,
                "from_date": add_years(today(), -1),
                "to_date": add_years(today(), 1),
            }
        ).insert(ignore_permissions=True)
        self.allocation = frappe.get_doc(
            {
                "doctype": "Leave Allocation",
                "employee": self.employee.name,
                "leave_type": self.leave_type.name,
                "leave_period": self.period.name,
                "from_date": self.period.from_date,
                "to_date": self.period.to_date,
                "allocated_leaves": 12,
            }
        ).insert(ignore_permissions=True)

    def test_workflow_uses_saved_values_and_prevents_repeated_decisions(self):
        application = frappe.get_doc(dict(doctype='Leave Application',
            employee=self.employee.name, leave_type=self.leave_type.name,
            from_date=today(), to_date=today(), reason='Saved request')).insert(ignore_permissions=True)
        application.reason = 'Unsaved forged request'
        application.submit_for_approval()
        self.assertEqual(application.reason, 'Saved request')
        application.reason = 'Unsaved review edit'
        with self.assertRaises(frappe.ValidationError):
            application.reject('   ')
        application.reject('Declined')
        self.assertEqual(application.reason, 'Saved request')
        application.status = 'Pending Approval'
        with self.assertRaises(frappe.ValidationError):
            application.approve()
        self.allocation.reload()
        self.assertEqual(self.allocation.balance_leaves, 12)

    def test_approval_and_cancellation_cannot_spend_or_restore_twice(self):
        application = frappe.get_doc(dict(doctype='Leave Application',
            employee=self.employee.name, leave_type=self.leave_type.name,
            from_date=today(), to_date=today(), reason='Repeat action test')).insert(ignore_permissions=True)
        application.submit_for_approval()
        application.approve()
        with self.assertRaises(frappe.ValidationError):
            application.approve()
        self.allocation.reload()
        self.assertEqual(self.allocation.balance_leaves, 11)
        with self.assertRaises(frappe.ValidationError):
            application.cancel_application('   ')
        application.cancel_application('Plans changed')
        with self.assertRaises(frappe.ValidationError):
            application.cancel_application('Repeat')
        self.allocation.reload()
        self.assertEqual(self.allocation.balance_leaves, 12)

    def test_duplicate_allocation_is_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Leave Allocation",
                    "employee": self.employee.name,
                    "leave_type": self.leave_type.name,
                    "leave_period": self.period.name,
                    "from_date": self.period.from_date,
                    "to_date": self.period.to_date,
                    "allocated_leaves": 6,
                }
            ).insert(ignore_permissions=True)

    def test_cross_company_leave_type_is_rejected(self):
        other_company = create_company("Other Leave")
        other_leave_type = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": "Other Casual Leave",
                "company": other_company.name,
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Leave Application",
                    "employee": self.employee.name,
                    "leave_type": other_leave_type.name,
                    "from_date": today(),
                    "to_date": today(),
                    "reason": "Wrong company leave type",
                }
            ).insert(ignore_permissions=True)

    def test_approved_paid_leave_consumes_balance_and_posts_ledger(self):
        application = frappe.get_doc(
            {
                "doctype": "Leave Application",
                "employee": self.employee.name,
                "leave_type": self.leave_type.name,
                "from_date": today(),
                "to_date": add_days(today(), 1),
                "reason": "Family work",
            }
        ).insert(ignore_permissions=True)
        application.submit_for_approval()
        application.approve()
        self.allocation.reload()
        self.assertEqual(self.allocation.used_leaves, 2)
        self.assertEqual(self.allocation.balance_leaves, 10)
        self.assertTrue(
            frappe.db.exists(
                "Leave Ledger Entry",
                {
                    "reference_doctype": "Leave Application",
                    "reference_name": application.name,
                    "transaction_category": "Application",
                    "leaves": -2,
                },
            )
        )

    def test_leave_without_pay_does_not_require_allocation(self):
        leave_type = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": "Leave Without Pay " + frappe.generate_hash(length=8),
                "company": self.company.name,
                "is_leave_without_pay": 1,
            }
        ).insert(ignore_permissions=True)
        application = frappe.get_doc(
            {
                "doctype": "Leave Application",
                "employee": self.employee.name,
                "leave_type": leave_type.name,
                "from_date": add_days(today(), 3),
                "to_date": add_days(today(), 3),
                "reason": "Unpaid personal leave",
            }
        ).insert(ignore_permissions=True)
        application.submit_for_approval()
        application.approve()
        self.assertEqual(application.status, "Approved")

    def test_leave_category_normalizes_legacy_flags(self):
        leave_type = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": "Unpaid Category Leave",
                "company": self.company.name,
                "leave_category": "Leave Without Pay",
                "paid_leave": 1,
                "carry_forward": 1,
                "encashable": 1,
            }
        ).insert(ignore_permissions=True)

        self.assertEqual(leave_type.is_leave_without_pay, 1)
        self.assertEqual(leave_type.paid_leave, 0)
        self.assertEqual(leave_type.carry_forward, 0)
        self.assertEqual(leave_type.encashable, 0)

    def test_leave_type_form_defaults_use_hr_company_and_show_choices(self):
        hr_manager = create_user("HR Manager HRO")
        assign_company(hr_manager, self.company)
        frappe.clear_cache(user=hr_manager.name)
        frappe.set_user(hr_manager.name)

        defaults = get_leave_type_form_defaults()

        self.assertEqual(defaults["company"], self.company.name)
        self.assertIn("Casual Leave", defaults["leave_type_options"])
        self.assertIn(self.leave_type.leave_type_name, defaults["existing_leave_types"])

    def test_cancelling_approved_leave_restores_balance(self):
        application = frappe.get_doc(
            {
                "doctype": "Leave Application",
                "employee": self.employee.name,
                "leave_type": self.leave_type.name,
                "from_date": add_days(today(), 2),
                "to_date": add_days(today(), 2),
                "reason": "Cancellation regression test",
            }
        ).insert(ignore_permissions=True)
        application.submit_for_approval()
        application.approve()
        application.cancel_application("Plans changed")

        self.allocation.reload()
        self.assertEqual(application.status, "Cancelled")
        self.assertEqual(self.allocation.used_leaves, 0)
        self.assertEqual(self.allocation.balance_leaves, 12)
        self.assertTrue(
            frappe.db.exists(
                "Leave Ledger Entry",
                {
                    "reference_name": application.name,
                    "transaction_category": "Cancellation",
                    "leaves": 1,
                },
            )
        )

    def test_only_company_hr_manager_can_approve(self):
        hr_user = create_user("HR User HRO")
        hr_manager = create_user("HR Manager HRO")
        assign_company(hr_user, self.company)
        assign_company(hr_manager, self.company)
        application = frappe.get_doc(
            {
                "doctype": "Leave Application",
                "employee": self.employee.name,
                "leave_type": self.leave_type.name,
                "from_date": today(),
                "to_date": today(),
                "reason": "Approval permission regression test",
            }
        ).insert(ignore_permissions=True)
        application.submit_for_approval()

        try:
            frappe.set_user(hr_user.name)
            with self.assertRaises(frappe.PermissionError):
                application.approve()

            frappe.set_user(hr_manager.name)
            application.approve()
            self.assertEqual(application.status, "Approved")
            self.assertEqual(application.reviewed_by, hr_manager.name)
        finally:
            frappe.set_user("Administrator")

    def test_rejected_leave_requires_notes_and_keeps_balance(self):
        application = frappe.get_doc(
            {
                "doctype": "Leave Application",
                "employee": self.employee.name,
                "leave_type": self.leave_type.name,
                "from_date": add_days(today(), 3),
                "to_date": add_days(today(), 3),
                "reason": "Rejection regression test",
            }
        ).insert(ignore_permissions=True)
        application.submit_for_approval()
        with self.assertRaises(frappe.ValidationError):
            application.reject()
        application.reject("Not approved")

        self.allocation.reload()
        self.assertEqual(application.status, "Rejected")
        self.assertEqual(self.allocation.balance_leaves, 12)

    def test_half_day_and_required_attachment_rules(self):
        full_day_only = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": "Full Day Only",
                "company": self.company.name,
                "allow_half_day": 0,
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Leave Application",
                    "employee": self.employee.name,
                    "leave_type": full_day_only.name,
                    "from_date": today(),
                    "to_date": today(),
                    "half_day": 1,
                    "half_day_date": today(),
                    "reason": "Invalid half day",
                }
            ).insert(ignore_permissions=True)

        proof_required = frappe.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": "Proof Required",
                "company": self.company.name,
                "requires_attachment": 1,
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Leave Application",
                    "employee": self.employee.name,
                    "leave_type": proof_required.name,
                    "from_date": today(),
                    "to_date": today(),
                    "reason": "Missing required proof",
                }
            ).insert(ignore_permissions=True)

    def test_balance_adjustment_and_negative_balance_protection(self):
        adjustment = frappe.get_doc(
            {
                "doctype": "Leave Balance Adjustment",
                "employee": self.employee.name,
                "leave_type": self.leave_type.name,
                "allocation": self.allocation.name,
                "adjustment_type": "Add",
                "adjustment_days": 2,
                "effective_date": today(),
                "reason": "Opening balance correction",
            }
        ).insert(ignore_permissions=True)
        adjustment.approve("Verified")
        self.allocation.reload()
        self.assertEqual(self.allocation.balance_leaves, 14)

        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Leave Balance Adjustment",
                    "employee": self.employee.name,
                    "leave_type": self.leave_type.name,
                    "allocation": self.allocation.name,
                    "adjustment_type": "Deduct",
                    "adjustment_days": 15,
                    "effective_date": today(),
                    "reason": "Invalid excessive deduction",
                }
            ).insert(ignore_permissions=True)

    def test_closed_leave_period_blocks_transactions_and_requires_reopen_reason(self):
        self.period.close_period()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Leave Application",
                    "employee": self.employee.name,
                    "leave_type": self.leave_type.name,
                    "from_date": today(),
                    "to_date": today(),
                    "reason": "Closed period test",
                }
            ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            self.period.reopen_period()
        self.period.reopen_period("Approved correction")
        self.assertEqual(self.period.status, "Open")

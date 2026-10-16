import frappe
from sr_hrms.services import employee_gateway
from unittest.mock import patch
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import today

from sr_hrms.sr_hrms.doctype.holiday_work_request.holiday_work_request import get_request_defaults
from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
    create_comp_off_attendance,
    create_comp_off_schedule,
)


class TestCompOffRequest(FrappeTestCase):
    def test_company_benefit_is_identical_for_holiday_and_weekly_off(self):
        from sr_hrms.services.holiday_benefits import benefit_for
        for benefit in ("Comp-off leave", "Double pay"):
            frappe.db.set_value("Company", self.company.name, "off_day_work_benefit", benefit)
            self.assertEqual(benefit_for(self.company.name, "Holiday HRO"), benefit)
            self.assertEqual(benefit_for(self.company.name, "Weekly Off"), benefit)

    def test_double_pay_approval_credits_money_not_leave(self):
        from sr_hrms.services.holiday_benefits import extra_pay, add_double_pay
        frappe.db.set_value("Company", self.company.name, "off_day_work_benefit", "Double pay")
        create_comp_off_attendance(self.employee)
        request = self._submitted_request()
        frappe.set_user("Administrator")
        salary = frappe._dict(monthly_gross=30000, base_salary=30000)
        with patch("sr_hrms.services.payroll.get_active_salary_assignment", return_value=salary):
            request.approve()
        self.assertEqual(request.benefit_type, "Double pay")
        self.assertEqual(request.extra_pay_amount, extra_pay(30000, today(), 1))
        self.assertFalse(request.comp_off_ledger_entry)
        self.assertFalse(request.expiry_date)
        self.assertFalse(employee_gateway.exists("Comp Off Ledger Entry", {"reference_name": request.name}))
        slip = frappe.new_doc("Salary Slip")
        slip.employee, slip.company, slip.end_date = self.employee.name, self.company.name, today()
        self.assertEqual(add_double_pay(slip), request.extra_pay_amount)
        self.assertEqual(slip.earnings[0].holiday_work_request, request.name)
        self.assertEqual(slip.earnings[0].depends_on_payment_days, 0)
        with patch("sr_hrms.services.holiday_benefits.active_slip", return_value=[("existing",)]):
            self.assertEqual(add_double_pay(frappe._dict(employee=self.employee.name,
                company=self.company.name, end_date=today(), name="other")), 0)
        with patch("sr_hrms.sr_hrms.doctype.holiday_work_request.holiday_work_request.active_slip", return_value=[("existing",)]):
            with self.assertRaises(frappe.ValidationError):
                request.cancel_request("Test")
        request.reload()
        request.cancel_request("Test cancellation before payroll")
        self.assertEqual(request.status, "Cancelled")

    def test_double_pay_requires_salary_and_cannot_mix_with_leave(self):
        frappe.db.set_value("Company", self.company.name, "off_day_work_benefit", "Double pay")
        create_comp_off_attendance(self.employee)
        request = self._submitted_request()
        frappe.set_user("Administrator")
        with self.assertRaises(frappe.ValidationError):
            request.approve()
        request.reload()
        with patch("sr_hrms.services.payroll.get_active_salary_assignment",
                   return_value=frappe._dict(monthly_gross=30000, base_salary=30000)):
            request.approve()
        frappe.db.set_value("Company", self.company.name, "off_day_work_benefit", "Comp-off leave")
        duplicate = self._submitted_request()
        frappe.set_user("Administrator")
        with self.assertRaises(frappe.ValidationError):
            duplicate.approve()

    def test_daily_pay_uses_work_month_and_half_day(self):
        from sr_hrms.services.holiday_benefits import extra_pay
        self.assertEqual(extra_pay(30000, "2026-09-01", 1), 1000)
        self.assertEqual(extra_pay(30000, "2026-09-01", .5), 500)
        self.assertEqual(extra_pay(31000, "2026-10-01", 1), 1000)
        self.assertEqual(extra_pay(29000, "2028-02-01", 1), 1000)

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Comp Off")
        self.employee_user = create_user("Employee HRO")
        self.employee = create_employee(
            self.company,
            create_company_masters(self.company),
            user_id=self.employee_user.name,
        )
        frappe.clear_cache(user=self.employee_user.name)
        create_comp_off_schedule(self.employee)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_self_service_defaults_come_from_logged_in_employee(self):
        frappe.set_user(self.employee_user.name)

        defaults = get_request_defaults()
        meta = employee_gateway.get_meta("Holiday Work Request")

        self.assertEqual(defaults.employee, self.employee.name)
        self.assertEqual(defaults.employee_name, self.employee.full_name)
        self.assertEqual(defaults.company, self.company.name)
        self.assertEqual(meta.get_field("company").fetch_from, "employee.company")
        self.assertEqual(meta.get_field("status").read_only, 1)
        self.assertEqual(meta.get_field("review_notes").read_only, 1)

    def test_company_is_derived_and_employee_cannot_change_status(self):
        frappe.set_user(self.employee_user.name)
        request = employee_gateway.get_doc(
            {
                "doctype": "Holiday Work Request",
                "employee": self.employee.name,
                "work_date": today(),
                "reason": "Worked on a scheduled day off.",
                "reviewed_by": "Administrator",
                "reviewed_on": "2026-01-01 10:00:00",
                "review_notes": "Injected approval",
                "expiry_date": "2099-12-31",
                "cancellation_reason": "Injected cancellation",
            }
        ).insert()

        self.assertEqual(request.company, self.company.name)
        self.assertEqual(request.employee_name, self.employee.full_name)
        self.assertEqual(request.status, "Draft")
        self.assertIsNone(request.reviewed_by)
        self.assertIsNone(request.reviewed_on)
        self.assertIsNone(request.review_notes)
        self.assertIsNone(request.expiry_date)
        self.assertIsNone(request.comp_off_ledger_entry)
        self.assertIsNone(request.cancellation_reason)

        injected_status = employee_gateway.get_doc(
            {
                "doctype": "Holiday Work Request",
                "employee": self.employee.name,
                "work_date": today(),
                "reason": "Attempted injected approval.",
                "status": "Approved",
            }
        )
        with self.assertRaises(frappe.PermissionError):
            injected_status.insert()

        request.status = "Approved"
        with self.assertRaises(frappe.PermissionError):
            request.save()

    def test_employee_cannot_approve_own_request(self):
        frappe.set_user(self.employee_user.name)
        request = employee_gateway.get_doc(
            {
                "doctype": "Holiday Work Request",
                "employee": self.employee.name,
                "work_date": today(),
                "reason": "Worked on a scheduled day off.",
            }
        ).insert()
        request.submit_for_approval()

        with self.assertRaises(frappe.PermissionError):
            request.approve()

    def _submitted_request(self):
        frappe.set_user(self.employee_user.name)
        request = employee_gateway.get_doc({
            "doctype": "Holiday Work Request", "employee": self.employee.name,
            "work_date": today(), "comp_off_days": 1, "reason": "Worked on a scheduled day off.",
        }).insert()
        request.submit_for_approval()
        return employee_gateway.get_doc("Holiday Work Request", request.name)

    def test_pending_comp_off_details_cannot_change(self):
        request = self._submitted_request()
        request.comp_off_days = 5
        with self.assertRaises(frappe.PermissionError):
            request.save()
        frappe.set_user("Administrator")
        request = employee_gateway.get_doc("Holiday Work Request", request.name)
        request.comp_off_days = 5
        with self.assertRaises(frappe.ValidationError):
            request.save()
        self.assertEqual(employee_gateway.get_value("Holiday Work Request", request.name, "comp_off_days"), 1)

    def test_employee_hr_user_and_manager_complete_cancellation_flow(self):
        create_comp_off_attendance(self.employee)
        manager = create_user("HR Manager HRO")
        hr_user = create_user("HR User HRO")
        assign_company(manager, self.company)
        assign_company(hr_user, self.company)
        request = self._submitted_request()
        frappe.set_user(hr_user.name)
        with self.assertRaises(frappe.PermissionError):
            request.approve()
        frappe.set_user(manager.name)
        request = employee_gateway.get_doc("Holiday Work Request", request.name)
        request.approve()
        earned = request.comp_off_ledger_entry
        self.assertEqual(request.status, "Approved")
        request = employee_gateway.get_doc("Holiday Work Request", request.name)
        request.cancel_request("Approved in error; correction requested by HR HRO.")
        self.assertEqual(request.status, "Cancelled")
        reversals = employee_gateway.get_all("Comp Off Ledger Entry", filters={
            "against_entry": earned, "transaction_type": "Cancelled",
        }, fields=["comp_off_days"])
        self.assertEqual(len(reversals), 1)
        self.assertEqual(reversals[0].comp_off_days, 1)
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc("Holiday Work Request", request.name).cancel_request("Retry")

    def test_approval_cannot_change_pending_amount(self):
        request = self._submitted_request()
        frappe.set_user("Administrator")
        request.comp_off_days = 10
        with self.assertRaises(frappe.ValidationError):
            request.approve()
        self.assertEqual(employee_gateway.get_value("Holiday Work Request", request.name, "status"), "Pending Approval")

    def test_zero_hours_and_duplicate_credits_are_rejected(self):
        attendance = create_comp_off_attendance(self.employee, hours=0)
        request = self._submitted_request()
        frappe.set_user("Administrator")
        with self.assertRaises(frappe.ValidationError):
            request.approve()
        self.assertFalse(employee_gateway.exists("Comp Off Ledger Entry", {"reference_name": request.name}))
        attendance.working_hours = 8
        attendance.save(ignore_permissions=True)
        request.reload()
        request.approve()
        duplicate = self._submitted_request()
        frappe.set_user("Administrator")
        with self.assertRaises(frappe.ValidationError):
            duplicate.approve()

    def test_manager_table_mark_and_duplicate_guard(self):
        from sr_hrms.api.comp_off_manager import get_rows, take_action
        create_comp_off_attendance(self.employee)
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=self.company.name):
            rows = get_rows(today())
            self.assertEqual(rows["rows"][0]["employee"], self.employee.name)
            result = take_action("mark", employee=self.employee.name, date=today(), days=.5, reason="HR HRO verified extra work")
            doc = employee_gateway.get_doc("Holiday Work Request", result["name"])
            self.assertEqual(doc.status, "Approved")
            self.assertEqual(doc.comp_off_days, .5)
            self.assertTrue(doc.comp_off_ledger_entry)
            self.assertTrue(get_rows(today())["rows"][0]["has_request"])
            with self.assertRaises(frappe.ValidationError):
                take_action("mark", employee=self.employee.name, date=today(), days=.5, reason="Repeat")
            with self.assertRaises(frappe.ValidationError):
                take_action("approve", request=doc.name, reason="Repeat")

    def test_manager_table_pending_review_and_permissions(self):
        from sr_hrms.api.comp_off_manager import get_rows, take_action
        create_comp_off_attendance(self.employee)
        request = self._submitted_request()
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=self.company.name):
            with self.assertRaises(frappe.PermissionError): get_rows(today())
            with self.assertRaises(frappe.PermissionError): take_action("approve", request=request.name, reason="Self")
            frappe.set_user("Administrator")
            with self.assertRaises(frappe.ValidationError): take_action("reject", request=request.name, reason="")
            self.assertEqual(take_action("approve", request=request.name, reason="Verified")["status"], "Approved")
            another = self._submitted_request()
            frappe.set_user("Administrator")
            self.assertEqual(take_action("reject", request=another.name, reason="Already credited")["status"], "Rejected")

    def test_manager_table_rejects_foreign_employee(self):
        from sr_hrms.api.comp_off_manager import take_action
        other = create_company("Foreign comp table")
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=other.name):
            with self.assertRaises(frappe.PermissionError):
                take_action("mark", employee=self.employee.name, date=today(), days=1, reason="Wrong company")

    def test_manager_table_lists_employee_without_attendance(self):
        from sr_hrms.api.comp_off_manager import get_rows
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=self.company.name):
            rows = get_rows(today())["rows"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["employee"], self.employee.name)
            self.assertEqual(rows[0]["working_hours"], 0)
            self.assertFalse(rows[0]["has_request"])

    def test_hr_direct_marking_without_punches_creates_audited_credit(self):
        from sr_hrms.api.comp_off_manager import take_action
        from frappe.utils import add_months, getdate
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=self.company.name):
            result = take_action("mark", employee=self.employee.name, date=today(), days=1, reason="HR HRO verified work at client site")
            doc = employee_gateway.get_doc("Holiday Work Request", result["name"])
            self.assertEqual(doc.status, "Approved")
            self.assertEqual(doc.credit_source, "HR HRO direct marking")
            self.assertEqual(getdate(doc.expiry_date), getdate(add_months(today(), 3)))
            self.assertTrue(doc.comp_off_ledger_entry)
            self.assertFalse(employee_gateway.exists("Attendance", {"employee": self.employee.name}))
            self.assertTrue(employee_gateway.exists("Comment", {"reference_doctype": "Holiday Work Request", "reference_name": doc.name}))

    def test_employee_cannot_use_direct_hr_verification(self):
        from sr_hrms.api.comp_off_manager import take_action
        frappe.set_user(self.employee_user.name)
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=self.company.name):
            with self.assertRaises(frappe.PermissionError):
                take_action("mark", employee=self.employee.name, date=today(), days=1, reason="Self credit")
        doc = employee_gateway.get_doc(dict(doctype="Holiday Work Request", employee=self.employee.name, work_date=today(), reason="Spoof"))
        doc.flags.hr_verified_work = True
        with self.assertRaises(frappe.PermissionError): doc.insert(ignore_permissions=True)

    def test_hr_direct_marking_follows_double_pay_policy(self):
        from sr_hrms.api.comp_off_manager import take_action
        frappe.db.set_value("Company", self.company.name, "off_day_work_benefit", "Double pay")
        with patch("sr_hrms.api.comp_off_manager.allowed_company", return_value=self.company.name), patch(
                "sr_hrms.services.payroll.get_active_salary_assignment", return_value=frappe._dict(monthly_gross=30000)):
            result = take_action("mark", employee=self.employee.name, date=today(), days=.5, reason="HR HRO verified half day")
            doc = employee_gateway.get_doc("Holiday Work Request", result["name"])
            self.assertEqual(doc.benefit_type, "Double pay")
            self.assertGreater(doc.extra_pay_amount, 0)
            self.assertFalse(doc.comp_off_ledger_entry)

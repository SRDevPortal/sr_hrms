import unittest
"""R2 regressions: real query-report filtering, select-only payroll links and JSON defaults."""
import frappe
from sr_hrms.services import employee_gateway
from frappe.desk.query_report import run
from frappe.model import get_permitted_fields
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import today, get_first_day, get_last_day

from sr_hrms.tests.shared.factories import (
    create_company, create_company_masters, create_employee, create_user, assign_company,
)


class TestUatR2(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("R2")
        self.employee = create_employee(self.company, create_company_masters(self.company))
        self.other = create_company("R2 Other")
        self.other_masters = create_company_masters(self.other)
        self.foreign = create_employee(self.other, self.other_masters)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_accounts_select_links_and_report_without_private_profile_access(self):
        for role in ("Accounts Manager HRO", "Accounts User HRO"):
            frappe.set_user("Administrator")
            user = create_user(role)
            assign_company(user, self.company)
            frappe.set_user(user.name)
            self.assertTrue(employee_gateway.has_permission("Employee HRO", "select", self.employee))
            self.assertFalse(employee_gateway.has_permission("Employee HRO", "read", self.employee))
            self.assertFalse(employee_gateway.has_permission("Employee HRO", "select", self.foreign))
            from sr_hrms.services.payroll import get_payroll_employee_identity
            self.assertEqual(get_payroll_employee_identity(self.employee.name),
                             {"employee_name": self.employee.full_name, "company": self.company.name,
                              "currency": self.company.default_currency})
            with self.assertRaises(frappe.PermissionError):
                get_payroll_employee_identity(self.foreign.name)
            permitted = get_permitted_fields("Employee")
            for field in ("mobile_no", "personal_email", "bank_account_number", "date_of_birth"):
                self.assertNotIn(field, permitted)
            rows = employee_gateway.get_list("Employee HRO", fields=["name", "full_name", "company"])
            self.assertIn(self.employee.name, [row.name for row in rows])
            self.assertNotIn(self.foreign.name, [row.name for row in rows])
            for dt in ("Salary Structure Assignment", "Employee Payroll Profile", "Additional Salary", "Payroll Tax Declaration"):
                employee_gateway.get_list(dt, fields=["name", "employee.employee_name as employee_title"])
            result = run("Payroll Readiness HRO", filters=dict(company=self.company.name, as_on_date=today(), show="All Employees"))
            self.assertTrue(result["result"])
            with self.assertRaises(frappe.PermissionError):
                run("Payroll Readiness HRO", filters=dict(company=self.other.name, as_on_date=today(), show="All Employees"))

    def test_browser_numeric_defaults_and_negative_values(self):
        user = create_user("Accounts Manager HRO")
        assign_company(user, self.company)
        frappe.set_user(user.name)
        profile = employee_gateway.get_doc(dict(doctype="Employee Payroll Profile", employee=self.employee.name,
                                     company=self.company.name,
                                     effective_from=today(), pf_applicable="0", tds_applicable="0",
                                     pf_percent="0", pf_wage_limit="0", tds_monthly_amount="0")).insert()
        self.assertEqual(profile.pf_percent, 0)
        self.assertEqual(profile.currency, self.company.default_currency)
        profile.currency = "USD" if self.company.default_currency != "USD" else "INR"
        profile.save()
        self.assertEqual(profile.currency, self.company.default_currency)
        tax = employee_gateway.get_doc(dict(doctype="Payroll Tax Declaration", employee=self.employee.name,
                                 company=self.company.name,
                                 financial_year_start=get_first_day(today()), financial_year_end=get_last_day(today()),
                                 annual_exemptions="0", annual_deductions="0", standard_deduction="0",
                                 previous_employer_income="0", previous_employer_tds="0", surcharge_rate="0",
                                 change_reason="R2 numeric defaults")).insert()
        self.assertEqual(tax.standard_deduction, 0)
        tax.annual_exemptions = "-1"
        with self.assertRaises(frappe.ValidationError):
            tax.save()
        profile.pf_percent = "-1"
        with self.assertRaises(frappe.ValidationError):
            profile.save()

    @unittest.skip("Legacy cross-company transfer form was removed; single-company rejection is tested separately.")
    def test_transfer_fetch_metadata_and_server_source_derivation(self):
        meta = employee_gateway.get_meta("Employee Transfer")
        self.assertEqual(meta.get_field("source_company").fetch_from, "employee.company")
        self.assertEqual(meta.get_field("source_employee_code").fetch_from, "employee.employee_number")
        transfer = employee_gateway.get_doc(dict(doctype="Employee Transfer", employee=self.employee.name,
                                       source_company=self.other.name, source_employee_code="FORGED",
                                       destination_company=self.other.name, destination_employee_code="R2-TRANSFER",
                                       new_department=self.other_masters.department.name,
                                       new_designation=self.other_masters.designation.name,
                                       new_employment_type=self.other_masters.employment_type.name,
                                       effective_date=today(), reason="R2 regression")).insert()
        self.assertEqual(transfer.source_company, self.company.name)
        self.assertEqual(transfer.source_employee_code, self.employee.employee_code)

    def test_employee_print_is_only_own_submitted_payslip(self):
        user = create_user("Employee HRO")
        self.employee.db_set("user_id", user.name)
        frappe.clear_cache(user=user.name)
        frappe.set_user(user.name)
        slip = employee_gateway.get_doc(dict(doctype="Salary Slip", employee=self.employee.name,
                                   company=self.company.name, status="Submitted"))
        self.assertTrue(employee_gateway.has_permission("Salary Slip", "print", slip))
        slip.status = "Draft"
        self.assertFalse(employee_gateway.has_permission("Salary Slip", "print", slip))
        slip.status, slip.employee, slip.company = "Submitted", self.foreign.name, self.other.name
        self.assertFalse(employee_gateway.has_permission("Salary Slip", "print", slip))

"""Single-company boundary checks; no records are committed."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import frappe
from sr_hrms import standard_company


class TestStandardCompany(unittest.TestCase):
    def test_missing_configuration_fails_closed(self):
        with patch.dict(frappe.conf, {"sr_hrms_company": None, "hro_company": None}):
            with self.assertRaises(frappe.ValidationError):
                standard_company.company()

    def test_second_company_denied_even_as_administrator(self):
        doc = frappe.get_doc(dict(doctype="Company", company_name="Other Company", abbr="OTH"))
        with patch.object(standard_company, "company", return_value="Only Company"):
            with self.assertRaises(frappe.PermissionError):
                standard_company.validate(doc)

    def test_foreign_employee_company_denied(self):
        doc = frappe.get_doc(dict(doctype="Employee", first_name="Test", company="Other Company"))
        with patch.object(standard_company, "company", return_value="Only Company"):
            with self.assertRaises(frappe.PermissionError):
                standard_company.validate(doc)

    def test_foreign_checkin_employee_denied(self):
        doc = frappe.get_doc(dict(doctype="Employee Checkin", employee="other-employee"))
        with patch.object(standard_company, "company", return_value="Only Company"), \
                patch.object(frappe.db, "get_value", return_value="Other Company"):
            with self.assertRaises(frappe.PermissionError):
                standard_company.validate(doc)

    def test_foreign_payroll_company_denied(self):
        doc = frappe.get_doc(dict(doctype="Payroll Entry", company="Other Company"))
        with patch.object(standard_company, "company", return_value="Only Company"):
            with self.assertRaises(frappe.PermissionError):
                standard_company.validate(doc)

    def test_company_id_cannot_be_renamed_or_deleted(self):
        with self.assertRaises(frappe.ValidationError):
            standard_company.protect_company(None)

    def test_query_is_scoped_for_administrator_too(self):
        with patch.object(standard_company, "company", return_value="Only Company"):
            query = standard_company.query(user="Administrator", doctype="Company")
            self.assertIn("Only Company", query)
            self.assertIn(".name =", query)

    def test_explicit_foreign_company_api_filter_denied(self):
        with patch.object(standard_company, "company", return_value="Only Company"), \
                patch.object(frappe.local, "request", SimpleNamespace(path="/api/method/frappe.desk.query_report.run"), create=True), \
                patch.object(frappe.local, "form_dict", frappe._dict(filters='{"company":"Other Company"}'), create=True):
            with self.assertRaises(frappe.PermissionError):
                standard_company.guard_request()

    def test_display_name_can_change_without_changing_company_id(self):
        doc = frappe.get_doc(dict(doctype="Company", name="Only Company", company_name="New Display Name"))
        with patch.object(standard_company, "company", return_value="Only Company"), \
                patch.object(doc, "is_new", return_value=False):
            standard_company.validate(doc)

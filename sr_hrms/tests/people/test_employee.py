import frappe
from sr_hrms.tests.shared.base import FrappeTestCase

from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee


class TestEmployee(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Employee HRO")
        self.masters = create_company_masters(self.company)

    def test_employee_code_is_unique_within_company(self):
        create_employee(self.company, self.masters, employee_code="EMP-001")
        with self.assertRaises(frappe.ValidationError):
            create_employee(self.company, self.masters, employee_code="emp-001")

        other_company = create_company("Other")
        other_masters = create_company_masters(other_company)
        other = create_employee(other_company, other_masters, employee_code="EMP-001")
        self.assertEqual(other.employee_code, "EMP-001")

    def test_company_scoped_links_are_validated_server_side(self):
        other_company = create_company("Other")
        other_masters = create_company_masters(other_company)
        with self.assertRaises(frappe.PermissionError):
            create_employee(self.company, self.masters, department=other_masters.department.name)

    def test_reporting_cycle_is_rejected(self):
        manager = create_employee(self.company, self.masters)
        report = create_employee(self.company, self.masters, reports_to=manager.name)
        manager.reports_to = report.name
        with self.assertRaises(frappe.ValidationError):
            manager.save()

    def test_identifiers_are_encrypted_and_masked(self):
        employee = create_employee(
            self.company,
            self.masters,
            pan_number="ABCDE1234F",
            aadhaar_number="234567890123",
            uan="123456789012",
            pf_member_id="MH/BAN/12345",
            esic_ip_number="1234567890",
            bank_account_number="1234567890123456",
            ifsc="HDFC0001234",
        )
        employee.reload()
        self.assertEqual(employee.get_password("pan_number"), "ABCDE1234F")
        self.assertEqual(employee.pan_masked, "XXXXXX234F")
        self.assertTrue(employee.aadhaar_masked.endswith("0123"))
        self.assertTrue(employee.bank_account_masked.endswith("3456"))

    def test_company_history_cannot_be_edited_directly(self):
        employee = create_employee(self.company, self.masters)
        employee.append(
            "company_history",
            {
                "company": self.company.name,
                "employee_code": employee.employee_code,
                "from_date": employee.current_company_joining_date,
                "to_date": employee.current_company_joining_date,
                "transfer": "not-a-transfer",
            },
        )
        with self.assertRaises(frappe.ValidationError):
            employee.save()

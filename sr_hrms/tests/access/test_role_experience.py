import frappe
from sr_hrms.services import employee_gateway
from frappe.desk.desktop import get_workspace_sidebar_items
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, now_datetime, today

from sr_hrms.services.checkin_rules import create_web_punch
from sr_hrms.services.attendance.rules import get_employee_request_defaults
from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


class TestRoleExperience(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Role Experience")
        self.masters = create_company_masters(self.company)
        self.employee_user = create_user("Employee HRO")
        self.employee = create_employee(
            self.company,
            self.masters,
            user_id=self.employee_user.name,
        )
        self.other_employee = create_employee(self.company, self.masters)
        self.hr_user = create_user("HR User HRO")
        self.hr_manager = create_user("HR Manager HRO")
        assign_company(self.hr_user, self.company)
        assign_company(self.hr_manager, self.company)
        for user in (self.employee_user, self.hr_user, self.hr_manager):
            frappe.clear_cache(user=user.name)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_workspace_visibility_matches_role(self):
        frappe.set_user(self.employee_user.name)
        self.assertEqual(self._hr_workspaces(), {"HRMS"})
        expected = {"HRMS", "People Operations HRO", "Attendance Operations HRO", "Leave Operations HRO", "Payroll Operations HRO", "HR Reports HRO", "HR Setup HRO"}
        for role in ("HR HRO", "Admin HRO"):
            frappe.set_user("Administrator")
            user = create_user(role)
            frappe.set_user(user.name)
            self.assertEqual(self._hr_workspaces(), expected)
        frappe.set_user("Administrator")
        self.assertEqual(self._hr_workspaces(), expected)

    def test_employee_request_identity_comes_from_session(self):
        frappe.set_user(self.employee_user.name)

        defaults = get_employee_request_defaults()

        self.assertEqual(defaults.employee, self.employee.name)
        self.assertEqual(defaults.company, self.company.name)

    def test_employee_sees_only_own_company_leave_types(self):
        frappe.set_user("Administrator")
        own_leave_type = employee_gateway.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": f"Own Leave {frappe.generate_hash(length=5)}",
                "company": self.company.name,
            }
        ).insert()
        other_company = create_company("Other Role Experience")
        other_leave_type = employee_gateway.get_doc(
            {
                "doctype": "Leave Type",
                "leave_type_name": f"Other Leave {frappe.generate_hash(length=5)}",
                "company": other_company.name,
            }
        ).insert()

        frappe.set_user(self.employee_user.name)
        visible = employee_gateway.get_list("Leave Type", pluck="name", limit_page_length=0)

        self.assertIn(own_leave_type.name, visible)
        self.assertNotIn(other_leave_type.name, visible)
        self.assertTrue(employee_gateway.has_permission("Leave Type", "read", own_leave_type))
        self.assertFalse(employee_gateway.has_permission("Leave Type", "read", other_leave_type))

    def test_employee_web_checkin_uses_server_identity_and_time(self):
        frappe.set_user(self.employee_user.name)
        before_save = now_datetime()
        checkin = employee_gateway.get_doc(
            {
                "doctype": "Employee Checkin",
                "employee": self.employee.name,
                "time": add_days(today(), -5),
                "log_type": "IN",
                "source": "Biometric",
                "device_id": "FAKE-DEVICE",
                "biometric_user_id": "FAKE-ID",
                "imported_record_id": "FAKE-IMPORT",
            }
        ).insert()

        self.assertEqual(checkin.employee, self.employee.name)
        self.assertEqual(checkin.company, self.company.name)
        self.assertEqual(checkin.source, "Web")
        self.assertGreaterEqual(checkin.time, before_save)
        self.assertIsNone(checkin.device_id)
        self.assertIsNone(checkin.biometric_user_id)
        self.assertIsNone(checkin.imported_record_id)

        other_checkin = employee_gateway.get_doc(
            {
                "doctype": "Employee Checkin",
                "employee": self.other_employee.name,
                "time": now_datetime(),
                "log_type": "IN",
                "source": "Web",
            }
        )
        with self.assertRaises(frappe.PermissionError):
            other_checkin.insert()

    def test_employee_can_record_one_click_web_punches(self):
        frappe.set_user(self.employee_user.name)
        before_punch = now_datetime()

        punch_in = create_web_punch("in")
        punch_out = create_web_punch("OUT")

        rows = [
            employee_gateway.get_doc("Employee Checkin", punch_in["name"]),
            employee_gateway.get_doc("Employee Checkin", punch_out["name"]),
        ]
        self.assertEqual([row.log_type for row in rows], ["IN", "OUT"])
        self.assertTrue(all(row.employee == self.employee.name for row in rows))
        self.assertTrue(all(row.source == "Web" for row in rows))
        self.assertTrue(all(row.time >= before_punch for row in rows))
        self.assertTrue(all(row.device_id is None for row in rows))
        with self.assertRaises(frappe.ValidationError):
            create_web_punch("OUT")

    def test_web_punch_requires_valid_type_and_linked_employee(self):
        frappe.set_user(self.employee_user.name)
        with self.assertRaises(frappe.ValidationError):
            create_web_punch("BREAK")

        frappe.set_user(self.hr_user.name)
        with self.assertRaises(frappe.PermissionError):
            create_web_punch("IN")

    def test_standard_checkin_form_cannot_bypass_sequence_or_inactive_status(self):
        frappe.set_user(self.employee_user.name)
        create_web_punch("IN")
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc({"doctype": "Employee Checkin", "employee": self.employee.name,
                            "log_type": "IN"}).insert()
        frappe.set_user("Administrator")
        employee_gateway.set_value("Employee HRO", self.employee.name, "status", "Suspended")
        frappe.set_user(self.employee_user.name)
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc({"doctype": "Employee Checkin", "employee": self.employee.name,
                            "log_type": "OUT"}).insert()

    def test_other_company_manager_cannot_submit_employee_requests(self):
        from sr_hrms.services.attendance.rules import can_submit_employee_request

        company = create_company("Other manager")
        manager = create_user("HR Manager HRO")
        assign_company(manager, company)
        frappe.set_user(manager.name)
        self.assertFalse(can_submit_employee_request(self.employee.name))

    def test_non_manager_cannot_run_payroll_workflow_actions(self):
        frappe.set_user(self.hr_user.name)
        payroll_entry = employee_gateway.get_doc(
            {"doctype": "Payroll Entry", "company": self.company.name, "status": "Draft"}
        )
        salary_slip = employee_gateway.get_doc(
            {"doctype": "Salary Slip", "company": self.company.name, "status": "Draft"}
        )

        with self.assertRaises(frappe.PermissionError):
            payroll_entry.calculate_salary_days()
        with self.assertRaises(frappe.PermissionError):
            salary_slip.submit_slip()

        self.assertEqual(employee_gateway.get_meta("Payroll Entry").get_field("status").read_only, 1)
        self.assertEqual(employee_gateway.get_meta("Salary Slip").get_field("status").read_only, 1)
        self.assertFalse(
            employee_gateway.has_permission("Attendance Processing Log", "create", user=self.hr_manager.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Comp Off Ledger Entry", "create", user=self.hr_manager.name)
        )
        self.assertFalse(employee_gateway.has_permission("Comp Off Ledger Entry", "create", user=self.hr_user.name))

    @staticmethod
    def _hr_workspaces():
        return {page.name for page in get_workspace_sidebar_items()["pages"] if page.module == "SR HRMS" and not page.is_hidden}

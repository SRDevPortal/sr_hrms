import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase

from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


class TestCompanyPermissions(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company_a = create_company("A")
        self.company_b = create_company("B")
        self.masters_a = create_company_masters(self.company_a)
        self.masters_b = create_company_masters(self.company_b)
        self.employee_a = create_employee(self.company_a, self.masters_a)
        self.employee_b = create_employee(self.company_b, self.masters_b)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_hr_user_cannot_access_another_company(self):
        hr_user = create_user("HR User HRO")
        assign_company(hr_user, self.company_a)
        frappe.clear_cache(user=hr_user.name)
        frappe.set_user(hr_user.name)

        visible = employee_gateway.get_list("Employee HRO", pluck="name")
        self.assertIn(self.employee_a.name, visible)
        self.assertNotIn(self.employee_b.name, visible)
        self.assertFalse(employee_gateway.has_permission("Employee HRO", doc=self.employee_b, user=hr_user.name))

    def test_employee_can_only_read_own_profile(self):
        employee_user = create_user("Employee HRO")
        frappe.set_user("Administrator")
        self.employee_a.user_id = employee_user.name
        self.employee_a.save()
        frappe.clear_cache(user=employee_user.name)
        frappe.set_user(employee_user.name)

        visible = employee_gateway.get_list("Employee HRO", pluck="name")
        self.assertEqual(visible, [self.employee_a.name])
        self.assertFalse(
            employee_gateway.has_permission("Employee HRO", ptype="write", doc=self.employee_a, user=employee_user.name)
        )

    def test_employee_can_select_only_own_company_reference(self):
        employee_user = create_user("Employee HRO")
        self.employee_a.user_id = employee_user.name
        self.employee_a.save()
        frappe.clear_cache(user=employee_user.name)

        self.assertTrue(
            employee_gateway.has_permission("Company", ptype="select", doc=self.company_a, user=employee_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Company", ptype="select", doc=self.company_b, user=employee_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Company", ptype="read", doc=self.company_a, user=employee_user.name)
        )

    def test_accounts_user_can_select_only_assigned_company_reference(self):
        accounts_user = create_user("Accounts User HRO")
        assign_company(accounts_user, self.company_a)
        frappe.clear_cache(user=accounts_user.name)

        self.assertTrue(
            employee_gateway.has_permission("Company", ptype="select", doc=self.company_a, user=accounts_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Company", ptype="select", doc=self.company_b, user=accounts_user.name)
        )
        self.assertFalse(
            employee_gateway.has_permission("Company", ptype="read", doc=self.company_a, user=accounts_user.name)
        )

    def test_second_company_permission_is_rejected(self):
        manager = create_user("HR Manager HRO")
        assign_company(manager, self.company_a)
        with self.assertRaises(frappe.ValidationError):
            assign_company(manager, self.company_b)

    def test_payroll_rule_list_uses_unambiguous_company_filter(self):
        rules = []
        for company in (self.company_a, self.company_b):
            component = employee_gateway.get_doc(
                {
                    "doctype": "Salary Component",
                    "company": company.name,
                    "component_name": f"Permission Basic {frappe.generate_hash(length=5)}",
                    "component_type": "Earning",
                    "abbr": f"B{frappe.generate_hash(length=4)}".upper(),
                }
            ).insert(ignore_permissions=True)
            rules.append(
                employee_gateway.get_doc(
                    {
                        "doctype": "Payroll Rule",
                        "rule_name": f"Permission Rule {frappe.generate_hash(length=5)}",
                        "company": company.name,
                        "salary_component": component.name,
                        "effective_from": frappe.utils.today(),
                        "calculation_method": "Formula",
                        "formula": "monthly_gross",
                        "change_reason": "Permission test",
                    }
                ).insert(ignore_permissions=True)
            )

        manager = create_user("HR Manager HRO")
        assign_company(manager, self.company_a)
        frappe.clear_cache(user=manager.name)
        frappe.set_user(manager.name)
        visible = employee_gateway.get_list(
            "Payroll Rule",
            fields=["name", "company", "salary_component.component_name as component_name"],
        )
        self.assertIn(rules[0].name, [row.name for row in visible])
        self.assertNotIn(rules[1].name, [row.name for row in visible])

    def test_hrms_documents_cannot_be_shared_across_permissions(self):
        recipient = create_user("HR User HRO")
        assign_company(recipient, self.company_b)
        with self.assertRaises(frappe.ValidationError):
            employee_gateway.get_doc(
                {
                    "doctype": "DocShare",
                    "user": recipient.name,
                    "share_doctype": "Employee HRO",
                    "share_name": self.employee_a.name,
                    "read": 1,
                }
            ).insert(ignore_permissions=True)

    def test_desk_title_joins_keep_all_five_lists_company_scoped(self):
        fixtures = {}
        for company, employee in ((self.company_a, self.employee_a), (self.company_b, self.employee_b)):
            def insert(doctype, **values):
                return employee_gateway.get_doc(dict(doctype=doctype, company=company.name, **values)).insert(ignore_permissions=True)
            policy = insert("Attendance Policy", policy_name="Browser Policy")
            shift = insert("Shift Type", shift_name="Browser Shift", attendance_policy=policy.name,
                           start_time="09:00:00", end_time="18:00:00")
            schedule = insert("Work Schedule", schedule_name="Browser Schedule", schedule_days=[
                dict(cycle_week_number=1, day_of_week=day, is_working_day=int(day == "Monday"),
                     expected_working_hours=8 if day == "Monday" else 0)
                for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")])
            leave = insert("Leave Policy", policy_name="Browser Leave")
            device = insert("Attendance Device", device_name="Browser Device", device_identifier=frappe.generate_hash())
            fixtures[company.name] = {
                "Shift Type": shift.name,
                "Work Schedule Assignment": insert("Work Schedule Assignment", employee=employee.name,
                                                   work_schedule=schedule.name, from_date=frappe.utils.today()).name,
                "Shift Assignment": insert("Shift Assignment", employee=employee.name,
                                           shift_type=shift.name, from_date=frappe.utils.today()).name,
                "Leave Policy Assignment": insert("Leave Policy Assignment", employee=employee.name,
                                                  leave_policy=leave.name, from_date=frappe.utils.today()).name,
                "Employee Biometric Mapping": insert("Employee Biometric Mapping", employee=employee.name,
                                                     attendance_device=device.name, biometric_user_id="101").name,
            }
        joins = {
            "Shift Type": ["attendance_policy.policy_name as policy_title"],
            "Work Schedule Assignment": ["employee.employee_name as employee_title", "work_schedule.schedule_name as schedule_title"],
            "Shift Assignment": ["employee.employee_name as employee_title", "shift_type.shift_name as shift_title"],
            "Leave Policy Assignment": ["employee.employee_name as employee_title", "leave_policy.policy_name as policy_title"],
            "Employee Biometric Mapping": ["employee.employee_name as employee_title", "attendance_device.device_name as device_title"],
        }
        for role in ("HR Manager HRO", "HR User HRO"):
            for company, other in ((self.company_a, self.company_b), (self.company_b, self.company_a)):
                frappe.set_user("Administrator")
                user = create_user(role)
                assign_company(user, company)
                frappe.set_user(user.name)
                for doctype, fields in joins.items():
                    with self.subTest(role=role, company=company.name, doctype=doctype):
                        rows = employee_gateway.get_list(doctype, fields=["name", "company", *fields], limit_page_length=0)
                        self.assertIn(fixtures[company.name][doctype], [row.name for row in rows])
                        self.assertNotIn(fixtures[other.name][doctype], [row.name for row in rows])
                        self.assertTrue(all(row.company == company.name for row in rows))

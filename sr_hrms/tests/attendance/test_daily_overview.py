import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import today

from sr_hrms.api.daily_overview import display_status, get_attendance, get_holidays, get_workspace_overview, get_onboarding_overview
from sr_hrms.tests.shared.factories import (
    assign_company, create_company, create_company_masters, create_employee, create_user,
)


class TestDailyOverview(FrappeTestCase):
    def test_setup_checklist_respects_employee_and_company_permissions(self):
        frappe.set_user(self.user.name)
        with self.assertRaises(frappe.PermissionError):
            get_onboarding_overview(self.employee.name)
        frappe.set_user(self.hr.name)
        result = get_onboarding_overview(self.employee.name)
        self.assertEqual(len(result['steps']), 5)
        self.assertTrue(all(not step['complete'] for step in result['steps']))

    def test_workspace_overview_is_manager_only_and_scoped(self):
        frappe.set_user(self.user.name)
        with self.assertRaises(frappe.PermissionError):
            get_workspace_overview()
        frappe.set_user(self.hr.name)
        overview = get_workspace_overview()
        self.assertEqual(overview['attendance']['company'], self.company.name)
        self.assertTrue(all(row['company'] == self.company.name for row in overview['attendance']['employees']))
        self.assertGreater(len(overview['pending']), 4)
        self.assertTrue(all(row['filters']['company'] == self.company.name for row in overview['pending']))
        self.assertTrue(all(row['company'] == self.company.name for row in overview['holidays']))

    def test_pending_counts_use_exact_status_and_company_filters(self):
        from sr_hrms.api.daily_overview import get_pending_tasks
        from frappe.utils import add_days
        # Deliberately minimal database fixtures isolate inbox counting from approval workflows.
        def fixture(doctype, company, **values):
            employee_gateway.get_doc(dict(doctype=doctype, name=frappe.generate_hash(length=16),
                               company=company, **values)).db_insert()

        for status in ('Pending Approval', 'Approved', 'Rejected', 'Draft', 'Cancelled'):
            fixture('Leave Application', self.company.name, employee=self.employee.name, status=status)
        fixture('Leave Application', self.other.name, employee=self.employee.name, status='Pending Approval')
        fixture('Leave Application', self.company.name, employee=self.employee.name, status='Pending Approval', docstatus=2)
        for status in ('Pending Review', 'Approved', 'Applied'):
            fixture('Employee Profile Change Request', self.company.name, employee=self.employee.name, status=status)
        fixture('Attendance Period', self.company.name, status='Open', to_date=add_days(today(), -1))
        fixture('Attendance Period', self.company.name, status='Open', to_date=add_days(today(), 1))
        fixture('Attendance Period', self.company.name, status='Closed', to_date=add_days(today(), -1))
        reviewer = create_user('HR Manager HRO')
        assign_company(reviewer, self.company)
        frappe.set_user(reviewer.name)
        tasks = {row['label']: row for row in get_pending_tasks(self.company.name)}
        for label in ('Leave requests', 'Profile changes', 'Apply approved profile changes', 'Attendance periods to close'):
            self.assertEqual(tasks[label]['count'], 1, label)
            records = employee_gateway.get_list(tasks[label]['doctype'], filters=tasks[label]['filters'])
            self.assertEqual(len(records), tasks[label]['count'])

    def test_pending_categories_hide_inaccessible_doctypes(self):
        from unittest.mock import patch
        from sr_hrms.api.daily_overview import get_pending_tasks
        with patch('sr_hrms.api.daily_overview.frappe.has_permission', return_value=False):
            self.assertEqual(get_pending_tasks(self.company.name), [])

    def test_missing_setup_checks_effective_assignments(self):
        from sr_hrms.api.daily_overview import get_pending_tasks
        from frappe.utils import add_days
        frappe.set_user(self.hr.name)
        before = {row['label']: row for row in get_pending_tasks(self.company.name)}
        self.assertEqual(before['Missing shift timings']['count'], 1)
        frappe.set_user('Administrator')
        assignment = employee_gateway.get_doc(dict(doctype='Shift Assignment', docstatus=1, name=frappe.generate_hash(length=16),
            company=self.company.name, employee=self.employee.name, status='Active', from_date=add_days(today(), -10), to_date=add_days(today(), -1)))
        assignment.db_insert()
        frappe.set_user(self.hr.name)
        expired = {row['label']: row for row in get_pending_tasks(self.company.name)}
        self.assertEqual(expired['Missing shift timings']['count'], 1)
        frappe.set_user('Administrator')
        frappe.db.set_value('Shift Assignment', assignment.name, 'to_date', None)
        frappe.set_user(self.hr.name)
        after = {row['label']: row for row in get_pending_tasks(self.company.name)}
        self.assertEqual(after['Missing shift timings']['count'], 0)

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Daily Overview")
        self.other = create_company("Other Overview")
        self.user = create_user("Employee HRO")
        self.employee = create_employee(self.company, create_company_masters(self.company), user_id=self.user.name)
        self.hr = create_user("HR User HRO")
        assign_company(self.hr, self.company)
        for company in (self.company, self.other):
            employee_gateway.get_doc({"doctype": "Holiday List", "holiday_list_name": "Calendar " + company.name,
                "company": company.name, "from_date": today(), "to_date": today(),
                "holidays": [{"holiday_date": today(), "description": "Company day", "holiday_type": "Company"}],
            }).insert(ignore_permissions=True)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_employee_calendar_is_company_scoped_and_attendance_denied(self):
        frappe.set_user(self.user.name)
        data = get_holidays()
        self.assertEqual(len(data["holidays"]), 1)
        self.assertEqual(data["holidays"][0]["company"], self.company.name)
        with self.assertRaises(frappe.PermissionError):
            get_holidays(company=self.other.name)
        with self.assertRaises(frappe.PermissionError):
            get_attendance()

    def test_hr_sees_calendar_and_employees_without_records(self):
        frappe.set_user(self.hr.name)
        self.assertEqual(len(get_holidays()["holidays"]), 1)
        rows = get_attendance()["employees"]
        self.assertEqual([row["employee"] for row in rows], [self.employee.name])
        self.assertEqual(rows[0]["status"], "Schedule Missing")
        self.assertEqual(rows[0]["department"], employee_gateway.get_value(
            "Department", self.employee.department, "department_name"))
        with self.assertRaises(frappe.PermissionError):
            get_attendance(company=self.other.name)

    def test_status_does_not_assume_missing_punch_means_absent(self):
        self.assertEqual(display_status(None, None), "Not Yet Checked In")
        automatic = frappe._dict(source="Automatic", attendance_status="Absent", processing_status="Processed")
        self.assertEqual(display_status(automatic, "2026-10-09 09:00:00"), "Checked In")
        self.assertEqual(display_status(automatic, None), "Absent")
        self.assertEqual(display_status(None, None, off_day="Holiday HRO"), "Holiday HRO")
        self.assertEqual(display_status(None, None, leave=frappe._dict(half_day=False)), "On Leave")
        automatic.source = "Manual"
        self.assertEqual(display_status(automatic, "2026-10-09 09:00:00"), "Absent")

    def test_guest_is_denied(self):
        frappe.set_user("Guest")
        with self.assertRaises(frappe.PermissionError):
            get_holidays()

    def test_pages_load_for_authorized_roles(self):
        from frappe.desk.desk_page import get

        frappe.set_user(self.user.name)
        self.assertIn("get_holidays", get("holiday-calendar-hro").script)
        with self.assertRaises(frappe.PermissionError):
            get("todays-attendance-hro")
        frappe.set_user(self.hr.name)
        self.assertIn("get_attendance", get("todays-attendance-hro").script)
        self.assertIn(".attendance-cards", get("todays-attendance-hro").style)
        self.assertIn("get_holidays", get("holiday-calendar-hro").script)

    def test_checkin_is_visible_before_processing(self):
        employee_gateway.get_doc({"doctype": "Employee Checkin", "employee": self.employee.name,
                       "time": today() + " 00:00:00", "log_type": "IN"}).insert(ignore_permissions=True)
        frappe.set_user(self.hr.name)
        row = get_attendance()["employees"][0]
        self.assertEqual(row["status"], "Checked In")
        self.assertIsNotNone(row["first_checkin"])

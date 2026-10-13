import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, get_first_day, today

from sr_hrms.tests.shared.factories import create_company, create_company_masters, create_employee


class TestAttendance(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Attendance HRO")
        self.masters = create_company_masters(self.company)
        self.employee = create_employee(self.company, self.masters)
        self.policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy HRO",
                "policy_name": "Test Standard Policy",
                "company": self.company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        self.shift = frappe.get_doc(
            {
                "doctype": "Shift Type HRO",
                "shift_name": "Test General Shift",
                "company": self.company.name,
                "attendance_policy": self.policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        self.schedule = self._create_schedule("Test Five-Day Week")

    def _create_schedule(self, name):
        working_days = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
        return frappe.get_doc(
            {
                "doctype": "Work Schedule HRO",
                "schedule_name": name,
                "company": self.company.name,
                "schedule_type": "Weekly",
                "cycle_length_weeks": 1,
                "default_shift_type": self.shift.name,
                "schedule_days": [
                    {
                        "cycle_week_number": 1,
                        "day_of_week": day,
                        "is_working_day": int(day in working_days),
                        "shift_type": self.shift.name if day in working_days else None,
                        "expected_working_hours": 8 if day in working_days else 0,
                    }
                    for day in (
                        "Monday",
                        "Tuesday",
                        "Wednesday",
                        "Thursday",
                        "Friday",
                        "Saturday",
                        "Sunday",
                    )
                ],
            }
        ).insert(ignore_permissions=True)

    def test_five_day_schedule_has_two_weekly_offs(self):
        working = [row.day_of_week for row in self.schedule.schedule_days if row.is_working_day]
        weekly_offs = [row.day_of_week for row in self.schedule.schedule_days if not row.is_working_day]
        self.assertEqual(working, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
        self.assertEqual(weekly_offs, ["Saturday", "Sunday"])

    def test_overlapping_work_schedule_assignment_is_rejected(self):
        frappe.get_doc(
            {
                "doctype": "Work Schedule Assignment HRO",
                "employee": self.employee.name,
                "work_schedule": self.schedule.name,
                "from_date": today(),
                "status": "Active",
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Work Schedule Assignment HRO",
                    "employee": self.employee.name,
                    "work_schedule": self.schedule.name,
                    "from_date": add_days(today(), 1),
                    "status": "Active",
                }
            ).insert(ignore_permissions=True)

    def test_cross_company_shift_is_rejected(self):
        other_company = create_company("Other Attendance HRO")
        other_policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy HRO",
                "policy_name": "Other Policy",
                "company": other_company.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        other_shift = frappe.get_doc(
            {
                "doctype": "Shift Type HRO",
                "shift_name": "Other Shift",
                "company": other_company.name,
                "attendance_policy": other_policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Shift Assignment HRO",
                    "employee": self.employee.name,
                    "shift_type": other_shift.name,
                    "from_date": today(),
                }
            ).insert(ignore_permissions=True)

    def test_one_attendance_per_employee_and_date(self):
        values = {
            "doctype": "Attendance HRO",
            "employee": self.employee.name,
            "attendance_date": today(),
            "attendance_status": "Present",
            "source": "Manual",
            "processing_status": "Processed",
        }
        frappe.get_doc(values).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(values).insert(ignore_permissions=True)

    def test_checkin_title_displays_time_and_log_type(self):
        checkin = frappe.get_doc(
            {
                "doctype": "Employee Checkin HRO",
                "employee": self.employee.name,
                "time": f"{today()} 09:05:00",
                "log_type": "IN",
                "source": "Manual",
            }
        ).insert(ignore_permissions=True)
        self.assertIn("09:05", checkin.checkin_title)
        self.assertTrue(checkin.checkin_title.endswith("- IN"))

    def test_closed_period_blocks_attendance(self):
        frappe.get_doc({"doctype": "Attendance HRO", "employee": self.employee.name,
                        "attendance_date": today(), "attendance_status": "Present", "source": "Manual",
                        "processing_status": "Processed"}).insert()
        frappe.get_doc({"doctype": "Work Schedule Assignment HRO", "employee": self.employee.name,
                        "work_schedule": self.schedule.name, "from_date": get_first_day(today())}).insert()
        period = frappe.get_doc(
            {
                "doctype": "Attendance Period HRO",
                "period_name": "Test Current Period",
                "company": self.company.name,
                "from_date": today(),
                "to_date": today(),
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Attendance Processing Log HRO",
                "company": self.company.name,
                "from_date": period.from_date,
                "to_date": period.to_date,
                "trigger_type": "Manual",
                "status": "Completed",
                "started_on": frappe.utils.now_datetime(),
                "completed_on": frappe.utils.now_datetime(),
            }
        ).insert(ignore_permissions=True)
        period.close_period()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc({"doctype": "Employee Checkin HRO", "employee": self.employee.name,
                            "time": f"{today()} 18:00:00", "log_type": "OUT"}).insert()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(
                {
                    "doctype": "Attendance HRO",
                    "employee": self.employee.name,
                    "attendance_date": today(),
                    "attendance_status": "Present",
                    "source": "Manual",
                    "processing_status": "Processed",
                }
            ).insert(ignore_permissions=True)

    def test_period_close_blocks_pending_request_and_reopen_requires_reason(self):
        frappe.get_doc({"doctype": "Attendance HRO", "employee": self.employee.name,
                        "attendance_date": today(), "attendance_status": "Present", "source": "Manual",
                        "processing_status": "Processed"}).insert()
        frappe.get_doc({"doctype": "Work Schedule Assignment HRO", "employee": self.employee.name,
                        "work_schedule": self.schedule.name, "from_date": get_first_day(today())}).insert()
        request = frappe.get_doc(
            {
                "doctype": "Attendance Request HRO",
                "employee": self.employee.name,
                "request_type": "Work From Home",
                "from_date": today(),
                "to_date": today(),
                "reason": "Pending request close test",
            }
        ).insert(ignore_permissions=True)
        request.submit_for_approval()
        period = frappe.get_doc(
            {
                "doctype": "Attendance Period HRO",
                "period_name": "Pending Request Period",
                "company": self.company.name,
                "from_date": today(),
                "to_date": today(),
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Attendance Processing Log HRO",
                "company": self.company.name,
                "from_date": period.from_date,
                "to_date": period.to_date,
                "trigger_type": "Manual",
                "status": "Completed",
                "started_on": frappe.utils.now_datetime(),
                "completed_on": frappe.utils.now_datetime(),
            }
        ).insert(ignore_permissions=True)

        with self.assertRaises(frappe.ValidationError):
            period.close_period()
        request.reload()
        request.reject("Request not approved")
        period.close_period()
        with self.assertRaises(frappe.ValidationError):
            period.reopen_period()
        period.reopen_period("Approved attendance correction")
        self.assertEqual(period.status, "Reopened")

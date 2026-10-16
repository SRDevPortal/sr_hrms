import unittest
from unittest.mock import patch

import frappe
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, getdate, today

from sr_hrms.services.transfer import execute_transfer
from sr_hrms.tests.shared.factories import (
    assign_company,
    create_company,
    create_company_masters,
    create_employee,
    create_user,
)


@unittest.skip("Multi-company transfers were removed; test_single_company verifies rejection.")
class TestEmployeeCompanyTransfer(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.source = create_company("Source")
        self.destination = create_company("Destination")
        self.source_masters = create_company_masters(self.source)
        self.destination_masters = create_company_masters(self.destination)
        self.employee = create_employee(self.source, self.source_masters, employee_code="SRC-001")
        self.source_manager = create_user("HR Manager HRO")
        self.destination_manager = create_user("HR Manager HRO")
        assign_company(self.source_manager, self.source)
        assign_company(self.destination_manager, self.destination)

    def tearDown(self):
        frappe.set_user("Administrator")

    def _new_transfer(self):
        frappe.set_user(self.source_manager.name)
        return frappe.get_doc(
            {
                "doctype": "Employee Transfer",
                "employee": self.employee.name,
                "destination_company": self.destination.name,
                "destination_employee_code": "DST-001",
                "effective_date": today(),
                "reason": "Group restructuring",
                "new_department": self.destination_masters.department.name,
                "new_designation": self.destination_masters.designation.name,
                "new_work_location": self.destination_masters.location.name,
                "new_employee_grade": self.destination_masters.grade.name,
                "new_employment_type": self.destination_masters.employment_type.name,
            }
        ).insert()

    def test_dual_approval_and_atomic_execution(self):
        assignment = self._source_schedule_assignment()
        transfer = self._new_transfer()
        transfer.submit_for_destination_approval()

        frappe.set_user(self.destination_manager.name)
        transfer.reload()
        with patch("frappe.enqueue"):
            transfer.approve_destination()

        frappe.set_user("Administrator")
        execute_transfer(transfer.name)
        transfer.reload()
        self.employee.reload()

        self.assertEqual(transfer.status, "Completed")
        self.assertEqual(self.employee.company, self.destination.name)
        self.assertEqual(self.employee.employee_code, "DST-001")
        self.assertEqual(len(self.employee.company_history), 1)
        self.assertEqual(self.employee.company_history[0].company, self.source.name)
        assignment.reload()
        self.assertEqual(assignment.to_date, getdate(add_days(today(), -1)))
        # Desk serializes immutable history dates as strings. A legitimate
        # destination-manager contact edit must still save after a transfer.
        frappe.set_user(self.destination_manager.name)
        payload = frappe.get_doc(frappe.parse_json(frappe.as_json(self.employee)))
        payload.personal_email = "r5-contact@example.invalid"
        payload.company_history[0].confirmation_date = ""
        payload.save()
        self.assertEqual(payload.personal_email, "r5-contact@example.invalid")
        payload = frappe.get_doc(frappe.parse_json(frappe.as_json(payload)))
        payload.company_history[0].from_date = add_days(payload.company_history[0].from_date, 1)
        with self.assertRaises(frappe.ValidationError):
            payload.save()

    def test_execution_conflict_rolls_back(self):
        transfer = self._new_transfer()
        transfer.submit_for_destination_approval()
        frappe.set_user(self.destination_manager.name)
        transfer.reload()
        with patch("frappe.enqueue"):
            transfer.approve_destination()

        frappe.set_user("Administrator")
        create_employee(
            self.destination,
            self.destination_masters,
            employee_code=transfer.destination_employee_code,
        )
        execute_transfer(transfer.name)
        transfer.reload()
        self.employee.reload()

        self.assertEqual(transfer.status, "Execution Failed")
        self.assertEqual(self.employee.company, self.source.name)
        self.assertEqual(len(self.employee.company_history), 0)

    def test_destination_rejection_requires_reason_and_keeps_employee(self):
        transfer = self._new_transfer()
        transfer.submit_for_destination_approval()
        frappe.set_user(self.destination_manager.name)
        transfer.reload()
        with self.assertRaises(frappe.ValidationError):
            transfer.reject()
        transfer.reject("Destination position is unavailable")

        transfer.reload()
        self.employee.reload()
        self.assertEqual(transfer.status, "Rejected")
        self.assertEqual(self.employee.company, self.source.name)

    def _source_schedule_assignment(self):
        policy = frappe.get_doc(
            {
                "doctype": "Attendance Policy",
                "policy_name": f"Transfer Policy {frappe.generate_hash(length=5)}",
                "company": self.source.name,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
            }
        ).insert(ignore_permissions=True)
        shift = frappe.get_doc(
            {
                "doctype": "Shift Type",
                "shift_name": f"Transfer Shift {frappe.generate_hash(length=5)}",
                "company": self.source.name,
                "attendance_policy": policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
            }
        ).insert(ignore_permissions=True)
        schedule = frappe.get_doc(
            {
                "doctype": "Work Schedule",
                "schedule_name": f"Transfer Schedule {frappe.generate_hash(length=5)}",
                "company": self.source.name,
                "cycle_length_weeks": 1,
                "default_shift_type": shift.name,
                "schedule_days": [
                    {
                        "cycle_week_number": 1,
                        "day_of_week": day,
                        "is_working_day": int(day not in {"Saturday", "Sunday"}),
                        "shift_type": shift.name if day not in {"Saturday", "Sunday"} else None,
                        "expected_working_hours": 8 if day not in {"Saturday", "Sunday"} else 0,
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
        return frappe.get_doc(
            {
                "doctype": "Work Schedule Assignment",
                "employee": self.employee.name,
                "work_schedule": schedule.name,
                "from_date": add_days(today(), -30),
                "status": "Active",
            }
        ).insert(ignore_permissions=True)

"""Exercise the JSON document boundary used by Desk, not only DB-loaded docs."""
import json
from unittest.mock import patch

import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.tests.shared.base import FrappeTestCase
from frappe.utils import add_days, today

from sr_hrms.tests.shared.factories import (
    assign_company, create_company, create_company_masters, create_employee, create_user,
    create_comp_off_attendance, create_comp_off_schedule,
)


class TestBrowserWorkflows(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.company = create_company("Browser Workflow")
        self.user = create_user("Employee HRO")
        self.employee = create_employee(self.company, create_company_masters(self.company), user_id=self.user.name)
        self.manager = create_user("HR HRO")
        assign_company(self.manager, self.company)

    def tearDown(self):
        frappe.set_user("Administrator")

    def browser_doc(self, doc):
        return employee_gateway.get_doc(json.loads(frappe.as_json(employee_gateway.get_doc(doc.doctype, doc.name))))

    def request(self, doctype):
        frappe.set_user(self.user.name)
        values = dict(doctype=doctype, employee=self.employee.name, reason="Browser regression")
        if doctype == "Attendance Request":
            values.update(request_type="Work From Home", from_date=today(), to_date=today())
        elif doctype == "Attendance Regularization":
            values.update(request_type="Missing OUT", attendance_date=add_days(today(), -1),
                          requested_in_time=f"{add_days(today(), -1)} 09:00:00", requested_out_time=f"{add_days(today(), -1)} 18:00:00")
        else:
            values.update(work_date=today(), comp_off_days=1)
        doc = employee_gateway.get_doc(values).insert()
        self.browser_doc(doc).submit_for_approval()
        return self.browser_doc(doc)

    def test_json_approval_dates_and_datetimes(self):
        # The comp-off request is for today; yesterday is only the regularization
        # date. Deriving the off-day from yesterday makes this fail on Mondays.
        create_comp_off_schedule(self.employee, today())
        assignment = employee_gateway.get_value("Work Schedule Assignment",
            {"employee": self.employee.name, "status": "Active"}, "name")
        employee_gateway.set_value("Work Schedule Assignment", assignment,
            "from_date", add_days(today(), -1))
        attendance = create_comp_off_attendance(self.employee)
        schedule = employee_gateway.get_value("Work Schedule Assignment",
            {"employee": self.employee.name, "status": "Active"}, "work_schedule")
        employee_gateway.set_value("Work Schedule", schedule, "default_shift_type", attendance.shift_type)
        for doctype in ("Attendance Request", "Attendance Regularization", "Holiday Work Request"):
            with self.subTest(doctype=doctype):
                doc = self.request(doctype)
                frappe.set_user(self.manager.name)
                with patch("frappe.enqueue"):
                    doc.approve()
                expected_status = "Applied" if doctype == "Attendance Regularization" else "Approved"
                self.assertEqual(employee_gateway.get_value(doctype, doc.name, "status"), expected_status)
                if doctype == "Attendance Regularization":
                    applied = employee_gateway.get_value("Attendance",
                        {"employee": self.employee.name, "attendance_date": add_days(today(), -1)},
                        "regularization_request")
                    self.assertEqual(applied, doc.name)
                if doctype == "Holiday Work Request":
                    self.assertTrue(doc.comp_off_ledger_entry)
                    self.browser_doc(doc).cancel_request("Regression reversal")
                    self.assertEqual(employee_gateway.get_value(doctype, doc.name, "status"), "Cancelled")

    def test_json_rejection_and_pending_cancellation(self):
        for doctype in ("Attendance Request", "Attendance Regularization", "Holiday Work Request"):
            doc = self.request(doctype)
            frappe.set_user(self.manager.name)
            doc.reject("Regression rejection")
            self.assertEqual(employee_gateway.get_value(doctype, doc.name, "status"), "Rejected")
        doc = self.request("Holiday Work Request")
        doc.cancel_request("Employee HRO withdraws pending request")
        self.assertEqual(employee_gateway.get_value(doc.doctype, doc.name, "status"), "Cancelled")

    def test_json_tampering_still_rejected(self):
        for doctype, field in (("Attendance Request", "to_date"),
                               ("Attendance Regularization", "requested_out_time"),
                               ("Holiday Work Request", "work_date")):
            doc = self.request(doctype)
            frappe.set_user(self.manager.name)
            doc.set(field, f"{today()} 19:00:00" if field == "requested_out_time" else add_days(today(), 1))
            with self.assertRaises(frappe.ValidationError), patch("frappe.enqueue"):
                doc.approve()
            self.assertEqual(employee_gateway.get_value(doctype, doc.name, "status"), "Pending Approval")

    def test_employee_cannot_approve_json_payload(self):
        doc = self.request("Attendance Request")
        with self.assertRaises(frappe.PermissionError):
            doc.approve()

"""Native leave allocation, approval, attendance and cancellation integration.

Standalone local transaction; all generated records are rolled back.
Does not assert parity for the custom paid/unpaid split or comp-off workflows.
"""
from unittest.mock import patch

import frappe

from sr_hrms.services.native_employee import require_local_admin, save_employee
from sr_hrms.setup.native_employee_test_fixtures import employment_masters


def run():
    require_local_admin()
    company = frappe.conf.sr_hrms_company
    token = "Native Leave " + frappe.generate_hash(length=8)
    checks = []
    employee = None

    def insert(doctype, **values):
        return frappe.get_doc(dict(doctype=doctype, **values)).insert()

    try:
        with patch.object(frappe, "sendmail"), patch.object(frappe, "enqueue"):
            masters, links = employment_masters(company)
            person = save_employee(dict(first_name="Native", last_name="Leave Test",
                employee_code="NL-" + frappe.generate_hash(length=8), company="ui-company",
                status="Active", gender="Male", date_of_birth="1990-01-01",
                current_company_joining_date="2026-09-01", **masters),
                {("Company", "ui-company"): company, **links})
            employee = person["name"]
            holiday = insert("Holiday List", holiday_list_name=token,
                from_date="2026-09-01", to_date="2026-09-30",
                holidays=[dict(holiday_date="2026-09-06", description="Weekly Off", weekly_off=1)])
            person = frappe.get_doc("Employee", employee)
            person.holiday_list = holiday.name
            person.save()
            leave_type = insert("Leave Type", leave_type_name=token,
                max_leaves_allowed=30, is_carry_forward=0, include_holiday=0)
            allocation = insert("Leave Allocation", employee=employee, leave_type=leave_type.name,
                from_date="2026-09-01", to_date="2026-09-30", new_leaves_allocated=2)
            allocation.submit()
            checks.append("standard_leave_allocation_submitted")
            application = insert("Leave Application", employee=employee, company=company,
                leave_type=leave_type.name, from_date="2026-09-15", to_date="2026-09-15",
                description="Synthetic paid leave", status="Open", posting_date="2026-09-15")
            assert application.docstatus == 0 and application.total_leave_days == 1
            application.status = "Approved"
            application.submit()
            assert application.docstatus == 1
            attendance = frappe.db.get_value("Attendance", {"employee": employee,
                "attendance_date": "2026-09-15", "docstatus": 1}, ["name", "status"], as_dict=True)
            assert attendance and attendance.status == "On Leave"
            checks.append("approval_creates_submitted_on_leave_attendance")
            ledger = frappe.get_all("Leave Ledger Entry", filters={"transaction_type": "Leave Application",
                "transaction_name": application.name, "docstatus": 1}, fields=["leaves", "from_date", "to_date"])
            # Backdated leave also creates a compensating entry on allocation
            # expiry. Check the application debit on its own effective date.
            assert sum(row.leaves for row in ledger if str(row.from_date) == "2026-09-15") == -1
            checks.append("approval_debits_native_leave_ledger")
            application.cancel()
            assert frappe.db.get_value("Attendance", attendance.name, "docstatus") == 2
            assert not frappe.db.exists("Leave Ledger Entry", {"transaction_type": "Leave Application",
                "transaction_name": application.name, "docstatus": 1})
            checks.append("cancellation_reverses_attendance_and_ledger")
    finally:
        frappe.db.rollback()
        frappe.clear_cache()
    assert not employee or not frappe.db.exists("Employee", employee)
    return dict(checks=checks, passed=len(checks), rollback_verified=True,
                ui_switched=False, custom_paid_unpaid_split_verified=False)

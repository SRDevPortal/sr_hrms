from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime

from sr_hrms.services.attendance.rules import (
    ensure_period_is_open,
    set_employee_details,
    validate_attendance_date,
    validate_company_link,
    validate_employee_immutable,
)


class Rules(Document):
    def before_validate(self):
        set_employee_details(self, self.attendance_date)

    def validate(self):
        validate_employee_immutable(self)
        validate_attendance_date(self.employee, self.attendance_date)
        ensure_period_is_open(self.company, self.attendance_date)
        for fieldname, doctype in (
            ("shift_type", "Shift Type"),
            ("work_schedule", "Work Schedule"),
            ("processing_log", "Attendance Processing Log"),
        ):
            validate_company_link(self, fieldname, doctype)
        self._validate_checkins()
        self._validate_duplicate()
        old = self.get_doc_before_save()
        if old and any(old.get(f) != self.get(f) for f in ("working_hours", "attendance_status", "shift_type")):
            if frappe.db.exists("Holiday Work Request", {"employee": self.employee,
                    "work_date": self.attendance_date, "status": "Approved"}):
                frappe.throw(_("Cancel or reverse the approved holiday-work benefit before changing its attendance."))
        if (self.working_hours or 0) < 0 or (self.overtime_minutes or 0) < 0:
            frappe.throw(_("Working hours and overtime cannot be negative."))

    def on_update(self):
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        sync_attendance_benefit(self)

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Attendance records cannot be deleted."), frappe.PermissionError)

    def _validate_checkins(self):
        if self.first_checkin and self.last_checkout:
            first_time = frappe.db.get_value("Employee Checkin", self.first_checkin, "time")
            last_time = frappe.db.get_value("Employee Checkin", self.last_checkout, "time")
            if first_time and last_time and get_datetime(first_time) > get_datetime(last_time):
                frappe.throw(_("First Check-in cannot be after Last Check-out."))
        for fieldname in ("first_checkin", "last_checkout"):
            value = self.get(fieldname)
            if not value:
                continue
            row = frappe.db.get_value("Employee Checkin", value, ["employee", "company"], as_dict=True)
            if not row or row.employee != self.employee or row.company != self.company:
                frappe.throw(
                    _("{0} must belong to this employee and company.").format(self.meta.get_label(fieldname))
                )

    def _validate_duplicate(self):
        duplicate = frappe.db.exists(
            "Attendance",
            {
                "employee": self.employee,
                "attendance_date": self.attendance_date,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("Attendance already exists for this employee and date."))

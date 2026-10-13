import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    clean_label,
    validate_company_immutable,
    validate_company_link,
)


class WorkScheduleHRO(Document):
    def before_validate(self):
        self.schedule_name = clean_label(self.schedule_name)

    def validate(self):
        validate_company_immutable(self)
        validate_company_link(self, "default_shift_type", "Shift Type HRO")
        validate_company_link(self, "holiday_list", "Holiday List HRO")
        duplicate = frappe.db.exists(
            "Work Schedule HRO",
            {
                "company": self.company,
                "schedule_name": self.schedule_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("Work Schedule HRO already exists in this company."))
        if not 1 <= (self.cycle_length_weeks or 0) <= 6:
            frappe.throw(_("Cycle Length must be between 1 and 6 weeks."))

        seen = set()
        has_working_day = False
        for row in self.schedule_days:
            if not 1 <= (row.cycle_week_number or 0) <= self.cycle_length_weeks:
                frappe.throw(_("Schedule row {0}: invalid cycle week number.").format(row.idx))
            key = (row.cycle_week_number, row.day_of_week)
            if key in seen:
                frappe.throw(_("Schedule contains a duplicate cycle week and day."))
            seen.add(key)
            if row.is_working_day:
                has_working_day = True
                if (row.expected_working_hours or 0) <= 0:
                    frappe.throw(_("Working schedule rows require Expected Working Hours."))
            else:
                row.expected_working_hours = 0
                row.shift_type = None
            if row.shift_type:
                company = frappe.db.get_value("Shift Type HRO", row.shift_type, "company")
                if company != self.company:
                    frappe.throw(
                        _("Schedule row {0}: Shift Type HRO belongs to another company.").format(row.idx)
                    )
        if not has_working_day:
            frappe.throw(_("Work Schedule HRO must contain at least one working day."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Work Schedules cannot be deleted; disable them instead."), frappe.PermissionError)

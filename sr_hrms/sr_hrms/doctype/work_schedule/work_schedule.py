from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    clean_label,
    validate_company_immutable,
    validate_company_link,
)


class WorkSchedule(Document):
    def before_validate(self):
        self.schedule_name = clean_label(self.schedule_name)

    def validate(self):
        validate_company_immutable(self)
        old = self.get_doc_before_save()
        if old and (old.get('weekly_off_mode') or 'Fixed') != (self.get('weekly_off_mode') or 'Fixed') and frappe.db.exists('Work Schedule Assignment',{'work_schedule':self.name}):
            frappe.throw('Create a new dated schedule assignment to change Fixed/Rotational mode; assigned history must remain unchanged.')
        validate_company_link(self, "default_shift_type", "Shift Type")
        validate_company_link(self, "holiday_list", "Holiday List")
        duplicate = frappe.db.exists(
            "Work Schedule",
            {
                "company": self.company,
                "schedule_name": self.schedule_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("Work Schedule already exists in this company."))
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
                company = frappe.db.get_value("Shift Type", row.shift_type, "company")
                if company != self.company:
                    frappe.throw(
                        _("Schedule row {0}: Shift Type belongs to another company.").format(row.idx)
                    )
        if not has_working_day:
            frappe.throw(_("Work Schedule must contain at least one working day."))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Work Schedules cannot be deleted; disable them instead."), frappe.PermissionError)

import frappe
from frappe import _
from frappe.utils import get_time

from sr_hrms.sr_hrms.doctype.company_master import CompanyMaster
from sr_hrms.services.attendance.rules import clean_label, validate_company_link


class ShiftTypeHRO(CompanyMaster):
    master_label_field = "shift_name"

    def before_validate(self):
        self.shift_name = clean_label(self.shift_name)
        if self.start_time and self.end_time:
            self.is_overnight_shift = int(get_time(self.end_time) <= get_time(self.start_time))

    def validate(self):
        super().validate()
        if self.start_time and self.end_time and get_time(self.start_time) == get_time(self.end_time):
            frappe.throw(_("Shift Start Time and End Time cannot be the same."))
        if (self.begin_checkin_before_shift_minutes or 0) < 0 or (
            self.allow_checkin_after_shift_minutes or 0
        ) < 0:
            frappe.throw(_("Shift check-in window values cannot be negative."))
        validate_company_link(self, "attendance_policy", "Attendance Policy HRO")

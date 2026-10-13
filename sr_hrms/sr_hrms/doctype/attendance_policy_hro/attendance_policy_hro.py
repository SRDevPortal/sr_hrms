import frappe
from frappe import _

from sr_hrms.sr_hrms.doctype.company_master import CompanyMaster


class AttendancePolicyHRO(CompanyMaster):
    master_label_field = "policy_name"

    def validate(self):
        super().validate()
        if not 0 <= (self.full_day_work_percentage or 0) <= 100:
            frappe.throw(_("Working Time Required for Full Day must be between 0 and 100 percent."))
        numeric_fields = (
            "minimum_hours_present",
            "minimum_hours_half_day",
            "late_entry_grace_minutes",
            "early_exit_grace_minutes",
            "minimum_overtime_minutes",
        )
        if any((self.get(fieldname) or 0) < 0 for fieldname in numeric_fields):
            frappe.throw(_("Attendance HRO policy values cannot be negative."))
        if (self.minimum_hours_present or 0) <= 0:
            frappe.throw(_("Minimum Hours for Present must be greater than zero."))
        if (self.minimum_hours_half_day or 0) > (self.minimum_hours_present or 0):
            frappe.throw(_("Minimum Hours for Half Day cannot exceed Present hours."))

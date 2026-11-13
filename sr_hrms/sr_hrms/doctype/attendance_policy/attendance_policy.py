import frappe
from frappe import _

from sr_hrms.sr_hrms.doctype.company_master import CompanyMaster


class AttendancePolicy(CompanyMaster):
    master_label_field = "policy_name"

    def validate(self):
        super().validate()
        if self.get('duration_comparison') not in (None, '', 'Legacy rounding', 'Exact duration'):
            frappe.throw(_('Choose Legacy rounding or Exact duration.'))
        if not 0 <= (self.full_day_work_percentage or 0) <= 100:
            frappe.throw(_("Working Time Required for Full Day must be between 0 and 100 percent."))
        if self.get('half_day_before_short_leave') and (self.full_day_work_percentage or (self.minimum_hours_half_day or 0) <= 0):
            frappe.throw(_('Half-day priority requires fixed-hour mode (percentage 0) and positive half-day hours.'))
        numeric_fields = (
            "minimum_hours_present",
            "minimum_hours_half_day",
            "late_entry_grace_minutes",
            "early_exit_grace_minutes",
            "minimum_overtime_minutes",
        )
        if any((self.get(fieldname) or 0) < 0 for fieldname in numeric_fields):
            frappe.throw(_("Attendance policy values cannot be negative."))
        if (self.minimum_hours_present or 0) <= 0:
            frappe.throw(_("Minimum Hours for Present must be greater than zero."))
        if (self.minimum_hours_half_day or 0) > (self.minimum_hours_present or 0):
            frappe.throw(_("Minimum Hours for Half Day cannot exceed Present hours."))
        from sr_hrms.services.policy_math import number
        try:
            maximum = number(self.get('maximum_half_day_hours') or 0)
            if maximum < 0 or maximum > 24:
                raise ValueError()
            if maximum:
                if (self.full_day_work_percentage or not number(self.minimum_hours_half_day) <= maximum
                        < number(self.minimum_hours_present) <= 24):
                    raise ValueError()
        except (ValueError, ArithmeticError):
            frappe.throw('Half-day maximum requires fixed-hour mode (percentage 0), finite hours, and half-day minimum <= maximum < full-day minimum <= 24.')
        if self.get('half_day_gap_treatment') not in (None, '', 'HR Review', 'Half Day', 'Absent'):
            frappe.throw('Choose HR Review, Half Day or Absent for hours between the thresholds.')

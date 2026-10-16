"""Existing punch rules on the standard HRMS Employee Checkin controller."""
from hrms.hr.doctype.employee_checkin.employee_checkin import EmployeeCheckin
from frappe.utils import get_datetime
from sr_hrms.services.checkin_rules import CheckinRules, make_checkin_title


class NativeCheckin(CheckinRules, EmployeeCheckin):
    def before_validate(self):
        CheckinRules.before_validate(self)
        # Keep the original precision. Flooring two server-timed requests to
        # one second can turn a valid ordered IN/OUT pair into equal times.
        self.time = get_datetime(self.time)
        self.checkin_title = make_checkin_title(self.time, self.log_type)

    def validate(self):
        CheckinRules.validate(self)
        EmployeeCheckin.validate(self)

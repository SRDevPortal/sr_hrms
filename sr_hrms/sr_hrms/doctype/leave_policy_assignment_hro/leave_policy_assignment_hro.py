from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    validate_company_link,
    validate_date_range,
    validate_employee_immutable,
    validate_no_assignment_overlap,
)
from sr_hrms.services.leave import set_leave_employee_details


class LeavePolicyAssignmentHRO(Document):
    def before_validate(self):
        set_leave_employee_details(self)

    def validate(self):
        validate_employee_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        validate_company_link(self, "leave_policy", "Leave Policy HRO")
        validate_no_assignment_overlap(self)

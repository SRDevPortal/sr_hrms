from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    set_employee_details,
    validate_company_link,
    validate_date_range,
    validate_employee_immutable,
    validate_no_assignment_overlap,
)


class WorkScheduleAssignmentHRO(Document):
    def before_validate(self):
        set_employee_details(self)

    def validate(self):
        validate_employee_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        validate_company_link(self, "work_schedule", "Work Schedule HRO")
        validate_no_assignment_overlap(self)

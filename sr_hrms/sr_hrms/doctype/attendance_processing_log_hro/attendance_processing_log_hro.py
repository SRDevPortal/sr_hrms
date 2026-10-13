import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    get_employee_company_on_date,
    validate_company_immutable,
    validate_date_range,
)


class AttendanceProcessingLogHRO(Document):
    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        counts = (
            self.total_employees or 0,
            self.successful_count or 0,
            self.skipped_count or 0,
            self.failed_count or 0,
        )
        if any(value < 0 for value in counts):
            frappe.throw(_("Attendance HRO processing counts cannot be negative."))
        if sum(counts[1:]) > counts[0]:
            frappe.throw(_("Successful, skipped, and failed counts cannot exceed Total Employees."))
        for row in self.processing_errors:
            company = get_employee_company_on_date(row.employee, row.attendance_date)
            if company != self.company:
                frappe.throw(_("Processing error row {0} belongs to another company.").format(row.idx))

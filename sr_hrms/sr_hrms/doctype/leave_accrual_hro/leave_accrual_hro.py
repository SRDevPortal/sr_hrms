import frappe
from frappe.model.document import Document
from frappe.utils import getdate


class LeaveAccrualHRO(Document):
    def before_validate(self):
        self.employee_name = frappe.db.get_value('Employee HRO', self.employee, 'full_name')
        leave_type = frappe.db.get_value('Leave Allocation HRO', self.allocation, 'leave_type')
        self.leave_type_name = frappe.db.get_value('Leave Type HRO', leave_type, 'leave_type_name') if leave_type else None
        self.earned_month = getdate(self.posting_date).strftime('%B %Y') if self.posting_date else None

    def validate(self):
        if not self.is_new() or not self.flags.accrual_service:
            frappe.throw("Monthly leave credits are created only by the accrual service.")

    def on_trash(self):
        frappe.throw("Monthly leave credits are audit records and cannot be deleted.")

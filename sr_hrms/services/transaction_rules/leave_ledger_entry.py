from sr_hrms.single_company import is_admin
import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import validate_company_link, validate_employee_immutable
from sr_hrms.services.leave import set_leave_employee_details


class Rules(Document):
    def before_validate(self):
        set_leave_employee_details(self)

    def validate(self):
        validate_employee_immutable(self)
        validate_company_link(self, "leave_type", "Leave Type")
        if self.allocation:
            validate_company_link(self, "allocation", "Leave Allocation")
        if not self.leaves:
            frappe.throw(_("Leaves cannot be zero."))

    def on_update(self):
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.as_dict() != self.as_dict():
            frappe.throw(_("Leave Ledger Entries are immutable."))

    def on_trash(self):
        if not is_admin():
            frappe.throw(_("Leave Ledger Entries cannot be deleted."), frappe.PermissionError)

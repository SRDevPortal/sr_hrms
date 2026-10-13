import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sr_hrms.services.attendance.rules import set_employee_details, validate_employee_immutable


class CompOffLedgerEntryHRO(Document):
    def before_validate(self):
        set_employee_details(self)

    def validate(self):
        validate_employee_immutable(self)
        if (self.comp_off_days or 0) <= 0:
            frappe.throw(_("Comp-off days must be greater than zero."))
        if self.transaction_type == "Earned" and not self.expiry_date:
            frappe.throw(_("Expiry Date is required for earned comp-off."))
        if self.expiry_date and self.work_date and getdate(self.expiry_date) < getdate(self.work_date):
            frappe.throw(_("Expiry Date cannot be before Work Date."))

    def on_update_after_submit(self):
        frappe.throw(_("Comp Off Ledger Entries are immutable."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Comp Off Ledger Entries cannot be deleted."), frappe.PermissionError)

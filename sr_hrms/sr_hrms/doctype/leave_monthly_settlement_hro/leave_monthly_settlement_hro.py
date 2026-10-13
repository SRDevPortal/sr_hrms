import frappe
from frappe.model.document import Document
from sr_hrms.services.leave_settlement import service_write, cancel_settlement

class LeaveMonthlySettlementHRO(Document):
    def validate(self):
        if not service_write.get(): frappe.throw("Use monthly settlement actions to create or reverse records.", frappe.PermissionError)
    def on_trash(self):
        frappe.throw("Settlement history cannot be deleted.")
    @frappe.whitelist(methods=["POST"])
    def cancel_settlement(self, reason):
        cancel_settlement(self.name, reason)

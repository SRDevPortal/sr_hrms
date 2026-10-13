import frappe
from frappe import _
from frappe.model.document import Document


class DeviceSyncLogHRO(Document):
    def validate(self):
        device_company = frappe.db.get_value("Attendance Device HRO", self.attendance_device, "company")
        if device_company != self.company:
            frappe.throw(_("Device Sync Log HRO must use the device company."))
        counts = (
            self.total_received or 0,
            self.imported_count or 0,
            self.duplicate_count or 0,
            self.failed_count or 0,
        )
        if any(value < 0 for value in counts):
            frappe.throw(_("Device sync counts cannot be negative."))
        if sum(counts[1:]) > counts[0]:
            frappe.throw(_("Device sync result counts cannot exceed Total Received."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Device Sync Logs cannot be deleted."), frappe.PermissionError)

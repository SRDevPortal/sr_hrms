from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
from datetime import date

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sr_hrms.services.attendance.rules import (
    set_employee_details,
    validate_company_immutable,
    validate_date_range,
    validate_employee_immutable,
)


class EmployeeBiometricMapping(Document):
    def before_validate(self):
        set_employee_details(self)
        self.biometric_user_id = (self.biometric_user_id or "").strip()

    def validate(self):
        validate_employee_immutable(self)
        validate_company_immutable(self)
        validate_date_range(self.valid_from, self.valid_to, "Valid From", "Valid To")
        if not self.biometric_user_id or len(self.biometric_user_id) > 100:
            frappe.throw(_("Biometric User ID must contain 1-100 characters."))
        device = frappe.db.get_value(
            "Attendance Device",
            self.attendance_device,
            ["company", "status"],
            as_dict=True,
        )
        if not device or device.company != self.company:
            frappe.throw(_("Attendance Device must belong to company {0}.").format(self.company))
        if self.status == "Active" and device.status != "Active":
            frappe.throw(_("An active mapping requires an active Attendance Device."))
        self._validate_overlap()

    def _validate_overlap(self):
        if self.status != "Active":
            return
        proposed_start = getdate(self.valid_from)
        proposed_end = getdate(self.valid_to) if self.valid_to else date.max
        rows = frappe.get_all(
            "Employee Biometric Mapping",
            filters={
                "attendance_device": self.attendance_device,
                "biometric_user_id": self.biometric_user_id,
                "status": "Active",
                "name": ["!=", self.name or ""],
            },
            fields=["name", "valid_from", "valid_to"],
            limit_page_length=0,
        )
        for row in rows:
            existing_start = getdate(row.valid_from)
            existing_end = getdate(row.valid_to) if row.valid_to else date.max
            if proposed_start <= existing_end and existing_start <= proposed_end:
                frappe.throw(_("Biometric User ID overlaps with mapping {0}.").format(row.name))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(
                _("Biometric mappings cannot be deleted; mark them Inactive instead."),
                frappe.PermissionError,
            )

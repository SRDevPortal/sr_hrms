from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import re
from hashlib import sha256
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import clean_label, validate_company_immutable


class AttendanceDevice(Document):
    def autoname(self):
        identifier = (self.device_identifier or "").strip().upper()
        company_key = sha256(self.company.encode()).hexdigest()[:12]
        self.name = f"DEV-{identifier}-{company_key}"

    def before_validate(self):
        self.device_name = clean_label(self.device_name)
        self.device_identifier = (self.device_identifier or "").strip().upper()

    def validate(self):
        validate_company_immutable(self)
        if not re.fullmatch(r"[A-Z0-9._-]{1,60}", self.device_identifier or ""):
            frappe.throw(
                _(
                    "Device Identifier must be 1-60 characters using letters, numbers, dot, "
                    "hyphen, or underscore."
                )
            )
        duplicate = frappe.db.exists(
            "Attendance Device",
            {
                "company": self.company,
                "device_identifier": self.device_identifier,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("Device Identifier already exists in this company."))
        if self.work_location:
            company = frappe.db.get_value("Branch", self.work_location, "company")
            if company != self.company:
                frappe.throw(_("Branch must belong to company {0}.").format(self.company))
        if self.integration_user and not frappe.db.get_value("User", self.integration_user, "enabled"):
            frappe.throw(_("Integration User must be enabled."))
        try:
            ZoneInfo(self.time_zone)
        except ZoneInfoNotFoundError:
            frappe.throw(_("Device Time Zone is not a valid IANA time zone."))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(
                _("Attendance Devices cannot be deleted; mark them Inactive instead."),
                frappe.PermissionError,
            )

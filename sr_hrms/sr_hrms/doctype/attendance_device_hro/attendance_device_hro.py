import re
from hashlib import sha256
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import clean_label, validate_company_immutable


class AttendanceDeviceHRO(Document):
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
            "Attendance Device HRO",
            {
                "company": self.company,
                "device_identifier": self.device_identifier,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("Device Identifier already exists in this company."))
        if self.work_location:
            company = frappe.db.get_value("Work Location HRO", self.work_location, "company")
            if company != self.company:
                frappe.throw(_("Work Location HRO must belong to company {0}.").format(self.company))
        if self.integration_user and not frappe.db.get_value("User", self.integration_user, "enabled"):
            frappe.throw(_("Integration User must be enabled."))
        try:
            ZoneInfo(self.time_zone)
        except ZoneInfoNotFoundError:
            frappe.throw(_("Device Time Zone is not a valid IANA time zone."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(
                _("Attendance HRO Devices cannot be deleted; mark them Inactive instead."),
                frappe.PermissionError,
            )

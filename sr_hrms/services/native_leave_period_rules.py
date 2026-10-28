from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime

from sr_hrms.services.attendance.rules import (
    clean_label,
    require_company_hr_manager,
    validate_company_immutable,
    validate_date_range,
)


class LeavePeriodRules(Document):
    def before_validate(self):
        self.period_name = clean_label(self.period_name)

    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        self._validate_overlap()
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Open":
            frappe.throw(_("New Leave Periods must start as Open."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "period_action", False):
            frappe.throw(_("Use the Leave Period actions to change Status."))
        if old_doc and old_doc.status == "Closed" and not getattr(self.flags, "period_action", False):
            protected = ("period_name", "company", "from_date", "to_date")
            if any(old_doc.get(fieldname) != self.get(fieldname) for fieldname in protected):
                frappe.throw(_("A closed Leave Period cannot be edited."))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Leave Periods cannot be deleted."), frappe.PermissionError)

    def _validate_overlap(self):
        for row in frappe.get_all(
            "Leave Period",
            filters={"company": self.company, "name": ["!=", self.name or ""]},
            fields=["name", "from_date", "to_date"],
            limit_page_length=0,
        ):
            overlaps = getdate(self.from_date) <= getdate(row.to_date) and getdate(row.from_date) <= getdate(
                self.to_date
            )
            if overlaps:
                frappe.throw(_("Leave Period overlaps with {0}.").format(row.name))

    @frappe.whitelist(methods=["POST"])
    def close_period(self):
        require_company_hr_manager(self.company)
        if self.status != "Open":
            frappe.throw(_("Only an open Leave Period can be closed."))
        self.flags.period_action = True
        self.status = "Closed"
        self.closed_by = frappe.session.user
        self.closed_on = now_datetime()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reopen_period(self, reason=None):
        require_company_hr_manager(self.company)
        if self.status != "Closed":
            frappe.throw(_("Only a closed Leave Period can be reopened."))
        if not reason:
            frappe.throw(_("Reopening Reason is required."))
        self.flags.period_action = True
        self.status = "Open"
        self.reopened_by = frappe.session.user
        self.reopened_on = now_datetime()
        self.reopening_reason = reason
        self.save(ignore_permissions=True)

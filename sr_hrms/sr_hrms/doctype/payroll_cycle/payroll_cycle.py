from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    clean_label,
    validate_company_immutable,
    validate_date_range,
)


class PayrollCycle(Document):
    def before_validate(self):
        self.period_name = clean_label(self.period_name)

    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        duplicate = frappe.db.exists(
            "Payroll Cycle",
            {
                "company": self.company,
                "period_name": self.period_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(
                _("Payroll Cycle {0} already exists in company {1}.").format(self.period_name, self.company)
            )

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Payroll Periods cannot be deleted; close them instead."), frappe.PermissionError)

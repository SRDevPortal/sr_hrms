import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    clean_label,
    validate_company_immutable,
    validate_date_range,
)


class PayrollPeriodHRO(Document):
    def before_validate(self):
        self.period_name = clean_label(self.period_name)

    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        duplicate = frappe.db.exists(
            "Payroll Period HRO",
            {
                "company": self.company,
                "period_name": self.period_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(
                _("Payroll Period HRO {0} already exists in company {1}.").format(self.period_name, self.company)
            )

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Payroll Periods cannot be deleted; close them instead."), frappe.PermissionError)

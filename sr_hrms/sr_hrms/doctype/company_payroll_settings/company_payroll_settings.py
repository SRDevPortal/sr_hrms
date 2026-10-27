from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import validate_company_immutable


class CompanyPayrollSettings(Document):
    def before_validate(self):
        if self.company and not self.currency:
            self.currency = frappe.db.get_value("Company", self.company, "default_currency") or "INR"

    def validate(self):
        validate_company_immutable(self)
        if frappe.db.exists(
            "Company Payroll Settings", {"company": self.company, "name": ["!=", self.name or ""]}
        ):
            frappe.throw(_("Payroll Settings already exist for company {0}.").format(self.company))
        if self.proration_basis == "Fixed Days" and (self.fixed_month_days or 0) <= 0:
            frappe.throw(_("Fixed Month Days must be greater than zero."))
        if not 0 <= (self.decimal_precision or 0) <= 6:
            frappe.throw(_("Decimal Precision must be between 0 and 6."))
        for fieldname, label in (
            ("payroll_cutoff_day", "Payroll Cutoff Day"),
            ("default_payment_day", "Default Payment Day"),
        ):
            if not 1 <= (self.get(fieldname) or 0) <= 31:
                frappe.throw(_("{0} must be between 1 and 31.").format(label))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Company Payroll Settings cannot be deleted."), frappe.PermissionError)

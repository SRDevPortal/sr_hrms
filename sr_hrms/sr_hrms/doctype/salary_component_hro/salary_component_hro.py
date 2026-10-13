import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import clean_label, validate_company_immutable


class SalaryComponentHRO(Document):
    def before_validate(self):
        self.component_name = clean_label(self.component_name)
        self.abbr = clean_label(self.abbr).upper() if self.abbr else None
        if not self.payroll_category:
            self.payroll_category = "Employee Deduction" if self.component_type == "Deduction" else "Earning"
        if self.payroll_category == "Employee Deduction":
            self.component_type = "Deduction"
            self.affects_gross = 0
            self.affects_net_pay = 1
            self.affects_ctc = 0
        elif self.payroll_category == "Employer Contribution":
            self.component_type = "Earning"
            self.affects_gross = 0
            self.affects_net_pay = 0
            self.affects_ctc = 1
        elif self.payroll_category == "Informational":
            self.component_type = "Earning"
            self.affects_gross = 0
            self.affects_net_pay = 0
            self.affects_ctc = 0
        elif self.payroll_category == "Reimbursement":
            self.component_type = "Earning"
            self.affects_gross = 0
            self.affects_net_pay = 1
            self.affects_ctc = 0

    def validate(self):
        validate_company_immutable(self)
        duplicate = frappe.db.exists(
            "Salary Component HRO",
            {
                "company": self.company,
                "component_name": self.component_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(
                _("Salary Component HRO {0} already exists in company {1}.").format(
                    self.component_name, self.company
                )
            )
        if self.is_pf and self.component_type != "Deduction":
            frappe.throw(_("PF component must be a Deduction."))
        if self.is_tds and self.component_type != "Deduction":
            frappe.throw(_("TDS component must be a Deduction."))
        if self.is_basic and self.component_type != "Earning":
            frappe.throw(_("Basic component must be an Earning."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(
                _("Salary Components cannot be deleted; disable them instead."), frappe.PermissionError
            )

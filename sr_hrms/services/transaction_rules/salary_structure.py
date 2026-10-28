from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import clean_label, validate_company_immutable


class Rules(Document):
    def before_validate(self):
        self.structure_name = clean_label(self.structure_name)
        self.payroll_frequency = "Monthly"

    def validate(self):
        validate_company_immutable(self)
        duplicate = frappe.db.exists(
            "Salary Structure",
            {
                "company": self.company,
                "structure_name": self.structure_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(
                _("Salary Structure {0} already exists in company {1}.").format(
                    self.structure_name, self.company
                )
            )
        if not self.earnings:
            frappe.throw(_("At least one earning component is required."))
        self._validate_rows(self.earnings, "Earning")
        self._validate_rows(self.deductions, "Deduction")

    def _validate_rows(self, rows, component_type):
        seen = set()
        for row in rows:
            if row.salary_component in seen:
                frappe.throw(_("Salary Component {0} is repeated.").format(row.salary_component))
            seen.add(row.salary_component)
            component = frappe.db.get_value(
                "Salary Component",
                row.salary_component,
                ["company", "type", "depends_on_payment_days", "is_taxable", "disabled"],
                as_dict=True,
            )
            if not component:
                frappe.throw(_("Salary Component {0} does not exist.").format(row.salary_component))
            if component.company != self.company:
                frappe.throw(
                    _("Salary Component {0} must belong to company {1}.").format(
                        row.salary_component, self.company
                    )
                )
            if component.disabled:
                frappe.throw(_("Salary Component {0} is disabled.").format(row.salary_component))
            if component.type != component_type:
                frappe.throw(
                    _("Salary Component {0} must be a {1}.").format(row.salary_component, component_type)
                )
            row.component_type = component_type
            row.depends_on_payment_days = component.depends_on_payment_days
            row.is_taxable = component.is_taxable
            if (row.amount or 0) < 0:
                frappe.throw(_("Salary component amount cannot be negative."))
            if row.rule_mode != "Approved Payroll Rule" and not row.amount and not row.formula:
                frappe.throw(_("Amount or Formula is required for {0}.").format(row.salary_component))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(
                _("Salary Structures cannot be deleted; disable them instead."), frappe.PermissionError
            )

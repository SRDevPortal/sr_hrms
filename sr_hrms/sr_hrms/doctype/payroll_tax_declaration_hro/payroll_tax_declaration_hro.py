import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime, flt

from sr_hrms.services.attendance.rules import (
    set_employee_details,
    validate_date_range,
    validate_employee_immutable,
)
from sr_hrms.services.payroll import require_company_payroll_manager


class PayrollTaxDeclarationHRO(Document):
    def before_validate(self):
        set_employee_details(self)
        for field in ("annual_exemptions", "annual_deductions", "standard_deduction",
                      "previous_employer_income", "previous_employer_tds", "surcharge_rate"):
            self.set(field, flt(self.get(field)))
        if self.is_new():
            self.status = "Draft"

    def validate(self):
        validate_employee_immutable(self)
        validate_date_range(self.financial_year_start, self.financial_year_end)
        self._validate_status_change()
        for fieldname in (
            "annual_exemptions",
            "annual_deductions",
            "standard_deduction",
            "previous_employer_income",
            "previous_employer_tds",
            "surcharge_rate",
        ):
            if (self.get(fieldname) or 0) < 0:
                frappe.throw(_("Tax declaration amounts cannot be negative."))
        if self.status == "Approved":
            self._validate_overlap()

    def _validate_status_change(self):
        old = self.get_doc_before_save()
        if old and old.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use tax declaration workflow actions to change Status."))
        if (
            old
            and old.status in {"Approved", "Retired"}
            and old.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Approved declarations cannot be edited; create a new version."))

    def _validate_overlap(self):
        rows = frappe.get_all(
            "Payroll Tax Declaration HRO",
            filters={"employee": self.employee, "status": "Approved", "name": ["!=", self.name or ""]},
            fields=["name", "financial_year_start", "financial_year_end"],
            limit_page_length=0,
        )
        start, end = getdate(self.financial_year_start), getdate(self.financial_year_end)
        for row in rows:
            if start <= getdate(row.financial_year_end) and getdate(row.financial_year_start) <= end:
                frappe.throw(_("Approved tax declaration overlaps with {0}.").format(row.name))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        require_company_payroll_manager(self.company)
        if self.status not in {"Draft", "Rejected"}:
            frappe.throw(_("Only Draft or Rejected declarations can be submitted."))
        self.flags.workflow_action = True
        self.status = "Pending Approval"
        self.submitted_by = frappe.session.user
        self.submitted_on = now_datetime()
        self.approved_by = None
        self.approved_on = None
        self.rejection_reason = None
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def approve(self):
        require_company_payroll_manager(self.company)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval declarations can be approved."))
        if frappe.session.user != "Administrator" and frappe.session.user in {self.owner, self.submitted_by}:
            frappe.throw(_("The declaration creator cannot approve it."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Approved"
        self.approved_by = frappe.session.user
        self.approved_on = now_datetime()
        self._validate_overlap()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reject(self, reason):
        require_company_payroll_manager(self.company)
        if self.status != "Pending Approval" or not (reason or "").strip():
            frappe.throw(_("A pending declaration and reason are required."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.rejection_reason = reason.strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def retire(self):
        require_company_payroll_manager(self.company)
        if self.status != "Approved":
            frappe.throw(_("Only Approved declarations can be retired."))
        self.flags.workflow_action = True
        self.status = "Retired"
        self.save(ignore_permissions=True)

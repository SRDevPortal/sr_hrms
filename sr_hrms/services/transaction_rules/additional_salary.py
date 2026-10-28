from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime

from sr_hrms.services.attendance.rules import set_employee_details, validate_employee_immutable
from sr_hrms.services.payroll import require_company_payroll_manager, set_payroll_display_currency


class Rules(Document):
    def before_validate(self):
        set_employee_details(self)
        set_payroll_display_currency(self)
        if self.is_new():
            self.status = "Draft"

    def validate(self):
        validate_employee_immutable(self)
        component_company = frappe.db.get_value("Salary Component", self.salary_component, "company")
        if component_company != self.company:
            frappe.throw(_("Salary Component must belong to company {0}.").format(self.company))
        if self.input_type == "Amount" and flt(self.amount) < 0:
            frappe.throw(_("Amount cannot be negative."))
        if self.input_type == "Quantity and Rate" and (flt(self.quantity) < 0 or flt(self.rate) < 0):
            frappe.throw(_("Quantity and Rate cannot be negative."))
        old = self.get_doc_before_save()
        if old and old.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use payroll input workflow actions to change Status."))
        if (
            old
            and old.status in {"Approved", "Retired"}
            and old.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Approved payroll inputs cannot be edited."))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        require_company_payroll_manager(self.company)
        if self.status not in {"Draft", "Rejected"}:
            frappe.throw(_("Only Draft or Rejected inputs can be submitted."))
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
            frappe.throw(_("Only Pending Approval inputs can be approved."))
        if frappe.session.user != "Administrator" and frappe.session.user in {self.owner, self.submitted_by}:
            frappe.throw(_("The input creator cannot approve the same input."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Approved"
        self.approved_by = frappe.session.user
        self.approved_on = now_datetime()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reject(self, reason):
        require_company_payroll_manager(self.company)
        if self.status != "Pending Approval" or not (reason or "").strip():
            frappe.throw(_("A pending input and rejection reason are required."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.rejection_reason = reason.strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def retire(self):
        require_company_payroll_manager(self.company)
        if self.status != "Approved":
            frappe.throw(_("Only Approved inputs can be retired."))
        self.flags.workflow_action = True
        self.status = "Retired"
        self.save(ignore_permissions=True)

    def on_trash(self):
        if self.status not in {"Draft", "Rejected"} and not can_manage_operational_document(self):
            frappe.throw(_("Only Draft or Rejected payroll inputs can be deleted."), frappe.PermissionError)

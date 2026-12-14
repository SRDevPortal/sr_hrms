from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
from datetime import date

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, getdate, now_datetime

from sr_hrms.services.attendance.rules import (
    clean_label,
    validate_company_immutable,
    validate_date_range,
)
from sr_hrms.services.payroll import require_company_payroll_manager
from sr_hrms.services.payroll_rules import validate_rule_dependencies, validate_rule_document


class PayrollRule(Document):
    def save(self, *args, **kwargs):
        try:
            return super().save(*args, **kwargs)
        finally:
            self.flags.pop('workflow_action', None)

    def before_validate(self):
        self.rule_name = clean_label(self.rule_name)
        if self.is_new():
            self.status = "Draft"

    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.effective_from, self.effective_to, "Effective From", "Effective To")
        component = frappe.db.get_value(
            "Salary Component", self.salary_component, ["company", "type"], as_dict=True
        )
        if not component or component.company != self.company:
            frappe.throw(_("Salary Component must belong to company {0}.").format(self.company))
        expected_type = "Deduction" if self.category == "Employee Deduction" else "Earning"
        if component.type != expected_type:
            frappe.throw(
                _("Salary Component type must be {0} for category {1}.").format(expected_type, self.category)
            )
        self._validate_status_change()
        validate_rule_document(self)
        if self.status == "Approved":
            self._validate_approved_overlap()

    def _validate_status_change(self):
        old = self.get_doc_before_save()
        if old and old.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use Payroll Rule workflow actions to change Status."))
        if (
            old
            and old.status in {"Approved", "Retired"}
            and old.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Approved or Retired Payroll Rules cannot be edited; create a new version."))

    def _validate_approved_overlap(self):
        start = getdate(self.effective_from)
        end = getdate(self.effective_to) if self.effective_to else date.max
        rows = frappe.get_all(
            "Payroll Rule",
            filters={
                "company": self.company,
                "salary_component": self.salary_component,
                "status": "Approved",
                "name": ["!=", self.name or ""],
            },
            fields=["name", "effective_from", "effective_to"],
            limit_page_length=0,
        )
        for row in rows:
            other_start = getdate(row.effective_from)
            other_end = getdate(row.effective_to) if row.effective_to else date.max
            if start <= other_end and other_start <= end:
                frappe.throw(_("Approved rule overlaps with {0}.").format(row.name))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        return self.activate()

    @frappe.whitelist(methods=["POST"])
    def approve(self):
        # Compatibility for older clients and existing pending rules.
        return self.activate()

    @frappe.whitelist(methods=["POST"])
    def activate(self):
        require_company_payroll_manager(self.company)
        frappe.get_doc('Company',self.company,for_update=True)
        from sr_hrms.services.company_pf import assert_history_safe
        assert_history_safe(self)
        if self.status not in {"Draft", "Rejected", "Pending Approval"}:
            frappe.throw(_("Only Draft, Rejected or Pending rules can be activated."))
        from sr_hrms.services.payroll_rules import validate_esi_eligibility
        validate_esi_eligibility(self)
        validate_rule_document(self)
        self.flags.workflow_action = True
        try:
            # Preserve the status expected by the payroll calculation engine.
            self.status = "Approved"
            self.submitted_by = frappe.session.user
            self.submitted_on = now_datetime()
            self.approved_by = frappe.session.user
            self.approved_on = now_datetime()
            self.rejection_reason = None
            validate_rule_dependencies(self)
            self._close_previous_version()
            self._validate_approved_overlap()
            self.save(ignore_permissions=True)
        finally:
            self.flags.pop('workflow_action', None)
        return self

    def _close_previous_version(self):
        rows = frappe.get_all(
            "Payroll Rule",
            filters={
                "company": self.company,
                "salary_component": self.salary_component,
                "status": "Approved",
                "effective_from": ["<", self.effective_from],
            },
            fields=["name", "effective_to"],
            order_by="effective_from desc",
            limit_page_length=1,
        )
        if not rows:
            return
        previous = rows[0]
        if previous.effective_to and getdate(previous.effective_to) < getdate(self.effective_from):
            return
        previous_doc = frappe.get_doc("Payroll Rule", previous.name)
        previous_doc.flags.workflow_action = True
        previous_doc.effective_to = add_days(self.effective_from, -1)
        previous_doc.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reject(self, reason):
        require_company_payroll_manager(self.company)
        if self.status != "Pending Approval" or not (reason or "").strip():
            frappe.throw(_("A pending rule and rejection reason are required."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.rejection_reason = reason.strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def retire(self):
        require_company_payroll_manager(self.company)
        from sr_hrms.services.company_pf import assert_history_safe
        assert_history_safe(self)
        if self.status != "Approved":
            frappe.throw(_("Only Approved rules can be retired."))
        self.flags.workflow_action = True
        self.status = "Retired"
        self.save(ignore_permissions=True)

    def on_trash(self):
        if self.get('pf_configurable_policy') and self.status not in {'Draft', 'Rejected'}:
            frappe.throw(_('Configured PF policies must be retired or superseded, not deleted.'))
        if self.status not in {"Draft", "Rejected"} and not can_manage_operational_document(self):
            frappe.throw(_("Only Draft or Rejected rules can be deleted."), frappe.PermissionError)

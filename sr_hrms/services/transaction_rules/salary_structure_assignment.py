from sr_hrms.single_company import can_manage_operational_document
import json

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, getdate, now_datetime

from sr_hrms.services.attendance.rules import (
    set_employee_details,
    validate_date_range,
    validate_employee_immutable,
    validate_no_assignment_overlap,
)
from sr_hrms.services.payroll import require_company_payroll_manager
from sr_hrms.services.payroll_rules import company_payroll_settings


class Rules(Document):
    def before_validate(self):
        set_employee_details(self)
        if (
            self.is_new()
            and self.company
            and self.status == "Active"
            and company_payroll_settings(self.company).configurable_engine_enabled
        ):
            self.status = "Draft"
        self.salary_basis = self.salary_basis or "Monthly Gross"
        if self.salary_basis == "Annual CTC":
            if (self.annual_ctc or 0) > 0:
                self.monthly_gross = self.annual_ctc / 12
        elif (self.monthly_gross or 0) <= 0 and (self.base_salary or 0) > 0:
            self.monthly_gross = self.base_salary
            self.annual_ctc = self.monthly_gross * 12
        elif (self.monthly_gross or 0) > 0:
            self.annual_ctc = self.monthly_gross * 12
        self.base_salary = self.monthly_gross

    def on_update(self):
        from sr_hrms.services.salary_setup import sync_profile
        sync_profile(self)

    def validate(self):
        from sr_hrms.services.salary_setup import validate_settings
        validate_settings(self)
        if (self.monthly_basic_pay or 0) < 0 or (self.monthly_basic_pay or 0) > (self.monthly_gross or self.base_salary or 0):
            frappe.throw("Monthly Basic Pay must be non-negative and no greater than monthly gross.")
        validate_employee_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        structure = employee_gateway.get_value(
            "Salary Structure",
            self.salary_structure,
            ["company", "is_active"],
            as_dict=True,
        )
        if not structure:
            frappe.throw(_("Salary Structure {0} does not exist.").format(self.salary_structure))
        if structure.company != self.company:
            frappe.throw(_("Salary Structure must belong to company {0}.").format(self.company))
        if structure.is_active != 'Yes':
            frappe.throw(_("Salary Structure is not active."))
        if self.salary_basis == "Annual CTC" and (self.annual_ctc or 0) <= 0:
            frappe.throw(_("Annual CTC must be greater than zero."))
        if (self.monthly_gross or 0) <= 0:
            frappe.throw(_("Monthly Gross must be greater than zero."))
        self._validate_statutory_overrides()
        if (
            self.status in {"Draft", "Pending Approval", "Approved", "Rejected", "Retired"}
            and not (self.change_reason or "").strip()
        ):
            frappe.throw(_("Change Reason is required for a governed salary revision."))
        self._validate_status_change()
        self._validate_overrides()
        if self.status == "Approved":
            self._validate_approved_overlap()
        else:
            validate_no_assignment_overlap(self)

    def _validate_statutory_overrides(self):
        percentage_methods = {"Percentage of Basic", "Percentage of Gross"}
        if self.pf_override_method in percentage_methods and (self.pf_override_rate or 0) <= 0:
            frappe.throw(_("Enter an explicit positive PF Rate for the selected PF calculation."))
        if self.pf_override_method == "Fixed Employee Contribution" and (
            self.pf_override_amount is None or self.pf_override_amount < 0
        ):
            frappe.throw(_("Fixed Employee HRO PF cannot be negative."))
        if (self.pf_override_wage_limit or 0) < 0:
            frappe.throw(_("PF Wage Limit cannot be negative."))
        if self.tds_override_method == "Fixed Monthly Amount" and (
            self.tds_override_amount is None or self.tds_override_amount < 0
        ):
            frappe.throw(_("Fixed Monthly TDS cannot be negative."))

    def _validate_status_change(self):
        if self.is_new() and self.status not in {"Draft", "Active"}:
            frappe.throw(_("New salary assignments must start as Draft or legacy Active."))
        old = self.get_doc_before_save()
        if old and old.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use salary revision workflow actions to change Status."))
        if (
            old
            and old.status in {"Approved", "Retired"}
            and old.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Approved salary revisions cannot be edited; create a new revision."))

    def _validate_approved_overlap(self):
        proposed_start = getdate(self.from_date)
        proposed_end = getdate(self.to_date) if self.to_date else getdate("9999-12-31")
        rows = employee_gateway.get_all(
            "Salary Structure Assignment",
            filters={
                "employee": self.employee,
                "status": ["in", ["Active", "Approved"]],
                "name": ["!=", self.name or ""],
            },
            fields=["name", "from_date", "to_date"],
            limit_page_length=0,
        )
        for row in rows:
            existing_start = getdate(row.from_date)
            existing_end = getdate(row.to_date) if row.to_date else getdate("9999-12-31")
            if proposed_start <= existing_end and existing_start <= proposed_end:
                frappe.throw(_("This salary revision overlaps with {0}.").format(row.name))

    def _validate_overrides(self):
        seen = set()
        for row in self.rule_overrides:
            if row.salary_component in seen:
                frappe.throw(
                    _("Salary Component {0} has more than one override.").format(row.salary_component)
                )
            seen.add(row.salary_component)
            if employee_gateway.get_value("Salary Component", row.salary_component, "company") != self.company:
                frappe.throw(_("Override components must belong to company {0}.").format(self.company))
            if row.override_amount is not None and row.override_amount < 0:
                frappe.throw(_("Override Amount cannot be negative."))
            if row.override_percentage is not None and row.override_percentage < 0:
                frappe.throw(_("Override Percentage cannot be negative."))
            if row.parameters_json:
                try:
                    values = json.loads(row.parameters_json)
                except json.JSONDecodeError:
                    frappe.throw(_("Parameter Overrides must be valid JSON."))
                if not isinstance(values, dict) or any(
                    not isinstance(value, (int, float)) for value in values.values()
                ):
                    frappe.throw(_("Parameter Overrides must be a JSON object containing numeric values."))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        require_company_payroll_manager(self.company)
        if self.status not in {"Draft", "Rejected"}:
            frappe.throw(_("Only Draft or Rejected salary revisions can be submitted."))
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
            frappe.throw(_("Only Pending Approval salary revisions can be approved."))
        if frappe.session.user != "Administrator" and frappe.session.user in {self.owner, self.submitted_by}:
            frappe.throw(_("The salary revision creator cannot approve it."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Approved"
        self.approved_by = frappe.session.user
        self.approved_on = now_datetime()
        self._close_previous_revision()
        self._validate_approved_overlap()
        self.save(ignore_permissions=True)

    def _close_previous_revision(self):
        rows = employee_gateway.get_all(
            "Salary Structure Assignment",
            filters={
                "employee": self.employee,
                "status": ["in", ["Active", "Approved"]],
                "from_date": ["<", self.from_date],
            },
            fields=["name", "to_date"],
            order_by="from_date desc",
            limit_page_length=1,
        )
        if not rows:
            return
        previous = rows[0]
        if previous.to_date and getdate(previous.to_date) < getdate(self.from_date):
            return
        previous_doc = employee_gateway.get_doc("Salary Structure Assignment", previous.name)
        previous_doc.flags.workflow_action = True
        previous_doc.to_date = add_days(self.from_date, -1)
        previous_doc.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reject(self, reason):
        require_company_payroll_manager(self.company)
        if self.status != "Pending Approval" or not (reason or "").strip():
            frappe.throw(_("A pending salary revision and rejection reason are required."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.rejection_reason = reason.strip()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def retire(self):
        require_company_payroll_manager(self.company)
        if self.status != "Approved":
            frappe.throw(_("Only Approved salary revisions can be retired."))
        self.flags.workflow_action = True
        self.status = "Retired"
        self.save(ignore_permissions=True)

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(
                _("Salary Structure Assignments cannot be deleted; mark them Inactive instead."),
                frappe.PermissionError,
            )

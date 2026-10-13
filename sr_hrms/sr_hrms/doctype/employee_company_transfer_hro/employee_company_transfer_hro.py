from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime, today

from sr_hrms.access.policies import get_user_company

OPEN_STATUSES = ("Draft", "Pending Destination Approval", "Scheduled", "Execution Failed")
LOCKED_FIELDS = (
    "employee",
    "source_company",
    "source_employee_code",
    "destination_company",
    "destination_employee_code",
    "effective_date",
    "new_department",
    "new_designation",
    "new_work_location",
    "new_employee_grade",
    "new_employment_type",
    "new_reports_to",
    "reason",
)
DESTINATION_LINKS = {
    "new_department": "Department HRO",
    "new_designation": "Designation HRO",
    "new_work_location": "Work Location HRO",
    "new_employee_grade": "Employee Grade HRO",
    "new_employment_type": "Employment Type HRO",
}


class EmployeeCompanyTransferHRO(Document):
    def before_validate(self):
        from sr_hrms.single_company import reject_transfer
        reject_transfer()
        if self.is_new():
            self.status = "Draft"
            for fieldname in (
                "source_approved_by",
                "source_approved_on",
                "destination_approved_by",
                "destination_approved_on",
                "rejection_reason",
                "executed_on",
                "execution_error",
            ):
                self.set(fieldname, None)
        if self.employee and (self.is_new() or self.status == "Draft"):
            employee = frappe.db.get_value(
                "Employee HRO",
                self.employee,
                [
                    "full_name",
                    "company",
                    "employee_code",
                    "department",
                    "designation",
                    "work_location",
                    "employee_grade",
                    "employment_type",
                    "reports_to",
                ],
                as_dict=True,
            )
            if employee:
                self.employee_name = employee.full_name
                self.source_company = employee.company
                self.source_employee_code = employee.employee_code
                self.source_department = employee.department
                self.source_designation = employee.designation
                self.source_work_location = employee.work_location
                self.source_employee_grade = employee.employee_grade
                self.source_employment_type = employee.employment_type
                self.source_reports_to = employee.reports_to
        self.destination_employee_code = (self.destination_employee_code or "").strip().upper()

    def validate(self):
        self._validate_status_change()
        self._validate_locked_fields()
        if getattr(self.flags, "skip_transfer_validation", False) or self.status in (
            "Completed",
            "Rejected",
        ):
            return
        self._validate_employee()
        self._validate_destination()
        self._validate_effective_date()
        self._validate_one_open_transfer()

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Transfer records cannot be deleted."), frappe.PermissionError)

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use a transfer workflow action to change Status."))

    def _validate_locked_fields(self):
        old_doc = self.get_doc_before_save()
        if not old_doc or old_doc.status == "Draft" or getattr(self.flags, "workflow_action", False):
            return
        if any(old_doc.get(field) != self.get(field) for field in LOCKED_FIELDS):
            frappe.throw(_("Transfer details cannot be changed after source approval."))

    def _validate_employee(self):
        employee = frappe.db.get_value(
            "Employee HRO",
            self.employee,
            [
                "company",
                "employee_code",
                "status",
                "current_company_joining_date",
                "resignation_date",
                "last_working_date",
                "relieving_date",
            ],
            as_dict=True,
        )
        if not employee:
            frappe.throw(_("Employee HRO does not exist."))
        if employee.status == "Exited":
            frappe.throw(_("Exited Employees cannot be transferred."))
        if employee.resignation_date or employee.last_working_date or employee.relieving_date:
            frappe.throw(_("Clear or complete the Employee HRO's separation process before transfer."))
        if self.status != "Completed" and (
            employee.company != self.source_company or employee.employee_code != self.source_employee_code
        ):
            frappe.throw(_("Employee HRO no longer matches the transfer's source assignment."))
        if employee.current_company_joining_date and getdate(self.effective_date) < getdate(
            employee.current_company_joining_date
        ):
            frappe.throw(_("Transfer Effective Date cannot precede the current Company HRO Joining Date."))

    def _validate_destination(self):
        if self.destination_company == self.source_company:
            frappe.throw(_("Destination Company HRO must differ from Source Company HRO."))
        if frappe.db.get_value("Company HRO", self.destination_company, "disabled"):
            frappe.throw(_("Destination Company HRO is disabled."))
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_/-]{0,29}", self.destination_employee_code or ""):
            frappe.throw(_("Destination Employee HRO Code has an invalid format."))
        if frappe.db.exists(
            "Employee HRO",
            {
                "company": self.destination_company,
                "employee_code": self.destination_employee_code,
                "name": ["!=", self.employee],
            },
        ):
            frappe.throw(_("Destination Employee HRO Code already exists in the destination Company HRO."))

        for fieldname, doctype in DESTINATION_LINKS.items():
            value = self.get(fieldname)
            if not value:
                continue
            linked = frappe.db.get_value(doctype, value, ["company", "disabled"], as_dict=True)
            if not linked or linked.company != self.destination_company or linked.disabled:
                frappe.throw(
                    _("{0} must be an active record in the destination Company HRO.").format(
                        self.meta.get_label(fieldname)
                    )
                )

        if self.new_reports_to:
            manager = frappe.db.get_value(
                "Employee HRO", self.new_reports_to, ["company", "status"], as_dict=True
            )
            if not manager or manager.company != self.destination_company or manager.status == "Exited":
                frappe.throw(_("New Reporting Manager must be active in the destination Company HRO."))

    def _validate_effective_date(self):
        if self.status in ("Draft", "Pending Destination Approval") and getdate(
            self.effective_date
        ) < getdate(today()):
            frappe.throw(_("Transfer Effective Date cannot be in the past."))

    def _validate_one_open_transfer(self):
        if self.status not in OPEN_STATUSES:
            return
        existing = frappe.db.exists(
            "Employee Company Transfer HRO",
            {
                "employee": self.employee,
                "status": ["in", OPEN_STATUSES],
                "name": ["!=", self.name or ""],
            },
        )
        if existing:
            frappe.throw(_("Employee HRO already has an open Company HRO Transfer: {0}").format(existing))

    @frappe.whitelist(methods=["POST"])
    def submit_for_destination_approval(self):
        self._require_hr_manager(self.source_company)
        if self.status != "Draft":
            frappe.throw(_("Only Draft transfers can be submitted."))
        if frappe.db.exists(
            "Employee Profile Change Request HRO",
            {"employee": self.employee, "status": ["in", ["Pending Review", "Approved"]]},
        ):
            frappe.throw(_("Resolve open Employee HRO Profile Change Requests before transferring the Employee HRO."))

        self.flags.workflow_action = True
        self.status = "Pending Destination Approval"
        self.source_approved_by = frappe.session.user
        self.source_approved_on = now_datetime()
        self.save()
        return self

    @frappe.whitelist(methods=["POST"])
    def approve_destination(self):
        self._require_hr_manager(self.destination_company)
        if self.status != "Pending Destination Approval":
            frappe.throw(_("Transfer is not awaiting destination approval."))

        self.flags.workflow_action = True
        self.destination_approved_by = frappe.session.user
        self.destination_approved_on = now_datetime()
        self.status = "Scheduled"
        self.execution_error = None
        self.save()
        self._enqueue_execution()
        return self

    @frappe.whitelist(methods=["POST"])
    def reject(self, reason=None):
        if self.status != "Pending Destination Approval":
            frappe.throw(_("Only a pending transfer can be rejected."))
        company = get_user_company(frappe.session.user)
        if company not in (self.source_company, self.destination_company):
            frappe.throw(_("You cannot reject this transfer."), frappe.PermissionError)
        self._require_hr_manager(company)

        rejection_reason = reason or self.rejection_reason
        if not rejection_reason:
            frappe.throw(_("Rejection Reason is required."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.rejection_reason = rejection_reason
        self.save()
        return self

    @frappe.whitelist(methods=["POST"])
    def retry_execution(self):
        if self.status != "Execution Failed":
            frappe.throw(_("Only failed transfers can be retried."))
        company = get_user_company(frappe.session.user)
        if company not in (self.source_company, self.destination_company):
            frappe.throw(_("You cannot retry this transfer."), frappe.PermissionError)
        self._require_hr_manager(company)

        self.flags.workflow_action = True
        self.status = "Scheduled"
        self.execution_error = None
        self.save()
        self._enqueue_execution()
        return self

    def _require_hr_manager(self, company):
        from sr_hrms.single_company import reject_transfer
        reject_transfer()
        if frappe.session.user == "Administrator":
            return
        if "HR Manager HRO" not in frappe.get_roles(frappe.session.user):
            frappe.throw(_("HR Manager HRO role is required."), frappe.PermissionError)
        if get_user_company(frappe.session.user) != company:
            frappe.throw(_("You are not the HR Manager HRO for the required Company HRO."), frappe.PermissionError)

    def _enqueue_execution(self):
        if getdate(self.effective_date) <= getdate(today()):
            frappe.enqueue(
                "sr_hrms.services.transfer.execute_transfer",
                transfer_name=self.name,
                queue="short",
                enqueue_after_commit=True,
                job_id=f"employee-transfer::{self.name}",
                deduplicate=True,
            )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_destination_companies(doctype, txt, searchfield, start, page_len, filters):
    if frappe.session.user != "Administrator" and "HR Manager HRO" not in frappe.get_roles():
        frappe.throw(_("HR Manager HRO role is required."), frappe.PermissionError)
    if frappe.session.user == "Administrator":
        source_company = (filters or {}).get("source_company")
    else:
        source_company = get_user_company()
        if not source_company:
            frappe.throw(_("Exactly one Company HRO User Permission is required."), frappe.PermissionError)
    company = frappe.qb.DocType("Company HRO")
    text_pattern = f"%{txt}%"
    return (
        frappe.qb.from_(company)
        .select(company.name, company.legal_name)
        .where(
            (company.disabled == 0)
            & (company.name != (source_company or ""))
            & (
                company.name.like(text_pattern)
                | company.legal_name.like(text_pattern)
                | company.abbreviation.like(text_pattern)
            )
        )
        .orderby(company.name)
        .limit(page_len)
        .offset(start)
        .run()
    )

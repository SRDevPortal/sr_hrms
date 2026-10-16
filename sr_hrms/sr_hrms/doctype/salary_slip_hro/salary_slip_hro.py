import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import validate_employee_immutable
from sr_hrms.services.payroll import calculate_salary_slip, require_company_payroll_manager
from sr_hrms.services.payroll_rules import company_payroll_settings
from sr_hrms.single_company import is_admin

FINAL_STATUSES = {"Submitted", "Cancelled"}


class SalarySlipHRO(Document):
    def before_validate(self):
        if not self.payroll_entry:
            frappe.throw(_("Generate Salary Slips from a Payroll Entry HRO."))
        if self.is_new():
            self.status = "Draft"
        if self.payroll_entry:
            entry = frappe.db.get_value(
                "Payroll Entry HRO",
                self.payroll_entry,
                ["company", "start_date", "end_date", "payment_date"],
                as_dict=True,
            )
            if entry:
                self.company = self.company or entry.company
                self.start_date = self.start_date or entry.start_date
                self.end_date = self.end_date or entry.end_date
                self.payment_date = self.payment_date or entry.payment_date
        stored_status = frappe.db.get_value("Salary Slip HRO", self.name, "status") if self.name else None
        stored_currency = frappe.db.get_value("Salary Slip HRO", self.name, "currency") if stored_status else None
        self.currency = stored_currency or frappe.get_cached_value("Company HRO", self.company, "default_currency")
        if stored_status in FINAL_STATUSES:
            return
        if stored_status and self.status == "Submitted" and getattr(self.flags, "workflow_action", False):
            # Preserve exactly the amounts reviewed in the generated slip.
            return
        calculate_salary_slip(self)

    def validate(self):
        if self.payroll_entry:
            parent_company = frappe.db.get_value("Payroll Entry HRO", self.payroll_entry, "company")
            if parent_company != self.company:
                frappe.throw(_("Salary Slip HRO and Payroll Entry HRO must belong to the same company."))
            if not self.is_new() and not getattr(self.flags, "workflow_action", False):
                status = frappe.db.get_value("Payroll Entry HRO", self.payroll_entry, "status")
                if status in {"Reviewed", "Approved", "Submitted", "Paid/Locked", "Reversed", "Cancelled"}:
                    frappe.throw(_("Withdraw the payroll for recalculation before changing its slips."))
        validate_employee_immutable(self)
        self._validate_duplicate()
        self._validate_status_change()

    def _validate_duplicate(self):
        frappe.get_doc("Employee HRO", self.employee, for_update=True)
        payroll_type = (
            frappe.db.get_value("Payroll Entry HRO", self.payroll_entry, "payroll_type")
            if self.payroll_entry
            else "Regular"
        )
        if payroll_type != "Regular":
            duplicate = frappe.db.get_value(
                "Salary Slip HRO",
                {
                    "employee": self.employee,
                    "payroll_entry": self.payroll_entry,
                    "name": ["!=", self.name or ""],
                },
                "name",
                for_update=True,
            )
            if duplicate:
                frappe.throw(_("Salary Slip HRO already exists for this employee in the payroll batch."))
            return
        duplicate = frappe.db.get_value(
            "Salary Slip HRO",
            {
                "employee": self.employee,
                "company": self.company,
                "payroll_entry": ["in", frappe.get_all("Payroll Entry HRO", filters={"company": self.company,
                                   "payroll_type": "Regular"}, pluck="name")],
                "start_date": self.start_date,
                "end_date": self.end_date,
                "status": ["!=", "Cancelled"],
                "name": ["!=", self.name or ""],
            },
            "name",
            for_update=True,
        )
        if duplicate:
            frappe.throw(_("Salary Slip HRO already exists for this employee and payroll period."))

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use salary slip actions to change Status."))
        if (
            old_doc
            and old_doc.status in FINAL_STATUSES
            and old_doc.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Final Salary Slips cannot be edited."))

    @frappe.whitelist(methods=["POST"])
    def submit_slip(self):
        require_company_payroll_manager(self.company)
        self.reload()
        from sr_hrms.services.payroll_demo import require_completed_month
        require_completed_month(self.end_date)
        require_company_payroll_manager(self.company)
        if self.status != "Draft":
            frappe.throw(_("Only Draft Salary Slips can be submitted."))
        if self.payroll_entry:
            entry = frappe.get_doc("Payroll Entry HRO", self.payroll_entry)
            required = "Approved" if company_payroll_settings(self.company).maker_checker_required else "Generated"
            if entry.company != self.company or entry.status != required:
                frappe.throw(_("The parent payroll must be {0} before submitting slips.").format(required))
            entry._validate_attendance_period_closed()
            entry._validate_no_pending_requests()
        self.flags.workflow_action = True
        self.status = "Submitted"
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def cancel_slip(self):
        require_company_payroll_manager(self.company)
        if frappe.db.exists("Employee Exit HRO", {"salary_slip": self.name,
                "status": ["in", ["Settlement Approved", "Completed"]]}):
            frappe.throw(_("This salary slip is reserved by an approved or completed exit settlement."))
        if self.status != "Submitted":
            frappe.throw(_("Only Submitted Salary Slips can be cancelled."))
        if self.payroll_entry:
            payroll_status = frappe.db.get_value("Payroll Entry HRO", self.payroll_entry, "status")
            if payroll_status == "Paid/Locked":
                frappe.throw(_("Paid payroll is immutable. Use a future adjustment or off-cycle payroll."))
            if payroll_status == "Submitted" and not getattr(
                self.flags, "payroll_reversal", False
            ):
                frappe.throw(_("Reverse the Payroll Entry HRO instead of cancelling an individual Salary Slip HRO."))
        self.flags.workflow_action = True
        self.status = "Cancelled"
        self.save(ignore_permissions=True)

    def on_trash(self):
        if self.status == "Draft" and getattr(self.flags, "payroll_withdrawal", False):
            require_company_payroll_manager(self.company)
            return
        if not is_admin():
            frappe.throw(_("Salary Slips cannot be deleted; cancel them instead."), frappe.PermissionError)

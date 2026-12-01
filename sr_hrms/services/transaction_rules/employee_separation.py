from sr_hrms.single_company import can_manage_operational_document
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, now_datetime, today

from sr_hrms.services.attendance.rules import set_employee_details, validate_employee_immutable
from sr_hrms.services.payroll import require_company_payroll_manager


class Rules(Document):
    def before_validate(self):
        employee = set_employee_details(self)
        self.currency = employee_gateway.get_value("Company", self.company, "default_currency")
        for row in self.settlement_items:
            row.currency = self.currency
        if self.is_new():
            self.status = "Draft"
            for field in ("approved_by", "approved_on", "completed_by", "completed_on", "payment_reference", "payment_date"):
                self.set(field, None)
            if not self.clearance_tasks:
                for task, team in (("Work and document handover", "Reporting Manager"),
                                   ("Return laptop, ID card and company assets", "IT / Administration"),
                                   ("Revoke system and device access", "IT"),
                                   ("Confirm leave balance and exit documents", "HR HRO"),
                                   ("Review salary, advances and recoveries", "Accounts")):
                    self.append("clearance_tasks", {"task": task, "responsible_team": team})
        if employee and self.last_working_date and getdate(self.last_working_date) < getdate(employee.current_company_joining_date):
            frappe.throw(_("Last Working Date cannot be before joining this company."))
        old = self.get_doc_before_save()
        old_tasks = {row.name: row for row in old.clearance_tasks} if old else {}
        for task in self.clearance_tasks:
            previous = old_tasks.get(task.name)
            if task.completed:
                task.completed_by = previous.completed_by if previous and previous.completed else frappe.session.user
                task.completed_on = previous.completed_on if previous and previous.completed else now_datetime()
            else:
                task.completed_by = task.completed_on = None
        if not old or old.status not in {"Settlement Approved", "Completed"}:
            self._calculate_settlement()

    def _calculate_settlement(self):
        self.salary_net_pay = self.salary_due = self.salary_already_paid = 0
        if self.salary_slip:
            slip = employee_gateway.get_doc("Salary Slip", self.salary_slip)
            if slip.employee != self.employee or slip.company != self.company or slip.status != "Submitted":
                frappe.throw(_("Select this employee's submitted salary slip from the same company."))
            if not (getdate(slip.start_date) <= getdate(self.last_working_date) <= getdate(slip.end_date)):
                frappe.throw(_("The salary slip must cover the last working date."))
            if getdate(slip.employee_period_end_date) != getdate(self.last_working_date):
                frappe.throw(_("Recalculate final-month payroll using the employee's last working date."))
            status = employee_gateway.get_value("Payroll Entry", slip.payroll_entry, "status")
            if status not in {"Submitted", "Paid/Locked"}:
                frappe.throw(_("Submit the salary slip's Payroll Entry first."))
            self.salary_net_pay = slip.net_pay
            self.salary_already_paid = int(status == "Paid/Locked")
            self.salary_due = 0 if self.salary_already_paid else slip.net_pay
        self.total_additions = self.total_deductions = 0
        for row in self.settlement_items:
            if flt(row.amount) <= 0 or not (row.notes or "").strip():
                frappe.throw(_("Each settlement item needs a positive amount and calculation evidence."))
            if row.category == "Earning":
                self.total_additions += flt(row.amount)
            elif row.category == "Deduction":
                self.total_deductions += flt(row.amount)
            else:
                frappe.throw(_("Choose Earning or Deduction for each settlement item."))
        from sr_hrms.services.lifecycle_policy import calculate_notice
        self.total_deductions += calculate_notice(self)
        self.net_payable = flt(self.salary_due + self.total_additions - self.total_deductions, 2)

    def validate(self):
        validate_employee_immutable(self)
        old = self.get_doc_before_save()
        if old and self.company != old.company:
            frappe.throw(_("Company cannot be changed."))
        if old and not self.flags.exit_action:
            if old.status != self.status:
                frappe.throw(_("Use the exit workflow buttons to change status."))
            if old.status in {"Settlement Approved", "Completed", "Cancelled"}:
                frappe.throw(_("This exit record is locked. Withdraw approval before editing."))
            if old.status != "Draft" and getdate(old.last_working_date) != getdate(self.last_working_date):
                frappe.throw(_("Last Working Date cannot change after clearance starts."))
            for field in ("approved_by", "approved_on", "completed_by", "completed_on", "payment_reference", "payment_date"):
                self.set(field, old.get(field))
        if self.status != "Cancelled":
            employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
            duplicate = employee_gateway.get_value("Employee Separation", {"employee": self.employee,
                "company": self.company, "status": ["!=", "Cancelled"], "name": ["!=", self.name or ""]},
                "name", for_update=True)
            if duplicate:
                frappe.throw(_("An exit record already exists for this employee: {0}").format(duplicate))
        if self.status in {"Cleared", "Settlement Approved", "Completed"}:
            self._require_clearance()

    def _require_clearance(self):
        if not self.clearance_tasks or any(not row.completed for row in self.clearance_tasks):
            frappe.throw(_("Complete every clearance task first."))

    def _lock(self, expected):
        require_company_payroll_manager(self.company)
        employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
        employee_gateway.get_doc("Employee Separation", self.name, for_update=True)
        self.reload()
        require_company_payroll_manager(self.company)
        if self.status not in expected:
            frappe.throw(_("This action is not available in the current exit status."))

    def _save_transition(self):
        self.flags.exit_action = True
        try:
            self.save(ignore_permissions=True)
        finally:
            self.flags.exit_action = False

    @frappe.whitelist(methods=["POST"])
    def start_clearance(self):
        self._lock({"Draft"})
        from sr_hrms.services.attendance.rules import require_company_hr_manager
        require_company_hr_manager(self.company)
        employee = employee_gateway.get_doc("Employee HRO", self.employee)
        if employee.status == "Exited":
            frappe.throw(_("The employee has already exited."))
        for doctype in ("Leave Application", "Attendance Request"):
            if employee_gateway.exists(doctype, {"employee": self.employee,
                    "status": ["in", ["Pending Approval", "Approved", "Applied"]],
                    "to_date": [">", self.last_working_date]}):
                frappe.throw(_("Resolve {0} records after the last working date before starting clearance.").format(doctype))
        if employee_gateway.exists("Employee Transfer", {"employee": self.employee,
                "status": ["in", ["Pending Destination Approval", "Scheduled"]]}):
            frappe.throw(_("Resolve the employee's pending company transfer before starting clearance."))
        if employee.last_working_date and getdate(employee.last_working_date) != getdate(self.last_working_date):
            frappe.throw(_("Last Working Date must match the Employee HRO record."))
        employee.last_working_date = self.last_working_date
        employee.save(ignore_permissions=True)
        self.status = "Clearance In Progress"
        self._save_transition()

    @frappe.whitelist(methods=["POST"])
    def finish_clearance(self):
        self._lock({"Clearance In Progress"})
        self._require_clearance()
        self.status = "Cleared"
        self._save_transition()

    @frappe.whitelist(methods=["POST"])
    def approve_settlement(self):
        self._lock({"Cleared"})
        if getdate(self.last_working_date) >= getdate(today()):
            frappe.throw(_("Approve settlement after the last working day is complete."))
        if not self.salary_slip:
            frappe.throw(_("Link the submitted final salary slip before approval."))
        case_name = frappe.db.get_value("HR Clearance Case", {"separation": self.name}, "name")
        if case_name:
            from sr_hrms.services import clearance
            details = clearance.data(clearance.load(case_name))
            if frappe.session.user != "Administrator" and details.get("settings_snapshot", {}).get("settlement_approver") != frappe.session.user:
                frappe.throw(_("Only the configured settlement approver or Administrator can approve."), frappe.PermissionError)
            prepared_by = details.get("settlement_prepared_by")
            if not prepared_by:
                frappe.throw(_("Prepare the settlement before approving."))
        self._calculate_settlement()
        from sr_hrms.services.lifecycle_policy import require_notice_ready
        require_notice_ready(self)
        self.approved_by, self.approved_on = frappe.session.user, now_datetime()
        self.status = "Settlement Approved"
        self._save_transition()

    @frappe.whitelist(methods=["POST"])
    def withdraw_approval(self):
        self._lock({"Settlement Approved"})
        self.status = "Cleared"
        self.approved_by = self.approved_on = None
        self._save_transition()

    @frappe.whitelist(methods=["POST"])
    def complete_exit(self, payment_reference, payment_date):
        from sr_hrms.services.employee_requests import assert_exit_ready
        assert_exit_ready(self.employee)
        self._lock({"Settlement Approved"})
        if not (payment_reference or "").strip() or not payment_date:
            frappe.throw(_("Record the payment or recovery reference and date."))
        if getdate(payment_date) > getdate(today()) or getdate(payment_date) <= getdate(self.last_working_date):
            frappe.throw(_("Payment date must be after the last working day and cannot be in the future."))
        slip = employee_gateway.get_doc("Salary Slip", self.salary_slip)
        employee_gateway.get_doc("Payroll Entry", slip.payroll_entry, for_update=True)
        paid = employee_gateway.get_value("Payroll Entry", slip.payroll_entry, "status") == "Paid/Locked"
        if paid != bool(self.salary_already_paid):
            frappe.throw(_("Payroll payment status changed. Withdraw and approve settlement again."))
        employee = employee_gateway.get_doc("Employee HRO", self.employee)
        if employee_gateway.exists("Employee HRO", {"reports_to": self.employee, "status": ["!=", "Exited"]}):
            frappe.throw(_("Assign a new reporting manager to this employee's team before completing the exit."))
        if getdate(employee.last_working_date) != getdate(self.last_working_date):
            frappe.throw(_("Employee HRO Last Working Date changed. Review the exit before completing."))
        self.payment_reference, self.payment_date = payment_reference.strip(), payment_date
        self.completed_by, self.completed_on = frappe.session.user, now_datetime()
        self.status = "Completed"
        self._save_transition()
        employee.status = "Exited"
        employee.relieving_date = self.last_working_date
        employee.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def cancel_exit(self):
        self._lock({"Draft"})
        self.status = "Cancelled"
        self._save_transition()

    def on_trash(self):
        if can_manage_operational_document(self) and self.status in {"Draft", "Cancelled"}:
            return
        frappe.throw(_("Exit records cannot be deleted; cancel unused drafts instead."))

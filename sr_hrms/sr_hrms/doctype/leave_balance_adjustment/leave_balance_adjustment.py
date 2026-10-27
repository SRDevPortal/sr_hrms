from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime, today

from sr_hrms.services.attendance.rules import (
    require_company_hr_manager,
    validate_date_range,
    validate_employee_immutable,
)
from sr_hrms.services.leave import (
    create_leave_ledger_entry,
    ensure_leave_period_open,
    get_leave_type,
    set_leave_employee_details,
    validate_leave_links,
)

FINAL_STATUSES = {"Approved", "Rejected"}


class LeaveBalanceAdjustment(Document):
    def before_validate(self):
        set_leave_employee_details(self)
        if self.is_new():
            self.requested_by = frappe.session.user

    def validate(self):
        employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
        from sr_hrms.services.leave_settlement import assert_month_open
        assert_month_open(self.employee, self.leave_type, self.effective_date, self.effective_date)
        validate_employee_immutable(self)
        validate_leave_links(self)
        validate_date_range(self.effective_date, self.effective_date)
        ensure_leave_period_open(self.company, self.effective_date, self.effective_date)
        leave_type = get_leave_type(self.leave_type, self.company)
        if leave_type.is_leave_without_pay:
            frappe.throw(_("Leave Without Pay balances cannot be adjusted."))
        allocation = employee_gateway.get_value(
            "Leave Allocation",
            self.allocation,
            ["employee", "company", "leave_type"],
            as_dict=True,
        )
        if not allocation:
            frappe.throw(_("Leave Allocation {0} does not exist.").format(self.allocation))
        if allocation.employee != self.employee or allocation.company != self.company:
            frappe.throw(_("Leave Allocation must belong to this employee and company."))
        if allocation.leave_type != self.leave_type:
            frappe.throw(_("Leave Allocation must match the selected Leave Type."))
        if (self.adjustment_days or 0) <= 0:
            frappe.throw(_("Adjustment Days must be greater than zero."))
        if self.adjustment_type == "Deduct" and self.allocation:
            balance = employee_gateway.get_value("Leave Allocation", self.allocation, "balance_leaves") or 0
            if balance < self.adjustment_days:
                frappe.throw(_("Cannot deduct more than the current leave balance."))
        self._validate_status_change()

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Leave Balance Adjustments cannot be deleted."), frappe.PermissionError)

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Draft":
            frappe.throw(_("New Leave Balance Adjustments must start as Draft."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use the Leave Balance Adjustment actions to change Status."))
        if old_doc and old_doc.status in FINAL_STATUSES and old_doc.as_dict() != self.as_dict():
            frappe.throw(_("Final Leave Balance Adjustments cannot be edited."))

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None):
        require_company_hr_manager(self.company)
        if self.status != "Draft":
            frappe.throw(_("Only Draft adjustments can be approved."))
        delta = self.adjustment_days if self.adjustment_type == "Add" else -self.adjustment_days
        allocation = employee_gateway.get_doc("Leave Allocation", self.allocation)
        allocation.earned_leaves = (allocation.earned_leaves or 0) + delta
        allocation.calculate_balance()
        if allocation.earned_leaves < 0 or allocation.balance_leaves < 0:
            frappe.throw(_("This adjustment would make the allocation negative."))
        allocation.save(ignore_permissions=True)
        self.flags.workflow_action = True
        self.status = "Approved"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)
        create_leave_ledger_entry(
            employee=self.employee,
            company=self.company,
            leave_type=self.leave_type,
            posting_date=today(),
            transaction_type="Adjustment",
            leaves=delta,
            reference_doctype=self.doctype,
            reference_name=self.name,
            allocation=allocation.name,
            remarks=self.reason,
        )

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None):
        require_company_hr_manager(self.company)
        if self.status != "Draft":
            frappe.throw(_("Only Draft adjustments can be rejected."))
        if not review_notes:
            frappe.throw(_("Review Notes are required when rejecting an adjustment."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)

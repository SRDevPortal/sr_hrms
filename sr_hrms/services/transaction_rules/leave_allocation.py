from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document

from sr_hrms.services.attendance.rules import (
    validate_attendance_date,
    validate_company_link,
    validate_date_range,
    validate_employee_immutable,
)
from sr_hrms.services.leave import (
    create_leave_ledger_entry,
    ensure_leave_period_open,
    get_leave_type,
    set_leave_employee_details,
)


class Rules(Document):
    def before_validate(self):
        set_leave_employee_details(self)
        self.calculate_balance()

    def validate(self):
        validate_employee_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        validate_attendance_date(self.employee, self.from_date)
        validate_attendance_date(self.employee, self.to_date)
        validate_company_link(self, "leave_type", "Leave Type")
        validate_company_link(self, "leave_period", "Leave Period")
        ensure_leave_period_open(self.company, self.from_date, self.to_date)
        leave_type = get_leave_type(self.leave_type, self.company)
        if leave_type.is_leave_without_pay:
            frappe.throw(_("Leave Without Pay types do not need allocations."))
        numeric_fields = (
            "allocated_leaves",
            "carried_forward_leaves",
            "earned_leaves",
            "used_leaves",
            "expired_leaves",
            "encashed_leaves",
            "transferred_leaves",
        )
        if any((self.get(fieldname) or 0) < 0 for fieldname in numeric_fields):
            frappe.throw(_("Leave allocation values cannot be negative."))
        if self.balance_leaves < 0:
            frappe.throw(_("Leave balance cannot be negative."))
        self._validate_duplicate()

    def after_insert(self):
        if not self.total_allocated_leaves:
            # Monthly-earned allocations start at zero; credits create their own ledger entries.
            return
        create_leave_ledger_entry(
            employee=self.employee,
            company=self.company,
            leave_type=self.leave_type,
            posting_date=self.from_date,
            transaction_type="Allocation",
            leaves=self.total_allocated_leaves,
            reference_doctype=self.doctype,
            reference_name=self.name,
            allocation=self.name,
            remarks="Opening leave allocation",
        )

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Leave Allocations cannot be deleted."), frappe.PermissionError)

    def calculate_balance(self):
        self.total_allocated_leaves = (
            (self.allocated_leaves or 0)
            + (self.carried_forward_leaves or 0)
            + (self.earned_leaves or 0)
            - (self.expired_leaves or 0)
            - (self.encashed_leaves or 0)
            - (self.transferred_leaves or 0)
        )
        self.balance_leaves = self.total_allocated_leaves - (self.used_leaves or 0)

    def _validate_duplicate(self):
        duplicate = frappe.db.exists(
            "Leave Allocation",
            {
                "employee": self.employee,
                "leave_type": self.leave_type,
                "leave_period": self.leave_period,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("A Leave Allocation already exists for this employee, leave type, and period."))

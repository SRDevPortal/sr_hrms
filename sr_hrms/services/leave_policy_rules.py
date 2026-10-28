from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from sr_hrms.services.attendance.rules import clean_label, validate_company_immutable


class LeavePolicyRules(Document):
    def before_validate(self):
        self.policy_name = clean_label(self.policy_name)
        for row in self.leave_policy_details:
            if row.monthly_credit_from_annual:
                row.monthly_earned_leave = flt(flt(row.annual_allocation) / 12, 6)

    def validate(self):
        if (not self.is_new() and not getattr(self.flags, 'native_initial_activation', False)
                and frappe.db.exists("HR Policy Settings", {"leave_policy": self.name, "status": "Active"})):
            frappe.throw("This entitlement policy is published. Duplicate it and activate a new dated HR HRO policy version.")
        validate_company_immutable(self)
        if self.enable_monthly_accrual and not self.accrual_start_date:
            frappe.throw(_("Start Monthly Credits From is required when automatic credits are enabled."))
        duplicate = frappe.db.exists(
            "Leave Policy",
            {
                "company": self.company,
                "policy_name": self.policy_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(
                _("Leave Policy {0} already exists in company {1}.").format(self.policy_name, self.company)
            )
        seen = set()
        for row in self.leave_policy_details:
            if row.leave_type in seen:
                frappe.throw(_("Leave Type {0} appears more than once.").format(row.leave_type))
            seen.add(row.leave_type)
            if self.enable_monthly_accrual and frappe.db.get_value('Leave Type', row.leave_type, 'is_earned_leave'):
                frappe.throw(_('Migrate the native earned-leave schedule before enabling monthly credits for {0}.').format(row.leave_type))
            company = frappe.db.get_value("Leave Type", row.leave_type, "company")
            if company != self.company:
                frappe.throw(
                    _("Leave Type {0} must belong to company {1}.").format(row.leave_type, self.company)
                )
            for fieldname in (
                "annual_allocation",
                "monthly_earned_leave",
                "max_balance",
                "max_carry_forward",
            ):
                if (row.get(fieldname) or 0) < 0:
                    frappe.throw(_("Leave Policy Detail values cannot be negative."))
            if row.monthly_earned_leave and not row.annual_allocation:
                frappe.throw(_("Set Yearly Entitlement for {0}. Monthly credits are part of this entitlement, not extra leave.").format(row.leave_type))
            if (row.monthly_earned_leave or 0) > (row.annual_allocation or 0):
                frappe.throw(_("Monthly Credit cannot exceed Yearly Entitlement for {0}.").format(row.leave_type))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Leave Policies cannot be deleted; disable them instead."), frappe.PermissionError)

    @frappe.whitelist(methods=["POST"])
    def credit_monthly_leave(self):
        from sr_hrms.services.attendance.rules import require_company_hr_manager
        from sr_hrms.services.leave_accrual import accrue_policy
        require_company_hr_manager(self.company)
        return accrue_policy(self.name)

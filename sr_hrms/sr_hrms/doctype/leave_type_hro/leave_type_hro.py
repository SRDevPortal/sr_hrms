import frappe
from frappe import _

from sr_hrms.access.policies import get_accessible_company
from sr_hrms.sr_hrms.doctype.company_master import CompanyMaster

COMMON_LEAVE_TYPES = (
    "Party", "DH", "NH",
    "Casual Leave",
    "Sick Leave",
    "Earned Leave",
    "Leave Without Pay",
    "Maternity Leave",
    "Paternity Leave",
    "Bereavement Leave",
    "Compensatory Off",
    "Optional Holiday HRO",
    "Marriage Leave",
)


class LeaveTypeHRO(CompanyMaster):
    master_label_field = "leave_type_name"

    def before_validate(self):
        # Keep API compatibility with integrations that still send the legacy flag.
        if self.is_leave_without_pay:
            self.leave_category = "Leave Without Pay"
        self.leave_category = self.leave_category or "Paid Leave"

    def validate(self):
        super().validate()
        if self.leave_category not in {"Paid Leave", "Leave Without Pay"}:
            frappe.throw(_("Select Paid Leave or Leave Without Pay as the Leave Category."))
        if (self.max_continuous_days or 0) < 0:
            frappe.throw(_("Maximum Continuous Days cannot be negative."))
        self.is_leave_without_pay = int(self.leave_category == "Leave Without Pay")
        self.paid_leave = int(self.leave_category == "Paid Leave")
        # Entitlement behavior is governed by Leave Policy HRO, not this master.
        self.carry_forward = 0
        self.encashable = 0


@frappe.whitelist()
def get_leave_type_form_defaults():
    """Return a permission-safe company default and visible Leave Type HRO choices."""
    user = frappe.session.user
    if user == "Guest" or not frappe.has_permission("Leave Type HRO", "create", user=user):
        frappe.throw(_("You do not have permission to create Leave Types."), frappe.PermissionError)
    company = get_accessible_company(user)
    if user == "Administrator" and not company:
        companies = frappe.get_all("Company HRO", pluck="name", limit_page_length=2)
        company = companies[0] if len(companies) == 1 else None
    existing = (
        frappe.get_all(
            "Leave Type HRO",
            filters={"company": company, "disabled": 0},
            pluck="leave_type_name",
            order_by="leave_type_name asc",
            limit_page_length=0,
        )
        if company
        else []
    )
    return {
        "company": company,
        "leave_type_options": list(COMMON_LEAVE_TYPES),
        "existing_leave_types": existing,
    }

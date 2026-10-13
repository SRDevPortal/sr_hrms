import json
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today, now_datetime, flt
from sr_hrms.single_company import require_admin, resolve_company


class HRPolicySettingsHRO(Document):
    def validate(self):
        require_admin()
        self.company = resolve_company(self.company)
        old = self.get_doc_before_save()
        if old and old.status == "Active":
            frappe.throw("Active policies are immutable. Create a new policy version.")
        if self.is_new():
            self.status = "Draft"
            self.snapshot = None
            self.activated_by = None
            self.activated_on = None
        if self.status != "Draft" and not self.flags.activating:
            frappe.throw("Use Activate Policy to publish rules.")
        if frappe.db.get_value("Leave Policy HRO", self.leave_policy, "company") != self.company:
            frappe.throw("Leave Policy HRO must belong to this company.")
        if not 1 <= (self.comp_off_months or 0) <= 120:
            frappe.throw("Comp-off validity must be between 1 and 120 months.")
        if self.full_day_hours <= 0 or not 0 < self.half_day_hours <= self.full_day_hours:
            frappe.throw("Set positive half/full day thresholds, with half day no greater than full day.")
        if self.daily_divisor == "Fixed Days" and not 1 <= flt(self.fixed_days) <= 366:
            frappe.throw("Fixed divisor must be between 1 and 366 days.")
        for value in (self.special_dates or "").splitlines():
            if value.strip(): getdate(value.strip())

    @frappe.whitelist(methods=["POST"])
    def activate_policy(self):
        require_admin()
        self.reload()
        frappe.get_doc("Company HRO", self.company, for_update=True)
        if self.status != "Draft": frappe.throw("Only Draft policies can be activated.")
        day = getdate(self.effective_from)
        if day < getdate(today()):
            frappe.throw("Retroactive policy changes are not allowed.")
        if frappe.db.sql("SELECT name FROM `tabHR Policy Settings HRO` WHERE company=%s AND effective_from=%s AND status='Active' FOR UPDATE", (self.company, day)):
            frappe.throw("An active policy already exists for this effective date.")
        policy = frappe.get_doc("Leave Policy HRO", self.leave_policy)
        self.snapshot = json.dumps([dict(leave_type=r.leave_type, annual_allocation=r.annual_allocation,
            monthly_credit_from_annual=r.monthly_credit_from_annual, monthly_earned_leave=r.monthly_earned_leave,
            max_balance=r.max_balance, carry_forward=r.carry_forward, max_carry_forward=r.max_carry_forward,
            encashable=r.encashable) for r in policy.leave_policy_details], sort_keys=True)
        if day.day != 1:
            from sr_hrms.services.hr_policy import policy_for
            prior = policy_for(self.company, day)
            unchanged = ('leave_policy', 'snapshot', 'unused_leave_policy', 'leave_counting_basis',
                'daily_salary_basis', 'daily_divisor', 'fixed_days', 'comp_off_benefit',
                'comp_off_months', 'expiry_inclusive', 'eligible_holidays', 'eligible_weekly_offs',
                'special_dates', 'full_day_hours', 'half_day_hours', 'allow_hr_direct')
            if not prior or any((self.get(k) or '') != (prior.get(k) or '') for k in unchanged):
                frappe.throw("Benefit, salary and leave rules must start on the first of a future month. Only attendance automation can change mid-month.")
        self.status = "Active"
        self.activated_by = frappe.session.user
        self.activated_on = now_datetime()
        self.flags.activating = True
        self.save(ignore_permissions=True)

    def on_trash(self):
        if self.status == "Active": frappe.throw("Active policy history cannot be deleted.")

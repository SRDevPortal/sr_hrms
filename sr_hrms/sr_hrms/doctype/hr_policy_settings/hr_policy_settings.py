import json
import math
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, today, now_datetime, flt, cint
from sr_hrms.single_company import require_hr_settings, resolve_company


class HRPolicySettings(Document):
    def validate(self):
        require_hr_settings()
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
        if frappe.db.get_value("Leave Policy", self.leave_policy, "company") != self.company:
            frappe.throw("Leave Policy must belong to this company.")
        mode = self.get('comp_off_expiry_mode') or 'Calendar Months'
        if mode not in ('Days', 'Calendar Months', 'No Expiry'):
            frappe.throw('Choose Days, Calendar Months or No Expiry.')
        if mode == 'Calendar Months' and not 1 <= (self.comp_off_months or 0) <= 120:
            frappe.throw("Comp-off validity must be between 1 and 120 months.")
        if mode == 'Days' and not 1 <= (self.get('comp_off_days') or 0) <= 36500:
            frappe.throw('Comp-off validity must be between 1 and 36500 days.')
        allowed = ('Comp-off leave', 'Double pay', 'No benefit')
        for field in ('comp_off_benefit', 'weekly_off_benefit', 'holiday_benefit'):
            if self.get(field) and self.get(field) not in allowed:
                frappe.throw('Choose a valid work-day benefit.')
        def validate_multiplier(value):
            number = flt(value)
            if not math.isfinite(number) or number < 1 or number > 100:
                frappe.throw('Total-pay multiplier must be between 1 and 100.')
        validate_multiplier(self.get('total_pay_multiplier') if self.get('total_pay_multiplier') is not None else 2)
        seen = set()
        for row in self.get('employment_benefits') or []:
            if not row.employment_type or row.employment_type in seen:
                frappe.throw('Choose each employment type only once in benefit overrides.')
            seen.add(row.employment_type)
            owner = frappe.db.get_value('Employment Type', row.employment_type, 'company')
            if owner and owner != self.company:
                frappe.throw('Employment type must belong to this company.')
            for field in ('weekly_off_benefit', 'holiday_benefit'):
                if row.get(field) and row.get(field) not in allowed:
                    frappe.throw('Choose a valid work-day benefit override.')
            if row.get('total_pay_multiplier'):
                validate_multiplier(row.total_pay_multiplier)
        if self.full_day_hours <= 0 or not 0 < self.half_day_hours <= self.full_day_hours:
            frappe.throw("Set positive half/full day thresholds, with half day no greater than full day.")
        if self.daily_divisor == "Fixed Days" and not 1 <= flt(self.fixed_days) <= 366:
            frappe.throw("Fixed divisor must be between 1 and 366 days.")
        for value in (self.special_dates or "").splitlines():
            if value.strip(): getdate(value.strip())
        from sr_hrms.services.policy_options import validate_options
        validate_options(self)

    @frappe.whitelist(methods=["POST"])
    def activate_policy(self, initial_setup=0, date_override=0, reason=None):
        require_hr_settings()
        self.reload()
        self.company = resolve_company(self.company)
        self.check_permission('write')
        frappe.get_doc("Company", self.company, for_update=True)
        if self.status != "Draft": frappe.throw("Only Draft policies can be activated.")
        day = getdate(self.effective_from)
        from sr_hrms.services.initial_policy_setup import activation_override, validate_initial_assignment, record_activation_override
        override_reason = activation_override(self.company, date_override, reason)
        if day < getdate(today()) and not override_reason and not (cint(initial_setup) and self.get('assignment_only') and day.day == 1):
            frappe.throw("Retroactive policy changes are not allowed.")
        if override_reason and not self.get('assignment_only'):
            from frappe.utils import get_first_day
            employees = frappe.get_all('Employee', filters={'company': self.company}, pluck='name')
            validate_initial_assignment(self.company, employees, get_first_day(day))
        if not self.get('assignment_only') and frappe.db.sql("SELECT name FROM `tabHR Policy Settings` WHERE company=%s AND effective_from=%s AND status='Active' AND assignment_only=0 FOR UPDATE", (self.company, day)):
            frappe.throw("An active policy already exists for this effective date.")
        policy = frappe.get_doc("Leave Policy", self.leave_policy)
        self.snapshot = json.dumps([dict(leave_type=r.leave_type, annual_allocation=r.annual_allocation,
            monthly_credit_from_annual=r.monthly_credit_from_annual, monthly_earned_leave=r.monthly_earned_leave,
            max_balance=r.max_balance, carry_forward=r.carry_forward, max_carry_forward=r.max_carry_forward,
            encashable=r.encashable) for r in policy.leave_policy_details], sort_keys=True)
        if day.day != 1 and not override_reason:
            if self.get('assignment_only'):
                frappe.throw('Assigned policies must start on the first of a month.')
            from sr_hrms.services.hr_policy import policy_for
            prior = policy_for(self.company, day)
            unchanged = ('leave_policy', 'snapshot', 'unused_leave_policy', 'leave_counting_basis',
                'daily_salary_basis', 'daily_divisor', 'fixed_days', 'comp_off_benefit',
                'comp_off_months', 'expiry_inclusive', 'eligible_holidays', 'eligible_weekly_offs',
                'special_dates', 'full_day_hours', 'half_day_hours', 'allow_hr_direct',
                'comp_off_expiry_mode', 'comp_off_days', 'weekly_off_benefit', 'holiday_benefit',
                'total_pay_multiplier', 'ordinary_pay_included')
            def overrides(doc):
                return [(r.employment_type, r.weekly_off_benefit, r.holiday_benefit,
                         r.total_pay_multiplier) for r in doc.get('employment_benefits') or []]
            if prior and overrides(self) != overrides(prior):
                frappe.throw('Employment benefit overrides must start on the first of a future month.')
            if not prior or any((self.get(k) or '') != (prior.get(k) or '') for k in unchanged):
                frappe.throw("Benefit, salary and leave rules must start on the first of a future month. Only attendance automation can change mid-month.")
            from sr_hrms.services.policy_options import effective_options
            if effective_options(self) != effective_options(prior):
                frappe.throw('Optional policy changes must start on the first of a month.')
        self.status = "Active"
        self.activated_by = frappe.session.user
        self.activated_on = now_datetime()
        self.flags.activating = True
        self.save(ignore_permissions=True)
        if override_reason:
            record_activation_override(self, day, override_reason)

    def on_trash(self):
        if self.status == "Active": frappe.throw("Active policy history cannot be deleted.")

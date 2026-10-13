import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, flt, now_datetime, today

from sr_hrms.services.attendance.rules import (
    can_submit_employee_request,
    get_employee_request_defaults,
    require_company_hr_manager,
    request_fields_changed,
    set_employee_details,
    validate_attendance_date,
    validate_employee_immutable,
)
from sr_hrms.services.payroll import create_comp_off_ledger_entry
from sr_hrms.services.holiday_benefits import benefit_for, extra_pay, active_slip

FINAL_STATUSES = {"Approved", "Rejected", "Cancelled"}
REQUEST_FIELDS = ("employee", "company", "work_date", "comp_off_days", "reason", "credit_source")


@frappe.whitelist()
def get_request_defaults():
    return get_employee_request_defaults()


class CompOffRequestHRO(Document):
    def before_validate(self):
        set_employee_details(self)
        self.currency = frappe.db.get_value("Company HRO", self.company, "default_currency")
        if self.is_new() or self.status == "Draft":
            day = frappe.db.get_value("Attendance HRO", {"employee": self.employee,
                "attendance_date": self.work_date}, "attendance_status")
            self.benefit_type = benefit_for(self.company, day, self.work_date)
            self.extra_pay_amount = 0
        if self.is_new():
            if self.flags.hr_verified_work:
                require_company_hr_manager(self.company)
            self.credit_source = "HR HRO direct marking" if self.flags.hr_verified_work else "Employee HRO request"
            if self.flags.from_recorded_attendance:
                require_company_hr_manager(self.company)
                self.credit_source = "Recorded attendance"
            self.requested_by = frappe.session.user
            self.status = "Draft"
            self.reviewed_by = None
            self.reviewed_on = None
            self.review_notes = None
            self.expiry_date = None
            self.comp_off_ledger_entry = None
            self.cancellation_reason = None
        if not self.comp_off_days:
            self.comp_off_days = 1

    def validate(self):
        validate_employee_immutable(self)
        validate_attendance_date(self.employee, self.work_date)
        if (self.comp_off_days or 0) <= 0:
            frappe.throw(_("Comp Off Days must be greater than zero."))
        self._validate_status_change()

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.credit_source != self.credit_source:
            frappe.throw(_("Credit source cannot be changed."))
        if old_doc and old_doc.status != "Draft" and not getattr(self.flags, "workflow_action", False):
            if request_fields_changed(self, ("benefit_type", "extra_pay_amount")):
                frappe.throw(_("Benefit and extra pay are set by the approval workflow."))
        if self.is_new() and self.status != "Draft":
            frappe.throw(_("New Comp Off Requests must start as Draft."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use Comp Off Request HRO actions to change Status."))
        if old_doc and old_doc.status != "Draft":
            if request_fields_changed(self, REQUEST_FIELDS):
                frappe.throw(_("Submitted comp-off details cannot be edited. Cancel and create a new request."))
        if (
            old_doc and old_doc.status in FINAL_STATUSES
            and old_doc.as_dict() != self.as_dict()
            and not getattr(self.flags, "workflow_action", False)
        ):
            frappe.throw(_("Final Comp Off Requests cannot be edited."))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        if self.status != "Draft":
            frappe.throw(_("Only Draft Comp Off Requests can be submitted."))
        if not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot submit this Comp Off Request HRO."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Pending Approval"
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None):
        require_company_hr_manager(self.company)
        # Serialize competing requests for the same employee before reading credits.
        frappe.get_doc("Employee HRO", self.employee, for_update=True)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval Comp Off Requests can be approved."))
        self._validate_work_eligibility()
        from sr_hrms.services.hr_policy import policy_for, daily_rate, comp_expiry
        version = policy_for(self.company, self.work_date)
        self.policy_version = version.name if version else None
        day = frappe.db.get_value("Attendance HRO", {"employee": self.employee,
            "attendance_date": self.work_date}, "attendance_status")
        self.benefit_type = benefit_for(self.company, day, self.work_date)
        if self.benefit_type == "Double pay":
            from sr_hrms.services.payroll import get_active_salary_assignment
            assignment = get_active_salary_assignment(self.employee, self.company, self.work_date, self.work_date)
            if not assignment or flt(assignment.monthly_gross or assignment.base_salary) <= 0:
                frappe.throw(_("An approved salary assignment is required for double pay."))
            if version:
                rate, evidence = daily_rate(assignment, self.work_date, version)
                self.extra_pay_amount = flt(rate * self.comp_off_days, 2)
            else:
                self.extra_pay_amount = extra_pay(assignment.monthly_gross or assignment.base_salary, self.work_date, self.comp_off_days)
        self.flags.workflow_action = True
        self.status = "Approved"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.expiry_date = comp_expiry(self.company, self.work_date) if self.benefit_type == "Comp-off leave" else None
        self.save(ignore_permissions=True)
        if self.benefit_type == "Double pay":
            return
        entry = create_comp_off_ledger_entry(
            employee=self.employee,
            company=self.company,
            posting_date=today(),
            work_date=self.work_date,
            transaction_type="Earned",
            comp_off_days=self.comp_off_days,
            expiry_date=self.expiry_date,
            reference_doctype=self.doctype,
            reference_name=self.name,
            remarks="Comp-off earned for approved weekly off/holiday work.",
        )
        self.db_set("comp_off_ledger_entry", entry.name, update_modified=False)

    def _validate_work_eligibility(self):
        attendance = frappe.db.get_value("Attendance HRO", {
            "employee": self.employee, "company": self.company, "attendance_date": self.work_date,
        }, ["attendance_status", "processing_status", "working_hours", "shift_type"], as_dict=True)
        from sr_hrms.services.hr_policy import policy_for
        version = policy_for(self.company, self.work_date)
        from sr_hrms.services.holiday_benefits import eligible_off_day
        if not eligible_off_day(self.employee, self.company, self.work_date, version):
            frappe.throw(_("This date is not an eligible weekly off, company holiday or additional policy date."))
        if self.flags.hr_verified_work:
            require_company_hr_manager(self.company)
            if version and not version.allow_hr_direct:
                frappe.throw("Direct HR HRO credit is disabled by the applicable policy.")
            if not (self.reason or "").strip() or flt(self.comp_off_days) not in (0.5, 1):
                frappe.throw(_("HR HRO verification requires a reason and Half Day or Full Day credit."))
            eligible = 1
        else:
            special = version and str(self.work_date) in [d.strip() for d in (version.special_dates or "").splitlines()]
            if (not attendance or (attendance.attendance_status not in {"Weekly Off", "Holiday HRO"} and not special)
                    or attendance.processing_status not in {"Processed", "Locked", "Manual Override"}
                    or flt(attendance.working_hours) <= 0 or not attendance.shift_type):
                frappe.throw(_("Comp-off requires processed weekly-off or holiday attendance with worked hours and a shift."))
            policy_name = frappe.db.get_value("Shift Type HRO", attendance.shift_type, "attendance_policy")
            policy = frappe.get_doc("Attendance Policy HRO", policy_name)
            hours = flt(attendance.working_hours)
            full = version.full_day_hours if version else policy.minimum_hours_present
            half = version.half_day_hours if version else policy.minimum_hours_half_day
            eligible = (1 if hours >= flt(full) > 0 else 0.5 if hours >= flt(half) > 0 else 0)
        # A plain SELECT can reuse a snapshot established before the Employee HRO
        # lock was acquired. Use a current/locking read so a waiting approval
        # observes the preceding transaction's committed credit.
        credits = frappe.db.sql("""
            SELECT transaction_type, comp_off_days FROM `tabComp Off Ledger Entry HRO`
            WHERE employee=%s AND company=%s AND work_date=%s
              AND transaction_type IN ('Earned', 'Cancelled')
            FOR UPDATE
        """, (self.employee, self.company, self.work_date), as_dict=True)
        credited = sum(flt(row.comp_off_days) * (1 if row.transaction_type == "Earned" else -1)
                       for row in credits)
        paid = frappe.db.sql("""SELECT comp_off_days FROM `tabComp Off Request HRO`
            WHERE employee=%s AND company=%s AND work_date=%s AND status='Approved'
            AND benefit_type='Double pay' FOR UPDATE""",
            (self.employee, self.company, self.work_date), as_dict=True)
        credited += sum(flt(row.comp_off_days) for row in paid)
        opposite = frappe.db.exists("Comp Off Request HRO", {"employee": self.employee,
            "work_date": self.work_date, "status": "Approved",
            "benefit_type": ["!=", benefit_for(self.company, attendance.attendance_status if attendance else None, self.work_date)]})
        if opposite:
            frappe.throw(_("This date already has a different benefit. Cancel it before changing the benefit."))
        if flt(self.comp_off_days) > eligible - credited:
            frappe.throw(_("Requested comp-off exceeds eligible worked time or this date has already been credited."))

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None):
        require_company_hr_manager(self.company)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval Comp Off Requests can be rejected."))
        if not review_notes:
            frappe.throw(_("Review Notes are required when rejecting comp-off."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def cancel_request(self, reason=None):
        if self.status == "Approved":
            require_company_hr_manager(self.company)
            if not reason:
                frappe.throw(_("Cancellation Reason is required."))
            if self.benefit_type == "Double pay":
                frappe.get_doc("Employee HRO", self.employee, for_update=True)
                if active_slip(self.name):
                    frappe.throw(_("This benefit is included in payroll. Withdraw or reverse that payroll before cancelling."))
                self.flags.workflow_action = True
                self.status = "Cancelled"
                self.cancellation_reason = reason
                self.save(ignore_permissions=True)
                return
            from sr_hrms.services.payroll import get_comp_off_summary

            frappe.get_doc("Employee HRO", self.employee, for_update=True)
            available = get_comp_off_summary(self.employee, self.company)
            remaining = next((c.balance for c in available.credits if c.name == self.comp_off_ledger_entry), 0)
            if remaining < self.comp_off_days:
                frappe.throw(_("Used or expired comp-off cannot be cancelled. Reverse its leave usage first."))
            create_comp_off_ledger_entry(
                employee=self.employee,
                company=self.company,
                posting_date=today(),
                work_date=self.work_date,
                transaction_type="Cancelled",
                comp_off_days=self.comp_off_days,
                against_entry=self.comp_off_ledger_entry,
                reference_doctype=self.doctype,
                reference_name=self.name,
                remarks=reason,
            )
        elif self.status not in {"Draft", "Pending Approval"}:
            frappe.throw(_("This Comp Off Request HRO cannot be cancelled."))
        elif not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot cancel this Comp Off Request HRO."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Cancelled"
        self.cancellation_reason = reason
        self.save(ignore_permissions=True)

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Comp Off Requests cannot be deleted."), frappe.PermissionError)

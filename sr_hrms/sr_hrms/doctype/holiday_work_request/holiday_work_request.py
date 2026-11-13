from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import math

import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, flt, getdate, now_datetime, today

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


class HolidayWorkRequest(Document):
    def _reload_for_action(self):
        # Consistent lock order with attendance save/sync: employee, then request.
        employee = frappe.db.get_value(self.doctype, self.name, 'employee')
        if employee:
            employee_gateway.get_doc('Employee HRO', employee, for_update=True)
        self.flags.for_update = True
        self.reload()
        self.check_permission('read')

    def before_validate(self):
        set_employee_details(self)
        self.currency = employee_gateway.get_value("Company", self.company, "default_currency")
        if self.is_new() or self.status == "Draft":
            day = employee_gateway.get_value("Attendance", {"employee": self.employee,
                "attendance_date": self.work_date}, "attendance_status")
            self.benefit_type = benefit_for(self.company, day, self.work_date, self.employee)
            self.extra_pay_amount = 0
        if self.is_new():
            self.benefit_event = None
            self.benefit_employment_type = None
            self.approved_pay_multiplier = 0
            self.benefit_calculation = None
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
        if self.comp_off_days is None:
            self.comp_off_days = 1

    def validate(self):
        validate_employee_immutable(self)
        validate_attendance_date(self.employee, self.work_date)
        old = self.get_doc_before_save()
        historical_cancellation = (
            old and self.status == "Cancelled" and self.flags.workflow_action
            and self.comp_off_days == old.comp_off_days
            and getdate(self.work_date) == getdate(old.work_date)
            and math.isfinite(flt(self.comp_off_days)) and flt(self.comp_off_days) > 0
        )
        if flt(self.comp_off_days) not in (0.5, 1) and not historical_cancellation:
            frappe.throw(_("Choose Half Day or Full Day for comp-off."))
        if self.work_date and getdate(self.work_date) > getdate(today()) and not historical_cancellation:
            frappe.throw(_("Future work cannot be credited."))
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
            frappe.throw(_("Use Holiday Work Request actions to change Status."))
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
        self._reload_for_action()
        if self.status != "Draft":
            frappe.throw(_("Only Draft Comp Off Requests can be submitted."))
        if not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot submit this Holiday Work Request."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Pending Approval"
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None):
        self._reload_for_action()
        require_company_hr_manager(self.company)
        # Serialize competing requests for the same employee before reading credits.
        employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval Comp Off Requests can be approved."))
        self._validate_work_eligibility()
        from sr_hrms.services.hr_policy import policy_for, daily_rate, comp_expiry
        version = policy_for(self.company, self.work_date, self.employee)
        self.policy_version = version.name if version else None
        day = employee_gateway.get_value("Attendance", {"employee": self.employee,
            "attendance_date": self.work_date}, "attendance_status")
        from sr_hrms.services.holiday_benefits import resolved_benefit
        from sr_hrms.services.hr_policy import additional_compensation
        rule = resolved_benefit(self.company, day, self.work_date, self.employee)
        self.benefit_type = rule.benefit
        if rule.benefit == 'No benefit':
            frappe.throw('The applicable policy provides no additional benefit for this work date.')
        self.benefit_event = rule.event
        self.benefit_employment_type = rule.employment_type
        self.approved_pay_multiplier = rule.multiplier if rule.benefit == 'Double pay' else 0
        self.benefit_calculation = 'Compensatory leave; expiry is frozen at approval.'
        if self.benefit_type == "Double pay":
            from sr_hrms.services.payroll import get_active_salary_assignment
            assignment = get_active_salary_assignment(self.employee, self.company, self.work_date, self.work_date)
            if not assignment or flt(assignment.monthly_gross or assignment.base_salary) <= 0:
                frappe.throw(_("An approved salary assignment is required for double pay."))
            rate, evidence = daily_rate(assignment, self.work_date, version)
            self.extra_pay_amount = additional_compensation(rate, self.comp_off_days, rule)
            self.benefit_calculation = (f'{evidence}; {self.comp_off_days:g} worked days x '
                f'({rule.multiplier:g} total multiplier - {rule.ordinary_pay_included} ordinary wage included)'
                f' = {self.extra_pay_amount:g} additional pay')
        self.flags.workflow_action = True
        self.status = "Approved"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.expiry_date = comp_expiry(self.company, self.work_date, self.employee) if self.benefit_type == "Comp-off leave" else None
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
        # Current read after the employee lock: a prior transaction snapshot
        # must not approve evidence which a competing correction invalidated.
        rows = frappe.db.sql('''SELECT name, attendance_date, attendance_status, processing_status,
            working_hours, shift_type, in_time, out_time, manual_in_time,
            manual_out_time, first_checkin, last_checkout FROM `tabAttendance`
            WHERE employee=%s AND company=%s AND attendance_date=%s FOR UPDATE''',
            (self.employee, self.company, self.work_date), as_dict=True)
        attendance = rows[0] if rows else None
        native_leave = frappe.db.exists('Compensatory Leave Request', {'employee': self.employee,
            'docstatus': 1, 'work_from_date': ['<=', self.work_date], 'work_end_date': ['>=', self.work_date]})
        attendance_name = attendance.name if attendance else None
        native_pay = attendance_name and frappe.db.exists('Additional Salary', {'employee': self.employee,
            'ref_doctype': 'Attendance', 'ref_docname': attendance_name, 'docstatus': ['!=', 2]})
        if native_leave or native_pay:
            frappe.throw('A native leave or salary benefit already covers this work date. Reverse it before requesting another benefit.')
        from sr_hrms.services.holiday_benefits import has_future_work_times
        if attendance and has_future_work_times(attendance):
            frappe.throw('Future work times cannot be credited. Correct the attendance or wait until the work is completed.')
        from sr_hrms.services.hr_policy import policy_for
        version = policy_for(self.company, self.work_date, self.employee)
        from sr_hrms.services.holiday_benefits import has_work_evidence
        if version and not version.allow_hr_direct and attendance and not has_work_evidence(attendance):
            frappe.throw(_('Complete work times are required: direct credit without punches is disabled by policy.'))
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
            from sr_hrms.services.optional_work_policies import premium_day
            special = special or premium_day(version, self.work_date)
            if (not attendance or (attendance.attendance_status not in {"Weekly Off", "Holiday HRO"} and not special)
                    or attendance.processing_status not in {"Processed", "Locked", "Manual Override"}
                    or flt(attendance.working_hours) <= 0 or not attendance.shift_type):
                frappe.throw(_("Comp-off requires processed weekly-off or holiday attendance with worked hours and a shift."))
            policy_name = employee_gateway.get_value("Shift Type", attendance.shift_type, "attendance_policy")
            policy = employee_gateway.get_doc("Attendance Policy", policy_name)
            from sr_hrms.services.attendance.grace import benefit_hours
            hours = benefit_hours(attendance)
            from sr_hrms.services.hr_policy import benefit_thresholds
            from sr_hrms.services.holiday_benefits import work_event
            from sr_hrms.services.holiday_benefits import work_benefit_thresholds
            full, half = work_benefit_thresholds(version, self.employee, self.company, self.work_date, policy)
            eligible = (1 if hours >= flt(full) > 0 else 0.5 if hours >= flt(half) > 0 else 0)
        # A plain SELECT can reuse a snapshot established before the Employee HRO
        # lock was acquired. Use a current/locking read so a waiting approval
        # observes the preceding transaction's committed credit.
        credits = frappe.db.sql("""
            SELECT transaction_type, comp_off_days FROM `tabComp Off Ledger Entry`
            WHERE employee=%s AND company=%s AND work_date=%s
              AND transaction_type IN ('Earned', 'Cancelled')
            FOR UPDATE
        """, (self.employee, self.company, self.work_date), as_dict=True)
        credited = sum(flt(row.comp_off_days) * (1 if row.transaction_type == "Earned" else -1)
                       for row in credits)
        paid = frappe.db.sql("""SELECT comp_off_days FROM `tabHoliday Work Request`
            WHERE employee=%s AND company=%s AND work_date=%s AND status='Approved'
            AND benefit_type='Double pay' FOR UPDATE""",
            (self.employee, self.company, self.work_date), as_dict=True)
        credited += sum(flt(row.comp_off_days) for row in paid)
        opposite = employee_gateway.exists("Holiday Work Request", {"employee": self.employee,
            "work_date": self.work_date, "status": "Approved",
            "benefit_type": ["!=", benefit_for(self.company, attendance.attendance_status if attendance else None, self.work_date, self.employee)]})
        if opposite:
            frappe.throw(_("This date already has a different benefit. Cancel it before changing the benefit."))
        if flt(self.comp_off_days) > eligible - credited:
            frappe.throw(_("Requested comp-off exceeds eligible worked time or this date has already been credited."))

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None):
        self._reload_for_action()
        require_company_hr_manager(self.company)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval Comp Off Requests can be rejected."))
        if not (review_notes or '').strip():
            frappe.throw(_("Review Notes are required when rejecting comp-off."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def cancel_request(self, reason=None):
        self._reload_for_action()
        if self.status == "Approved":
            require_company_hr_manager(self.company)
            if not (reason or '').strip():
                frappe.throw(_("Cancellation Reason is required."))
            if self.benefit_type == "Double pay":
                employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
                if active_slip(self.name):
                    frappe.throw(_("This benefit is included in payroll. Withdraw or reverse that payroll before cancelling."))
                self.flags.workflow_action = True
                self.status = "Cancelled"
                self.cancellation_reason = reason
                self.save(ignore_permissions=True)
                return
            from sr_hrms.services.payroll import get_comp_off_summary

            employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
            available = get_comp_off_summary(self.employee, self.company, for_update=True)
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
            frappe.throw(_("This Holiday Work Request cannot be cancelled."))
        elif not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot cancel this Holiday Work Request."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Cancelled"
        self.cancellation_reason = reason
        self.save(ignore_permissions=True)

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Comp Off Requests cannot be deleted."), frappe.PermissionError)

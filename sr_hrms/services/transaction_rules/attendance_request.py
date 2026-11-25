from sr_hrms.single_company import can_manage_operational_document
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime

from sr_hrms.services.attendance.rules import (
    can_submit_employee_request,
    ensure_period_is_open,
    require_company_hr_manager,
    request_fields_changed,
    set_employee_details,
    validate_attendance_date,
    validate_date_range,
    validate_employee_immutable,
    validate_private_file,
)

FINAL_STATUSES = {"Rejected", "Applied"}
REQUEST_FIELDS = (
    "employee",
    "company",
    "request_type",
    "from_date",
    "to_date",
    "half_day",
    "half_day_date",
    "request_reason",
    "supporting_document",
)


class Rules(Document):
    def before_validate(self):
        set_employee_details(self)
        if self.is_new():
            self.requested_by = frappe.session.user
            self.status = "Draft"
            self.reviewed_by = None
            self.reviewed_on = None
            self.review_notes = None

    def validate(self):
        from sr_hrms.services import employee_gateway
        employee_gateway.get_doc('Employee HRO', self.employee, for_update=True)
        if self.request_type == 'NH':
            if self.half_day: frappe.throw('NH is a full calendar holiday.')
            from sr_hrms.services.attendance.processor import _effective_assignment
            from sr_hrms.services.leave import iter_dates
            for day in iter_dates(self.from_date, self.to_date):
                assignment = _effective_assignment('Work Schedule Assignment', self.employee, self.company, day)
                holiday_list = frappe.db.get_value('Work Schedule', assignment.work_schedule, 'holiday_list') if assignment else None
                if not holiday_list or not frappe.db.exists('Holiday', {'parent':holiday_list,'holiday_date':day,'holiday_type':'NH'}):
                    frappe.throw('NH requests must match NH dates in the assigned holiday calendar.')
        if self.request_type in {"Party", "DH"} and self.half_day:
            frappe.throw(_("Party and DH count as one full paid day; Half Day is not applicable."))
        validate_employee_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        validate_attendance_date(self.employee, self.from_date)
        validate_attendance_date(self.employee, self.to_date)
        if self.status not in ('Cancelled', 'Rejected'):
            from sr_hrms.services.short_leave import assert_no_overlap
            assert_no_overlap(self.employee, self.from_date, self.to_date)
        ensure_period_is_open(self.company, self.from_date, self.to_date, employee=self.employee)
        if self.status not in ('Cancelled', 'Rejected') and frappe.db.exists('Early Departure Request', {
                'employee': self.employee, 'attendance_date': ['between', [self.from_date, self.to_date]],
                'status': ['in', ['Pending Approval', 'Approved']]}):
            frappe.throw('Resolve overlapping early departure requests before applying attendance requests.')
        validate_private_file(self.supporting_document)
        if self.half_day:
            if not self.half_day_date:
                frappe.throw(_("Half Day Date is required."))
            if not getdate(self.from_date) <= getdate(self.half_day_date) <= getdate(self.to_date):
                frappe.throw(_("Half Day Date must fall within the request period."))
        else:
            self.half_day_date = None
        self._validate_status_change()
        self._validate_immutability()

    def on_trash(self):
        from sr_hrms.services.record_lifecycle import deleting
        if deleting(self): return
        if not can_manage_operational_document(self):
            frappe.throw(_("Attendance Requests cannot be deleted."), frappe.PermissionError)

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Draft":
            frappe.throw(_("New Attendance Requests must start as Draft."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use the Attendance Request workflow actions to change Status."))
        if old_doc and old_doc.status in FINAL_STATUSES and old_doc.as_dict() != self.as_dict():
            frappe.throw(_("Final Attendance Requests cannot be edited."))

    def _validate_immutability(self):
        old_doc = self.get_doc_before_save()
        if not old_doc or old_doc.status == "Draft":
            return
        if request_fields_changed(self, REQUEST_FIELDS):
            frappe.throw(_("Request details cannot be changed after submission."))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        if self.status != "Draft":
            frappe.throw(_("Only Draft requests can be submitted."))
        if not can_submit_employee_request(self.employee):
            frappe.throw(_("You cannot submit this employee's request."), frappe.PermissionError)
        self.flags.workflow_action = True
        self.status = "Pending Approval"
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None):
        require_company_hr_manager(self.company)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval requests can be approved."))
        self.flags.workflow_action = True
        self.status = "Approved"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)
        if getdate(self.from_date) <= getdate():
            frappe.enqueue(
                "sr_hrms.services.attendance.processor.run_attendance_processing",
                company=self.company,
                from_date=self.from_date,
                to_date=min(getdate(self.to_date), getdate()),
                employee=self.employee,
                trigger_type="Recalculation",
                queue="short",
                enqueue_after_commit=True,
                job_id=f"attendance-request::{self.name}",
                deduplicate=True,
            )

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None):
        require_company_hr_manager(self.company)
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval requests can be rejected."))
        if not review_notes:
            frappe.throw(_("Review Notes are required when rejecting a request."))
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        self.save(ignore_permissions=True)

    def mark_applied(self):
        if self.status != "Approved":
            frappe.throw(_("Only approved requests can be applied."))
        self.flags.workflow_action = True
        self.status = "Applied"
        self.save(ignore_permissions=True)

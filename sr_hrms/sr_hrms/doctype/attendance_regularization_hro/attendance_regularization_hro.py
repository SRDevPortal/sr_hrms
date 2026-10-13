import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime

from sr_hrms.services.attendance.rules import (
    ensure_period_is_open,
    can_submit_employee_request,
    require_company_hr_manager,
    request_fields_changed,
    set_employee_details,
    validate_attendance_date,
    validate_employee_immutable,
    validate_private_file,
)

FINAL_STATUSES = {"Rejected", "Applied"}
REQUEST_FIELDS = (
    "employee",
    "company",
    "attendance_date",
    "existing_attendance",
    "request_type",
    "requested_in_time",
    "requested_out_time",
    "reason",
    "supporting_document",
)


class AttendanceRegularizationHRO(Document):
    def before_validate(self):
        set_employee_details(self)
        if not can_submit_employee_request(self.employee):
            frappe.throw("You cannot request correction for this employee.", frappe.PermissionError)
        if self.is_new():
            self.requested_by = frappe.session.user
            self.status = "Draft"
            self.reviewed_by = None
            self.reviewed_on = None
            self.review_notes = None
            self.applied_attendance = None

    def validate(self):
        validate_employee_immutable(self)
        validate_attendance_date(self.employee, self.attendance_date)
        ensure_period_is_open(self.company, self.attendance_date)
        validate_private_file(self.supporting_document)
        if self.requested_in_time and self.requested_out_time:
            if get_datetime(self.requested_in_time) >= get_datetime(self.requested_out_time):
                frappe.throw(_("Requested IN Time must be before Requested OUT Time."))
        self._validate_links()
        self._validate_status_change()
        self._validate_immutability()
        self._validate_open_request()

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Attendance Regularization HRO records cannot be deleted."), frappe.PermissionError)

    def _validate_links(self):
        for fieldname in ("existing_attendance", "applied_attendance"):
            value = self.get(fieldname)
            if not value:
                continue
            row = frappe.db.get_value("Attendance HRO", value, ["employee", "company"], as_dict=True)
            if not row or row.employee != self.employee or row.company != self.company:
                frappe.throw(_("Linked Attendance HRO must belong to this employee and company."))

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Draft":
            frappe.throw(_("New Attendance Regularization HRO requests must start as Draft."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use the Attendance Regularization HRO workflow actions to change Status."))
        if old_doc and old_doc.status in FINAL_STATUSES and old_doc.as_dict() != self.as_dict():
            frappe.throw(_("Final Attendance Regularization HRO records cannot be edited."))

    def _validate_open_request(self):
        if self.status in FINAL_STATUSES:
            return
        duplicate = frappe.db.exists(
            "Attendance Regularization HRO",
            {
                "employee": self.employee,
                "attendance_date": self.attendance_date,
                "status": ["not in", list(FINAL_STATUSES)],
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("An open regularization request already exists for this date."))

    def _validate_immutability(self):
        old_doc = self.get_doc_before_save()
        if not old_doc or old_doc.status == "Draft":
            return
        if request_fields_changed(self, REQUEST_FIELDS):
            frappe.throw(_("Request details cannot be changed after submission."))

    @frappe.whitelist(methods=["POST"])
    def submit_for_approval(self):
        if not can_submit_employee_request(self.employee):
            frappe.throw("You cannot submit this request.", frappe.PermissionError)
        if self.status != "Draft":
            frappe.throw(_("Only Draft requests can be submitted."))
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
        frappe.enqueue(
            "sr_hrms.services.attendance.processor.run_attendance_processing",
            company=self.company,
            from_date=self.attendance_date,
            to_date=self.attendance_date,
            employee=self.employee,
            trigger_type="Recalculation",
            queue="short",
            enqueue_after_commit=True,
            job_id=f"attendance-regularization::{self.name}",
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

    def mark_applied(self, attendance):
        if self.status != "Approved":
            frappe.throw(_("Only approved requests can be applied."))
        self.flags.workflow_action = True
        self.status = "Applied"
        self.applied_attendance = attendance
        self.save(ignore_permissions=True)

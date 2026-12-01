from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate, now_datetime, today, add_days
from sr_hrms.services import request_approval as routing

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


class AttendanceRegularization(Document):
    def before_validate(self):
        set_employee_details(self)
        routing.guard(self)
        frappe.db.sql('select name from `tabEmployee` where name=%s for update', self.employee)
        if not routing.active(self) and not can_submit_employee_request(self.employee):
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
        ensure_period_is_open(self.company, self.attendance_date, employee=self.employee)
        validate_private_file(self.supporting_document)
        self._validate_times()
        if self.requested_in_time and self.requested_out_time:
            if get_datetime(self.requested_in_time) >= get_datetime(self.requested_out_time):
                frappe.throw(_("Requested IN Time must be before Requested OUT Time."))
        self._validate_links()
        self._validate_status_change()
        self._validate_immutability()
        self._validate_open_request()

    def on_trash(self):
        from sr_hrms.services.record_lifecycle import deleting
        if deleting(self): return
        if not can_manage_operational_document(self):
            frappe.throw(_("Attendance Regularization records cannot be deleted."), frappe.PermissionError)

    def _validate_links(self):
        for fieldname in ("existing_attendance", "applied_attendance"):
            value = self.get(fieldname)
            if not value:
                continue
            row = frappe.db.get_value("Attendance", value, ["employee", "company", "attendance_date"], as_dict=True)
            if not row or row.employee != self.employee or row.company != self.company or getdate(row.attendance_date) != getdate(self.attendance_date):
                frappe.throw(_("Linked Attendance must belong to this employee, company and attendance date."))

    def _validate_times(self):
        day = getdate(self.attendance_date)
        if day > getdate(today()):
            frappe.throw(_('Future attendance cannot be corrected.'))
        start = get_datetime(self.requested_in_time) if self.requested_in_time else None
        end = get_datetime(self.requested_out_time) if self.requested_out_time else None
        if start and start.date() != day:
            frappe.throw(_('Requested IN must be on the attendance date.'))
        if end and end.date() not in (day, getdate(add_days(day, 1))):
            frappe.throw(_('Requested OUT must be on the attendance date or the following day.'))
        if any(value and value > now_datetime() for value in (start, end)):
            frappe.throw(_('Corrected times cannot be in the future.'))
        if start and end and (end - start).total_seconds() > 86400:
            frappe.throw(_('The corrected work interval cannot exceed 24 hours.'))
        if self.status not in ('Draft', 'Rejected'):
            if not start and not end:
                frappe.throw(_('Enter at least one corrected IN or OUT time.'))
            if self.request_type == 'Missing IN' and not start:
                frappe.throw(_('Enter the missing IN time.'))
            if self.request_type == 'Missing OUT' and not end:
                frappe.throw(_('Enter the missing OUT time.'))

    def _reload_for_action(self):
        self.check_permission('read')
        frappe.db.sql('select name from `tabAttendance Regularization` where name=%s for update', self.name)
        self.reload()

    def _validate_status_change(self):
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Draft":
            frappe.throw(_("New Attendance Regularization requests must start as Draft."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "workflow_action", False):
            frappe.throw(_("Use the Attendance Regularization workflow actions to change Status."))
        if old_doc and old_doc.status in FINAL_STATUSES and old_doc.as_dict() != self.as_dict():
            frappe.throw(_("Final Attendance Regularization records cannot be edited."))

    def _validate_open_request(self):
        if self.status in FINAL_STATUSES:
            return
        duplicate = frappe.db.exists(
            "Attendance Regularization",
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
        self._reload_for_action()
        if not can_submit_employee_request(self.employee):
            frappe.throw("You cannot submit this request.", frappe.PermissionError)
        if self.status != "Draft":
            frappe.throw(_("Only Draft requests can be submitted."))
        self.flags.workflow_action = True
        self.status = "Pending Approval"
        routing.submit(self)
        with routing.action(self):
            self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def approve(self, review_notes=None, expected_stage=None):
        self._reload_for_action()
        if self.status == 'Applied':
            require_company_hr_manager(self.company)
            return self
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval requests can be approved."))
        frappe.db.savepoint('regularization_approval')
        try:
            final = routing.review(self, expected_stage, review_notes)
            if not final:
                with routing.action(self): self.save(ignore_permissions=True)
                return self
            self.flags.workflow_action = True
            self.status = "Approved"
            self.reviewed_by = frappe.session.user
            self.reviewed_on = now_datetime()
            self.review_notes = review_notes
            with routing.action(self): self.save(ignore_permissions=True)
            self._apply_attendance()
        except Exception:
            frappe.db.rollback(save_point='regularization_approval')
            self.reload()
            raise
        return self

    @frappe.whitelist(methods=['POST'])
    def apply_approved(self):
        self._reload_for_action()
        require_company_hr_manager(self.company)
        if self.status == 'Applied':
            return self
        if self.status != 'Approved':
            frappe.throw(_('Only approved corrections can be retried.'))
        frappe.db.savepoint('regularization_retry')
        try:
            self.validate()
            self._apply_attendance()
        except Exception:
            frappe.db.rollback(save_point='regularization_retry')
            self.reload()
            raise
        return self

    def _apply_attendance(self):
        from sr_hrms.services.attendance.processor import (
            process_employee_attendance, _approved_leave, _approved_attendance_request)
        frappe.db.sql('select name from `tabEmployee` where name=%s for update', self.employee)
        frappe.db.sql('select name from `tabAttendance Period` where company=%s and from_date<=%s and to_date>=%s for update',
                      (self.company, self.attendance_date, self.attendance_date))
        ensure_period_is_open(self.company, self.attendance_date, employee=self.employee)
        current = frappe.db.get_value('Attendance', {'employee':self.employee, 'attendance_date':self.attendance_date},
                                      ['source','processing_status'], as_dict=True)
        if current and (current.source == 'Manual' or current.processing_status in ('Manual Override','Locked')):
            frappe.throw(_('This attendance is manually marked or locked. Use Mark Attendance for editable manual records; locked records must be reopened through the authorized workflow.'))
        if _approved_leave(self.employee, self.attendance_date) or _approved_attendance_request(self.employee, self.attendance_date):
            frappe.throw(_('Resolve the approved leave or work-arrangement request before applying a time correction.'))
        process_employee_attendance(self.employee, self.attendance_date)
        self.reload()
        if self.status != 'Applied':
            frappe.throw(_('Correction could not be applied. Provide a complete valid IN/OUT pair, using recorded punches or corrected times, and check the work schedule and shift.'))

    @frappe.whitelist(methods=['POST'])
    def return_for_correction(self, review_notes=None, expected_stage=None):
        self._reload_for_action()
        require_company_hr_manager(self.company)
        if self.status not in ('Pending Approval', 'Approved'):
            frappe.throw(_('Only pending or unapplied approved requests can be returned.'))
        if not (review_notes or '').strip():
            frappe.throw(_('Explain what needs correcting.'))
        self.flags.workflow_action = True
        self.status = 'Draft'
        self.review_notes = review_notes.strip()
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        routing.history(self, 'Returned for correction', review_notes)
        self.custom_sr_approval_stage = None
        with routing.action(self): self.save(ignore_permissions=True)
        return self

    @frappe.whitelist(methods=["POST"])
    def reject(self, review_notes=None, expected_stage=None):
        self._reload_for_action()
        if self.status != "Pending Approval":
            frappe.throw(_("Only Pending Approval requests can be rejected."))
        if not review_notes:
            frappe.throw(_("Review Notes are required when rejecting a request."))
        routing.review(self, expected_stage, review_notes, reject=True)
        self.flags.workflow_action = True
        self.status = "Rejected"
        self.reviewed_by = frappe.session.user
        self.reviewed_on = now_datetime()
        self.review_notes = review_notes
        with routing.action(self): self.save(ignore_permissions=True)

    def mark_applied(self, attendance):
        if self.status != "Approved":
            frappe.throw(_("Only approved requests can be applied."))
        self.flags.workflow_action = True
        self.status = "Applied"
        self.applied_attendance = attendance
        self.save(ignore_permissions=True)

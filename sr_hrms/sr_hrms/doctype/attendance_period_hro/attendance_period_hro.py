import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime, today

from sr_hrms.services.attendance.rules import (
    clean_label,
    require_company_hr_manager,
    validate_company_immutable,
    validate_date_range,
)


class AttendancePeriodHRO(Document):
    def before_validate(self):
        self.period_name = clean_label(self.period_name)

    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        self._validate_overlap()
        old_doc = self.get_doc_before_save()
        if self.is_new() and self.status != "Open":
            frappe.throw(_("New Attendance HRO Periods must start as Open."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "period_action", False):
            frappe.throw(_("Use the Attendance Period HRO actions to change Status."))
        if old_doc and old_doc.status == "Closed" and not getattr(self.flags, "period_action", False):
            protected = ("period_name", "company", "from_date", "to_date")
            if any(old_doc.get(fieldname) != self.get(fieldname) for fieldname in protected):
                frappe.throw(_("A closed Attendance Period HRO cannot be edited."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Attendance HRO Periods cannot be deleted."), frappe.PermissionError)

    def _validate_overlap(self):
        for row in frappe.get_all(
            "Attendance Period HRO",
            filters={"company": self.company, "name": ["!=", self.name or ""]},
            fields=["name", "from_date", "to_date"],
            limit_page_length=0,
        ):
            overlaps = getdate(self.from_date) <= getdate(row.to_date) and getdate(row.from_date) <= getdate(
                self.to_date
            )
            if overlaps:
                frappe.throw(_("Attendance Period HRO overlaps with {0}.").format(row.name))

    @frappe.whitelist(methods=["POST"])
    def start_processing(self):
        require_company_hr_manager(self.company)
        if self.status not in {"Open", "Reopened"}:
            frappe.throw(_("Only an open period can start processing."))
        self.flags.period_action = True
        self.status = "Processing"
        self.save(ignore_permissions=True)
        frappe.enqueue(
            "sr_hrms.services.attendance.processor.run_attendance_processing",
            company=self.company,
            from_date=self.from_date,
            to_date=min(getdate(self.to_date), getdate(today())),
            trigger_type="Manual",
            queue="short",
            enqueue_after_commit=True,
            job_id=f"attendance-period::{self.name}",
            deduplicate=True,
        )

    @frappe.whitelist(methods=["POST"])
    def close_period(self):
        require_company_hr_manager(self.company)
        if self.status not in {"Open", "Processing", "Reopened"}:
            frappe.throw(_("This Attendance Period HRO cannot be closed."))
        self._validate_ready_to_close()
        self.flags.period_action = True
        self.status = "Closed"
        self.closed_by = frappe.session.user
        self.closed_on = now_datetime()
        self.save(ignore_permissions=True)

    @frappe.whitelist(methods=["POST"])
    def reopen_period(self, reason=None):
        require_company_hr_manager(self.company)
        if self.status != "Closed":
            frappe.throw(_("Only a closed Attendance Period HRO can be reopened."))
        if not reason:
            frappe.throw(_("Reopening Reason is required."))
        self.flags.period_action = True
        self.status = "Reopened"
        self.reopened_by = frappe.session.user
        self.reopened_on = now_datetime()
        self.reopening_reason = reason
        self.save(ignore_permissions=True)

    def _validate_ready_to_close(self):
        from sr_hrms.services.attendance.processor import run_attendance_processing

        # Reprocess the entire period now: a historic or employee-only log is not
        # proof that all current employee/date combinations have been evaluated.
        log = run_attendance_processing(self.company, self.from_date, self.to_date)
        if frappe.db.get_value("Attendance Processing Log HRO", log, "status") != "Completed":
            frappe.throw(_("Resolve attendance processing errors before closing this period."))
        completed_log = frappe.db.exists(
            "Attendance Processing Log HRO",
            {
                "company": self.company,
                "from_date": ["<=", self.from_date],
                "to_date": [">=", self.to_date],
                "status": "Completed",
            },
        )
        if not completed_log:
            frappe.throw(_("A successful processing run covering this period is required."))
        exception = frappe.db.exists(
            "Attendance HRO",
            {
                "company": self.company,
                "attendance_date": ["between", [self.from_date, self.to_date]],
                "processing_status": ["in", ["Draft", "Exception"]],
            },
        )
        if exception:
            frappe.throw(_("Resolve all Draft and Exception Attendance HRO records before closing."))
        pending_checks = (
            (
                "Attendance Request HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.to_date],
                    "to_date": [">=", self.from_date],
                },
            ),
            (
                "Attendance Regularization HRO",
                {
                    "company": self.company,
                    "status": ["in", ["Pending Approval", "Approved"]],
                    "attendance_date": ["between", [self.from_date, self.to_date]],
                },
            ),
            (
                "Leave Application HRO",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.to_date],
                    "to_date": [">=", self.from_date],
                },
            ),
        )
        for doctype, filters in pending_checks:
            if frappe.db.exists(doctype, filters):
                frappe.throw(_("{0} has unresolved records in this period.").format(doctype))

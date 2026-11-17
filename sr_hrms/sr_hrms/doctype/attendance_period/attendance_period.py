from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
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


class AttendancePeriod(Document):
    def before_validate(self):
        self.period_name = clean_label(self.period_name)

    def validate(self):
        validate_company_immutable(self)
        validate_date_range(self.from_date, self.to_date)
        from sr_hrms.services.attendance.period_scope import validate
        validate(self, self.get_doc_before_save())
        frappe.get_doc('Company', self.company, for_update=True)
        self._validate_overlap()
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.status == 'Processing' and not getattr(self.flags, 'period_action', False):
            if any(old_doc.get(f) != self.get(f) for f in ('company', 'from_date', 'to_date')):
                frappe.throw(_('Dates and company cannot change while processing.'))

        if self.is_new() and self.status != "Open":
            frappe.throw(_("New Attendance Periods must start as Open."))
        if old_doc and old_doc.status != self.status and not getattr(self.flags, "period_action", False):
            frappe.throw(_("Use the Attendance Period actions to change Status."))
        if old_doc and old_doc.status == "Closed" and not getattr(self.flags, "period_action", False):
            protected = ("period_name", "company", "from_date", "to_date")
            if any(old_doc.get(fieldname) != self.get(fieldname) for fieldname in protected):
                frappe.throw(_("A closed Attendance Period cannot be edited."))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Attendance Periods cannot be deleted."), frappe.PermissionError)

    def _validate_overlap(self):
        for row in frappe.get_all(
            "Attendance Period",
            filters={"company": self.company, "name": ["!=", self.name or ""]},
            fields=["name", "from_date", "to_date"],
            limit_page_length=0,
        ):
            overlaps = getdate(self.from_date) <= getdate(row.to_date) and getdate(row.from_date) <= getdate(
                self.to_date
            )
            from sr_hrms.services.attendance.period_scope import employees, intersects
            if overlaps and intersects(employees(self), employees(row.name)):
                frappe.throw(_("Attendance Period overlaps with {0}.").format(row.name))

    @frappe.whitelist(methods=["POST"])
    def start_processing(self):
        from sr_hrms.services.attendance.period_processing import queue_period
        return queue_period(self, close=False)

    @frappe.whitelist()
    def get_processing_status(self):
        self.check_permission('read')
        from sr_hrms.services.attendance.period_processing import processing_health
        return processing_health(frappe.get_doc('Attendance Period', self.name))

    @frappe.whitelist(methods=["POST"])
    def close_period(self):
        from sr_hrms.services.attendance.period_processing import queue_period
        return queue_period(self, close=True)

    @frappe.whitelist(methods=["POST"])
    def reopen_period(self, reason=None):
        require_company_hr_manager(self.company)
        if self.status != "Closed":
            frappe.throw(_("Only a closed Attendance Period can be reopened."))
        if not reason:
            frappe.throw(_("Reopening Reason is required."))
        self.flags.period_action = True
        self.status = "Reopened"
        self.reopened_by = frappe.session.user
        self.reopened_on = now_datetime()
        self.reopening_reason = reason
        self.save(ignore_permissions=True)

    def _validate_ready_to_close(self):
        from sr_hrms.services.attendance.period_scope import employees, employee_filter
        selected = employees(self)
        selection = employee_filter(selected)
        # Processing coverage is supplied by the current background run, never
        # inferred from an old employee-only processing log.
        exception = frappe.db.exists(
            "Attendance",
            {
                "company": self.company,
                "attendance_date": ["between", [self.from_date, self.to_date]],
                "processing_status": ["in", ["Draft", "Exception"]],
                **selection,
            },
        )
        if exception:
            frappe.throw(_("Resolve all Draft and Exception Attendance records before closing."))
        pending_checks = (
            (
                "Attendance Request",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.to_date],
                    "to_date": [">=", self.from_date],
                },
            ),
            (
                "Attendance Regularization",
                {
                    "company": self.company,
                    "status": ["in", ["Pending Approval", "Approved"]],
                    "attendance_date": ["between", [self.from_date, self.to_date]],
                },
            ),
            (
                "Leave Application",
                {
                    "company": self.company,
                    "status": "Pending Approval",
                    "from_date": ["<=", self.to_date],
                    "to_date": [">=", self.from_date],
                },
            ),
        )
        for doctype, filters in pending_checks:
            filters.update(selection)
            if frappe.db.exists(doctype, filters):
                frappe.throw(_("{0} has unresolved records in this period.").format(doctype))
        for doctype in ('Attendance Permission Request', 'Early Departure Request', 'Overtime Approval', 'Short Leave Request'):
            # Current read after the period lock, including requests committed
            # while this closure was waiting for that lock.
            clause = ' AND employee IN %(employees)s' if selected is not None else ''
            if frappe.db.sql(f'''SELECT name FROM `tab{doctype}`
                    WHERE company=%(company)s AND status='Pending Approval'
                      AND attendance_date BETWEEN %(start)s AND %(end)s {clause} LIMIT 1 FOR UPDATE''',
                    dict(company=self.company,start=self.from_date,end=self.to_date,employees=tuple(sorted(selected or [])))):
                frappe.throw(_('{0} has unresolved records in this period.').format(doctype))
        from sr_hrms.services.policy_overtime import validate_reviewed_overtime
        validate_reviewed_overtime(self.company, self.from_date, self.to_date, employees=selected)

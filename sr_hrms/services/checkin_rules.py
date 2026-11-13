from sr_hrms.single_company import can_manage_operational_document
import frappe
from sr_hrms.services import employee_gateway
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, format_datetime, getdate, now_datetime

from sr_hrms.services.attendance.rules import (
    employee_for_user,
    ensure_period_is_open,
    is_employee_self_service,
    set_employee_details,
    validate_attendance_date,
    validate_company_link,
    validate_employee_immutable,
)

IMMUTABLE_FIELDS = (
    "employee",
    "company",
    "time",
    "log_type",
    "source",
    "shift_type",
    "device_id",
    "biometric_user_id",
    "latitude",
    "longitude",
    "location_description",
    "imported_record_id",
)


def make_checkin_title(timestamp, log_type):
    if not timestamp:
        return ""
    formatted = format_datetime(timestamp, "dd MMM yyyy, hh:mm a")
    return f"{formatted} - {log_type}" if log_type else formatted


@frappe.whitelist(methods=["POST"])
def create_web_punch(log_type):
    """Create a server-timed IN/OUT punch for the Employee HRO linked to this session."""
    if frappe.session.user == "Guest":
        frappe.throw(_("Please sign in before recording a punch."), frappe.AuthenticationError)

    log_type = str(log_type or "").strip().upper()
    if log_type not in {"IN", "OUT"}:
        frappe.throw(_("Punch type must be IN or OUT."))

    employee = employee_for_user()
    if not employee:
        frappe.throw(_("Your user account is not linked to an Employee HRO."), frappe.PermissionError)

    employee_details = employee_gateway.get_value(
        "Employee HRO",
        employee,
        ["company", "status"],
        as_dict=True,
    )
    if not employee_details or employee_details.status != "Active":
        frappe.throw(_("Only an active Employee HRO can record a punch."))

    employee_gateway.get_doc("Employee HRO", employee, for_update=True)
    punch_time = now_datetime()
    validate_attendance_date(employee, punch_time)
    _validate_web_punch_sequence(employee, punch_time, log_type)
    checkin = employee_gateway.get_doc(
        {
            "doctype": "Employee Checkin",
            "employee": employee,
            "time": punch_time,
            "log_type": log_type,
            "source": "Web",
        }
    ).insert()

    punch_date = getdate(checkin.time)
    frappe.enqueue(
        "sr_hrms.services.attendance.processor.run_attendance_processing",
        company=checkin.company,
        employee=checkin.employee,
        from_date=add_days(punch_date, -1),
        to_date=punch_date,
        trigger_type="Manual",
        queue="short",
        enqueue_after_commit=True,
        job_id=f"web-punch-attendance::{checkin.name}",
        deduplicate=True,
    )
    return {
        "name": checkin.name,
        "employee": checkin.employee,
        "log_type": checkin.log_type,
        "time": checkin.time,
    }


def _validate_web_punch_sequence(employee, punch_time, log_type):
    from sr_hrms.services.punch_sequence import validate_punch
    company = employee_gateway.get_value("Employee HRO", employee, "company")
    return validate_punch(employee, company, punch_time, log_type)


@frappe.whitelist()
def get_punch_state():
    employee = employee_for_user()
    if not employee:
        frappe.throw("Employee HRO account required.", frappe.PermissionError)
    from sr_hrms.services.punch_sequence import state
    company = employee_gateway.get_value("Employee HRO", employee, "company")
    day, rows = state(employee, company, now_datetime())
    from sr_hrms.services.punch_sequence import multiple_pairs_enabled
    if multiple_pairs_enabled(employee, company, day):
        from frappe.utils import get_datetime
        last = max(rows, key=lambda r: get_datetime(r.time)) if rows else None
        return dict(date=str(day), can_in=not last or last.log_type == 'OUT',
                    can_out=bool(last and last.log_type == 'IN'), completed=False)
    has_in = any(r.log_type == "IN" for r in rows)
    has_out = any(r.log_type == "OUT" for r in rows)
    return dict(date=str(day), can_in=not rows, can_out=has_in and not has_out,
                completed=has_out)


class CheckinRules(Document):
    def before_validate(self):
        self.imported_record_id = self.imported_record_id or None
        if self.is_new() and is_employee_self_service():
            self.employee = employee_for_user()
            self.time = now_datetime()
            self.source = "Web"
            self.device_id = None
            self.biometric_user_id = None
            self.imported_record_id = None
        set_employee_details(self, self.time)
        self.checkin_title = make_checkin_title(self.time, self.log_type)

    def validate(self):
        if self.is_new() and is_employee_self_service():
            employee = employee_gateway.get_doc("Employee HRO", self.employee, for_update=True)
            if employee.status != "Active":
                frappe.throw(_("Only an active Employee HRO can record a punch."))
            validate_attendance_date(self.employee, self.time)
            _validate_web_punch_sequence(self.employee, self.time, self.log_type)
        if self.is_new():
            _validate_web_punch_sequence(self.employee, self.time, self.log_type)
        validate_employee_immutable(self)
        validate_company_link(self, "shift_type", "Shift Type")
        ensure_period_is_open(self.company, self.time, employee=self.employee)
        self._validate_coordinates()
        self._validate_duplicate()
        self._validate_immutability()

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Employee HRO Checkins are immutable and cannot be deleted."), frappe.PermissionError)

    def _validate_coordinates(self):
        if self.latitude is not None and not -90 <= self.latitude <= 90:
            frappe.throw(_("Latitude must be between -90 and 90."))
        if self.longitude is not None and not -180 <= self.longitude <= 180:
            frappe.throw(_("Longitude must be between -180 and 180."))

    def _validate_duplicate(self):
        filters = {
            "employee": self.employee,
            "time": self.time,
            "log_type": self.log_type,
            "name": ["!=", self.name or ""],
        }
        if employee_gateway.exists("Employee Checkin", filters):
            frappe.throw(_("A matching Employee Checkin already exists."))
        if self.imported_record_id:
            imported = employee_gateway.exists(
                "Employee Checkin",
                {
                    "source": self.source,
                    "imported_record_id": self.imported_record_id,
                    "name": ["!=", self.name or ""],
                },
            )
            if imported:
                frappe.throw(_("This imported check-in record already exists."))

    def _validate_immutability(self):
        old_doc = self.get_doc_before_save()
        from frappe.utils import get_datetime
        evidence_changed = old_doc and (
            get_datetime(old_doc.time) != get_datetime(self.time)
            or any((old_doc.get(f) or None) != (self.get(f) or None)
                   for f in ('employee', 'company', 'log_type')))
        if evidence_changed:
            employee_gateway.get_doc('Employee HRO', old_doc.employee, for_update=True)
            linked = frappe.db.sql('''SELECT name FROM `tabAttendance`
                WHERE first_checkin=%s OR last_checkout=%s LIMIT 1 FOR UPDATE''', (self.name, self.name))
            if linked:
                frappe.throw(_('This punch is used by attendance. Use Attendance Regularization; recorded evidence cannot be edited in place.'))
        if not old_doc or frappe.session.user == "Administrator":
            return
        if any(old_doc.get(fieldname) != self.get(fieldname) for fieldname in IMMUTABLE_FIELDS):
            frappe.throw(_("Employee HRO Checkins cannot be edited. Use Attendance Regularization."))

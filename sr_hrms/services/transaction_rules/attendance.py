from sr_hrms.single_company import can_manage_operational_document
import frappe
import math
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate, flt, today

from sr_hrms.services.attendance.rules import (
    ensure_period_is_open,
    set_employee_details,
    validate_attendance_date,
    validate_company_link,
    validate_employee_immutable,
)


class Rules(Document):
    def before_validate(self):
        set_employee_details(self, self.attendance_date)

    def validate(self):
        # Serialize evidence ownership and benefit invalidation with approval.
        frappe.get_doc('Employee', self.employee, for_update=True)
        validate_employee_immutable(self)
        validate_attendance_date(self.employee, self.attendance_date)
        ensure_period_is_open(self.company, self.attendance_date, employee=self.employee)
        for fieldname, doctype in (
            ("shift_type", "Shift Type"),
            ("work_schedule", "Work Schedule"),
            ("processing_log", "Attendance Processing Log"),
        ):
            validate_company_link(self, fieldname, doctype)
        self._validate_checkins()
        self._validate_duplicate()
        old = self.get_doc_before_save()
        from sr_hrms.services.short_leave import calculation_write
        fields = ('custom_sr_pending_status', 'custom_sr_auto_fingerprint', 'custom_sr_short_leave_request',
                  'custom_sr_time_based','custom_sr_presence_choice')
        if not calculation_write.get():
            if any((self.get(f) or None) != ((old.get(f) if old else None) or None) for f in fields):
                frappe.throw(_('Attendance automation fields are managed by the attendance workflow.'))
        if self.source == 'Manual' or self.processing_status == 'Manual Override':
            from sr_hrms.services.short_leave import assert_no_overlap
            linked = self.get('custom_sr_short_leave_request')
            trusted_hr = linked and frappe.db.exists('Short Leave Request', {'name': linked,
                'employee': self.employee, 'attendance_date': self.attendance_date,
                'calculation_origin': 'HR', 'status': 'Approved'})
            if not (trusted_hr and calculation_write.get()):
                assert_no_overlap(self.employee, self.attendance_date, self.attendance_date)
        if old and getdate(old.attendance_date) != getdate(self.attendance_date):
            ensure_period_is_open(old.company, old.attendance_date, employee=old.employee)
        protected = ('attendance_date', 'company', 'working_hours', 'attendance_status',
            'shift_type', 'work_schedule', 'first_checkin', 'last_checkout',
            'manual_in_time', 'manual_out_time', 'manual_break_minutes', 'source')
        from sr_hrms.services.hr_policy import policy_for
        from sr_hrms.services.attendance.time_marking import enabled
        if enabled(policy_for(self.company,self.attendance_date,self.employee)) and not calculation_write.get():
            if not old or any(str(self.get(f) or '')!=str(old.get(f) or '') for f in protected):
                frappe.throw(_('Use the reviewed time-based attendance workflow; direct status edits are disabled.'))
        invalidating = old and old.processing_status != self.processing_status and self.processing_status not in ('Processed', 'Manual Override', 'Locked')
        def value(doc, field):
            raw = doc.get(field)
            if field in ('working_hours', 'manual_break_minutes'):
                return flt(raw)
            if field == 'attendance_date':
                return getdate(raw)
            if field in ('manual_in_time', 'manual_out_time'):
                return get_datetime(raw) if raw else None
            return raw or None
        if old and (invalidating or any(value(old, f) != value(self, f) for f in protected)):
            if self._approved_benefit(old.attendance_date):
                frappe.throw(_("Cancel or reverse the approved holiday-work benefit before changing its attendance."))
        if self.processing_status in ('Processed', 'Manual Override', 'Locked'):
            from sr_hrms.services.holiday_benefits import has_future_work_times
            hr_manual_entry = (self.source == 'Manual'
                and getdate(self.attendance_date) <= getdate(today())
                and self.manual_in_time and self.manual_out_time
                and can_manage_operational_document(self))
            if has_future_work_times(self) and not hr_manual_entry:
                frappe.throw(_('Future work cannot be finalised. Enter completed work times only.'))
        if any(not math.isfinite(flt(self.get(f))) or flt(self.get(f)) < 0
               for f in ('working_hours', 'overtime_minutes', 'manual_break_minutes')):
            frappe.throw(_("Working hours, breaks and overtime must be finite and non-negative."))
        if self.manual_in_time or self.manual_out_time:
            if not self.manual_in_time or not self.manual_out_time:
                frappe.throw(_('Both manual work times are required.'))
            first, last = get_datetime(self.manual_in_time), get_datetime(self.manual_out_time)
            seconds = (last - first).total_seconds()
            if first.date() != getdate(self.attendance_date) or not 0 < seconds <= 86400:
                frappe.throw(_('Manual times must start on the attendance date and form a valid interval of at most 24 hours.'))
            if flt(self.working_hours) > seconds / 3600 - flt(self.manual_break_minutes) / 60 + 0.000001:
                frappe.throw(_('Worked hours cannot exceed the manual interval after breaks.'))

    def _approved_benefit(self, day):
        return frappe.db.sql('''SELECT name FROM `tabHoliday Work Request`
            WHERE employee=%s AND work_date=%s AND status='Approved' LIMIT 1 FOR UPDATE''',
            (self.employee, day))

    def on_update(self):
        from sr_hrms.services.holiday_benefits import sync_attendance_benefit
        sync_attendance_benefit(self)
        from sr_hrms.services.premium_week import sync_week_sunday
        sync_week_sunday(self)

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(_("Attendance records cannot be deleted."), frappe.PermissionError)
        frappe.get_doc('Employee', self.employee, for_update=True)
        from sr_hrms.services.short_leave import assert_no_overlap
        assert_no_overlap(self.employee, self.attendance_date, self.attendance_date)
        if self._approved_benefit(self.attendance_date):
            frappe.throw(_('Reverse the approved holiday-work benefit before deleting attendance.'))

    def _validate_checkins(self):
        if self.first_checkin and self.last_checkout:
            first_time = frappe.db.get_value("Employee Checkin", self.first_checkin, "time")
            last_time = frappe.db.get_value("Employee Checkin", self.last_checkout, "time")
            if first_time and last_time and get_datetime(first_time) > get_datetime(last_time):
                frappe.throw(_("First Check-in cannot be after Last Check-out."))
        for fieldname in ("first_checkin", "last_checkout"):
            value = self.get(fieldname)
            if not value:
                continue
            row = frappe.db.get_value("Employee Checkin", value, ["employee", "company"], as_dict=True)
            if not row or row.employee != self.employee or row.company != self.company:
                frappe.throw(
                    _("{0} must belong to this employee and company.").format(self.meta.get_label(fieldname))
                )
            used = frappe.db.sql('''SELECT name FROM `tabAttendance`
                WHERE employee=%s AND name!=%s AND (first_checkin=%s OR last_checkout=%s)
                LIMIT 1 FOR UPDATE''', (self.employee, self.name or '', value, value))
            if used:
                frappe.throw(_('This punch already belongs to another attendance record.'))
            if self.shift_type:
                from sr_hrms.services.attendance.processor import _shift_window
                shift = frappe.get_doc('Shift Type', self.shift_type)
                start, end = _shift_window(getdate(self.attendance_date), shift)[2:]
                stamp = get_datetime(frappe.db.get_value('Employee Checkin', value, 'time'))
                if not start <= stamp <= end:
                    frappe.throw(_('Punch time is outside this attendance date and shift window.'))
        if self.first_checkin and self.last_checkout:
            elapsed = (get_datetime(last_time) - get_datetime(first_time)).total_seconds() / 3600
            if flt(self.working_hours) > elapsed + 0.000001:
                frappe.throw(_('Worked hours cannot exceed the recorded punch interval.'))

    def _validate_duplicate(self):
        duplicate = frappe.db.sql('''SELECT name FROM `tabAttendance`
            WHERE employee=%s AND attendance_date=%s AND name!=%s LIMIT 1 FOR UPDATE''',
            (self.employee, self.attendance_date, self.name or ''))
        if duplicate:
            frappe.throw(_("Attendance already exists for this employee and date."))

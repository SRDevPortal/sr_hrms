"""One accepted IN/OUT pair per employee attendance day, across all sources."""
from datetime import datetime, time, timedelta
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import getdate, get_datetime


def attendance_day(employee, company, timestamp):
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _shift_window
    stamp = get_datetime(timestamp)
    previous = getdate(stamp) - timedelta(days=1)
    assignment = _effective_assignment('Shift Assignment', employee, company, previous)
    shift_name = assignment.shift_type if assignment else None
    if not shift_name:
        assignment = _effective_assignment('Work Schedule Assignment', employee, company, previous)
        if assignment:
            schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule)
            row = _schedule_day(schedule, assignment.from_date, previous)
            shift_name = (row.shift_type if row else None) or schedule.default_shift_type
    if shift_name:
        shift = employee_gateway.get_doc('Shift Type', shift_name)
        start, end, window_start, window_end = _shift_window(previous, shift)
        if end.date() > start.date() and window_start <= stamp <= window_end:
            return previous
    return getdate(stamp)


def state(employee, company, timestamp):
    day = attendance_day(employee, company, timestamp)
    rows = frappe.db.get_values('Employee Checkin', {'employee': employee,
        'time': ['between', [datetime.combine(day, time.min), datetime.combine(day + timedelta(days=2), time.min)]]},
        ['name', 'time', 'log_type'], as_dict=True, for_update=True)
    rows = [r for r in rows if attendance_day(employee, company, r.time) == day]
    return day, rows


def validate_punch(employee, company, timestamp, kind):
    from sr_hrms.services.attendance.rules import ensure_period_is_open, validate_attendance_date
    employee_gateway.get_doc('Employee HRO', employee, for_update=True)
    if kind not in ('IN', 'OUT'):
        frappe.throw('Punch type must be IN or OUT.')
    day, rows = state(employee, company, timestamp)
    validate_attendance_date(employee, day)
    ensure_period_is_open(company, day, employee=employee)
    if multiple_pairs_enabled(employee, company, day):
        ordered = sorted(rows, key=lambda r: get_datetime(r.time))
        expected = 'OUT' if ordered and ordered[-1].log_type == 'IN' else 'IN'
        if kind != expected or (ordered and get_datetime(timestamp) <= get_datetime(ordered[-1].time)):
            frappe.throw('Record alternating IN/OUT punches in chronological order. Ask HR to correct missing punches.')
        return day
    if any(r.log_type == kind for r in rows):
        frappe.throw('Only one Punch IN and one Punch OUT are allowed per attendance day. Contact HR HRO for a correction.')
    if kind == 'IN' and rows:
        frappe.throw('Attendance is already completed. Contact HR HRO for a correction.')
    if kind == 'OUT' and not any(r.log_type == 'IN' and get_datetime(r.time) < get_datetime(timestamp) for r in rows):
        frappe.throw('Record Punch IN before Punch OUT. For delayed device sync, resend OUT after IN is imported.')
    return day


def multiple_pairs_enabled(employee, company, day):
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(company, day, employee)
    if not policy or not policy.get('short_leave_enabled') or not policy.get('sl_allow_midday'):
        return False
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day
    assignment = _effective_assignment('Shift Assignment', employee, company, day)
    shift = assignment.shift_type if assignment else None
    if not shift:
        assignment = _effective_assignment('Work Schedule Assignment', employee, company, day)
        if assignment:
            schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule)
            from sr_hrms.services.schedule_exceptions import effective_day
            row = effective_day(employee, day, _schedule_day(schedule, assignment.from_date, day))
            shift = (row.shift_type if row else None) or schedule.default_shift_type
    attendance_policy = employee_gateway.get_value('Shift Type', shift, 'attendance_policy') if shift else None
    return bool(attendance_policy and employee_gateway.get_value('Attendance Policy', attendance_policy,
        'checkin_pairing_method') == 'Every Valid IN / OUT Pair')

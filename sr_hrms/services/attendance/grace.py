"""Opt-in endpoint grace. Actual work and overtime are never inflated."""
from frappe.utils import flt, get_datetime, getdate


def endpoint_credits(policy, start, end, first, last):
    if not policy.get('grace_counts_as_work') or not first or not last or last <= first:
        return 0, 0
    late = max(0, (first - start).total_seconds())
    early = max(0, (end - last).total_seconds())
    return (late if late <= flt(policy.get('late_entry_grace_minutes')) * 60 else 0,
            early if early <= flt(policy.get('early_exit_grace_minutes')) * 60 else 0)


def benefit_hours(attendance):
    """Only opted-in grace increases benefit eligibility; never approved short leave."""
    from sr_hrms.services import employee_gateway as gateway
    actual = flt(attendance.get('working_hours'))
    if not actual or not attendance.get('shift_type'):
        return actual
    shift = gateway.get_doc('Shift Type', attendance.shift_type)
    if not shift.attendance_policy:
        return actual
    policy = gateway.get_doc('Attendance Policy', shift.attendance_policy)
    if not policy.get('grace_counts_as_work'):
        return actual
    first = attendance.get('manual_in_time') or (gateway.get_value('Employee Checkin', attendance.first_checkin, 'time')
        if attendance.get('first_checkin') else None)
    last = attendance.get('manual_out_time') or (gateway.get_value('Employee Checkin', attendance.last_checkout, 'time')
        if attendance.get('last_checkout') else None)
    if not first or not last:
        return actual
    from sr_hrms.services.attendance.processor import _shift_window
    start, end = _shift_window(getdate(attendance.attendance_date), shift)[:2]
    late, early = endpoint_credits(policy, start, end, get_datetime(first), get_datetime(last))
    return actual + (late + early) / 3600

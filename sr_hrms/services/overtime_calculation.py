"""Shared OT quantity calculation. Durations are seconds; no salary or DB writes."""
import math


def overtime_minutes(first, last, shift_start, shift_end, worked_seconds, attendance_policy,
                     policy=None, event=None, intervals=None, break_seconds=0):
    if not first or not last or not attendance_policy.get('overtime_enabled'):
        return 0
    policy = policy or {}
    worked = float(worked_seconds)
    if not math.isfinite(worked) or worked < 0:
        raise ValueError('Worked duration must be finite and non-negative.')
    if policy.get('ot_late_treatment') == 'Disallow When Late':
        grace = float(attendance_policy.get('late_entry_grace_minutes') or 0) * 60
        if (first - shift_start).total_seconds() > grace:
            return 0
    after = sum(max(0, (end - max(start, shift_end)).total_seconds())
                for start, end in (intervals or [(first, last)]) if end > start)
    # Manual breaks lack timestamps. Their allocation is an explicit policy choice.
    if break_seconds and not intervals and policy.get('ot_break_allocation') != 'Before Overtime':
        after = max(0, after - break_seconds)
    mode = policy.get('ot_eligibility_mode') or 'After Shift End'
    prefix = {'Weekly Off': 'weekly_off', 'Holiday': 'holiday'}.get(event, 'normal')
    threshold = (policy.get('ot_' + prefix + '_hours') or policy.get('ot_normal_hours')
                 or (shift_end - shift_start).total_seconds() / 3600) * 3600
    threshold_credit = break_seconds if policy.get('ot_break_treatment') == 'Count Toward Threshold' else 0
    excess = max(0, worked + threshold_credit - threshold)
    if mode == 'After Worked Hours':
        eligible = excess
    elif mode == 'After Shift End and Worked Hours':
        eligible = min(after, excess)
    else:
        eligible = after
    minutes = int(max(0, min(worked, eligible)) // 60)
    return minutes if minutes >= float(attendance_policy.get('minimum_overtime_minutes') or 0) else 0


def worked_intervals(checkins, pairing_method):
    """Same pairing semantics as attendance, retaining gaps for clock-based OT."""
    from frappe.utils import get_datetime
    if pairing_method == 'Every Valid IN / OUT Pair':
        result, pending = [], None
        for row in checkins:
            if row.log_type == 'IN':
                pending = get_datetime(row.time)
            elif row.log_type == 'OUT' and pending and get_datetime(row.time) > pending:
                result.append((pending, get_datetime(row.time)))
                pending = None
        return result
    return None

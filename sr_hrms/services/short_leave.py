"""Approved fractional leave with monthly reservations and reversible ledger evidence."""
import json
from datetime import datetime
from contextvars import ContextVar
import frappe
from frappe.utils import flt, getdate, get_datetime, get_first_day, get_last_day, today
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.policy_requests import PolicyRequest
from sr_hrms.services.policy_approvals import routing
from sr_hrms.services.optional_work_policies import short_leave_charge

DT = 'Short Leave Request'
calculation_write = ContextVar('short_leave_calculation_write', default=False)
CALCULATED_FIELDS = ('calculation_origin', 'calculated_minutes', 'credited_minutes',
                     'calculation_evidence', 'calculation_fingerprint')
DERIVED = ('allowance_used', 'deduction_days', 'paid_days', 'unpaid_days', 'leave_type', 'allocation', 'grace_exempt')


def validated_absence_time(value, field):
    # Reject time-only input before MariaDB can coerce it to an unreadable zero-date.
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            raise ValueError()
    except (TypeError, ValueError):
        label = 'Absence Starts' if field == 'from_time' else 'Absence Ends'
        frappe.throw('Enter a valid date and time for ' + label + '.')
    return stamp


def active_rows(employee, start, end, statuses=('Approved',), for_update=False):
    if for_update:
        # Current read after the Employee lock: a waiting transaction must see
        # allowance slots committed by its predecessor, not an older snapshot.
        return frappe.db.sql('''SELECT name, attendance_date, from_time, to_time, request_type,
              requested_minutes, paid_days, unpaid_days, leave_type, allowance_used, credited_minutes, calculation_origin
            FROM `tabShort Leave Request` WHERE employee=%s AND attendance_date BETWEEN %s AND %s
            AND status IN %s FOR UPDATE''', (employee, start, end, tuple(statuses)), as_dict=True)
    return frappe.get_all(DT, filters={'employee': employee, 'attendance_date': ['between', [start, end]],
        'status': ['in', list(statuses)]}, fields=['name', 'attendance_date', 'from_time', 'to_time',
        'request_type', 'requested_minutes', 'paid_days', 'unpaid_days', 'leave_type', 'allowance_used', 'credited_minutes', 'calculation_origin'])


def assert_no_overlap(employee, start, end):
    from sr_hrms.services.attendance_permission import assert_no_permission
    assert_no_permission(employee, start, end)
    if frappe.db.get_value(DT, {'employee': employee, 'attendance_date': ['between', [start, end]],
                            'status': ['in', ['Pending Approval', 'Approved']]}, 'name', for_update=True):
        frappe.throw('Resolve the overlapping short-leave request first.')


class ShortLeaveRequest(PolicyRequest):
    amount_field = 'requested_minutes'
    enable_field = 'short_leave_enabled'

    def save_action(self, status, note=None):
        try:
            return super().save_action(status, note)
        finally:
            self.flags.policy_action = False

    def validate(self):
        old = self.get_doc_before_save()
        calculated = self.request_type == 'Calculated Shortage'
        if not calculation_write.get():
            if (self.is_new() and (calculated or any(self.get(k) for k in CALCULATED_FIELDS))) or (
                    old and any(old.get(k) != self.get(k) for k in CALCULATED_FIELDS)):
                frappe.throw('Calculated shortage evidence can only be created by attendance processing.')
        for field in ('from_time', 'to_time'):
            self.set(field, validated_absence_time(self.get(field), field))
        self.requested_minutes = (flt(self.calculated_minutes) if calculated else
            (get_datetime(self.to_time) - get_datetime(self.from_time)).total_seconds() / 60)
        if not self.flags.get('policy_action'):
            if old and old.status != 'Draft':
                frappe.throw('Use the short-leave workflow actions.')
            for key in DERIVED:
                self.set(key, None if key in ('leave_type', 'allocation') else 0)
        super().validate()
        if old and old.status != 'Draft' and any(old.get(k) != self.get(k) for k in
                ('attendance_date', 'request_type', 'from_time', 'to_time', 'reason')):
            frappe.throw('Submitted short-leave details are immutable.')

    def prepare(self, policy):
        route = routing(self.employee, self.company, policy.sl_approval_mode, policy.sl_approver,
                        policy.sl_fallback_approver, policy.sl_allow_self_approval)
        route.update(free_count=policy.sl_free_count, threshold=policy.sl_threshold_minutes,
                     free_threshold=flt(policy.get('sl_free_threshold_minutes')),
                     max_minutes=policy.sl_max_minutes, short_days=policy.sl_short_days,
                     long_days=policy.sl_long_days, long_counts=policy.sl_long_counts == 'Yes',
                     insufficient=policy.sl_insufficient_balance, leave_type=policy.sl_leave_type)
        route['allow_midday'] = bool(policy.get('sl_allow_midday'))
        grace_minutes = self.check_eligibility(route)
        rows = active_rows(self.employee, get_first_day(self.attendance_date), get_last_day(self.attendance_date),
                           ('Pending Approval', 'Approved'), for_update=True)
        occupied = sum(int(r.allowance_used or 0) for r in rows if r.name != self.name)
        charge = short_leave_charge(self.requested_minutes, occupied, route)
        self.grace_exempt = int(bool(grace_minutes and self.requested_minutes <= grace_minutes))
        self.allowance_used, self.deduction_days = (0, 0) if self.grace_exempt else charge
        self.leave_type = route['leave_type']
        route.update(allowance_used=self.allowance_used, deduction_days=self.deduction_days,
                     grace_exempt=self.grace_exempt, grace_minutes=grace_minutes)
        return route

    def check_eligibility(self, rules):
        from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _shift_window
        from sr_hrms.services.schedule_exceptions import effective_day
        from sr_hrms.services.holiday_benefits import work_event
        from sr_hrms.services.leave import ensure_leave_period_open
        from sr_hrms.services.leave_settlement import assert_month_open
        day = getdate(self.attendance_date)
        ensure_leave_period_open(self.company, day, day)
        assert_month_open(self.employee, rules['leave_type'], day, day)
        if frappe.db.exists('Salary Slip', {'employee': self.employee, 'status': ['!=', 'Cancelled'],
                'start_date': ['<=', day], 'end_date': ['>=', day]}):
            frappe.throw('Withdraw or reverse covering payroll before changing short leave.')
        attendance = frappe.db.get_value('Attendance', {'employee': self.employee, 'attendance_date': day},
                                        ['source', 'processing_status'], as_dict=True)
        from sr_hrms.services.attendance.time_marking import calculating
        if attendance and (attendance.source == 'Manual' or attendance.processing_status in ('Manual Override', 'Locked')) and not (
                (calculating.get() or calculation_write.get() and self.calculation_origin == 'HR') and attendance.processing_status != 'Locked'):
            frappe.throw('Resolve manually overridden or locked attendance before short-leave approval.')
        assignment = _effective_assignment('Work Schedule Assignment', self.employee, self.company, day)
        if not assignment:
            frappe.throw('Assign a work schedule before requesting short leave.')
        schedule = gateway.get_doc('Work Schedule', assignment.work_schedule)
        row = effective_day(self.employee, day, _schedule_day(schedule, assignment.from_date, day))
        if not row or not row.is_working_day or work_event(self.employee, self.company, day) != 'Additional Date':
            frappe.throw('Short leave requires a scheduled working day.')
        shift_assignment = _effective_assignment('Shift Assignment', self.employee, self.company, day)
        shift_name = shift_assignment.shift_type if shift_assignment else row.shift_type or schedule.default_shift_type
        shift = gateway.get_doc('Shift Type', shift_name)
        start, end = _shift_window(day, shift)[:2]
        begin, finish = get_datetime(self.from_time), get_datetime(self.to_time)
        if not start <= begin < finish <= end:
            frappe.throw('Short-leave times must fall inside the assigned shift.')
        if self.request_type not in ('Early Departure', 'Late Arrival', 'Midday Absence', 'Calculated Shortage'):
            frappe.throw('Choose a valid short-leave request type.')
        if self.request_type == 'Calculated Shortage' and (begin != start or finish != end or not self.calculation_origin):
            frappe.throw('Calculated shortage must retain its assigned shift evidence.')
        if (self.request_type == 'Early Departure' and finish != end or
                self.request_type == 'Late Arrival' and begin != start or
                self.request_type == 'Midday Absence' and not start < begin < finish < end):
            frappe.throw('Request type must match the absence interval within the shift.')
        if self.request_type == 'Midday Absence':
            if not rules.get('allow_midday'):
                frappe.throw('Midday short leave is not enabled in this policy.')
            pairing = gateway.get_value('Attendance Policy', shift.attendance_policy, 'checkin_pairing_method')
            if pairing != 'Every Valid IN / OUT Pair':
                frappe.throw('Midday short leave requires Every Valid IN / OUT Pair attendance tracking.')
        short_leave_charge(self.requested_minutes, 0, rules)
        for dt in ('Leave Application', 'Attendance Request'):
            if frappe.db.get_value(dt, {'employee': self.employee, 'status': ['in', ['Pending Approval', 'Approved', 'Applied']],
                    'from_date': ['<=', day], 'to_date': ['>=', day]}, 'name', for_update=True):
                frappe.throw('Resolve overlapping leave or attendance requests first.')
        for dt in (DT, 'Early Departure Request', 'Attendance Permission Request'):
            filters = {'employee': self.employee, 'attendance_date': day, 'status': ['in', ['Pending Approval', 'Approved']]}
            if dt == DT: filters['name'] = ['!=', self.name]
            if frappe.db.get_value(dt, filters, 'name', for_update=True):
                frappe.throw('Only one short-leave or early-departure request is allowed per day.')
        attendance_policy = gateway.get_doc('Attendance Policy', shift.attendance_policy)
        kind = (json.loads(self.calculation_evidence or '{}').get('absence_type')
                if self.calculation_origin == 'HR' else self.request_type)
        grace_field = {'Early Departure': 'early_exit_grace_minutes', 'Late Arrival': 'late_entry_grace_minutes'}.get(kind)
        return flt(attendance_policy.get(grace_field)) if grace_field and attendance_policy.get('grace_counts_as_work') else 0

    def ledger(self, days, category):
        from sr_hrms.services.leave import update_allocation_balance, create_leave_ledger_entry
        update_allocation_balance(self.allocation, -days)
        create_leave_ledger_entry(employee=self.employee, company=self.company, leave_type=self.leave_type,
            posting_date=self.attendance_date, transaction_type=category, leaves=days,
            reference_doctype=DT, reference_name=self.name, allocation=self.allocation,
            remarks='Approved short-leave deduction' if days < 0 else 'Short-leave cancellation')

    @frappe.whitelist(methods=['POST'])
    def approve(self, review_notes=None):
        self.reload_locked()
        self.review_permission()
        if self.status != 'Pending Approval':
            frappe.throw('Only pending short leave can be approved.')
        rules = json.loads(self.rules_snapshot)
        self.check_eligibility(rules)
        from sr_hrms.services.leave import get_active_allocation, get_leave_type
        allocation = get_active_allocation(self.employee, self.leave_type, self.attendance_date, self.attendance_date)
        if allocation:
            allocation = gateway.get_doc('Leave Allocation', allocation.name, for_update=True)
        available = 0
        if allocation and not get_leave_type(self.leave_type, self.company).is_leave_without_pay:
            bounds = gateway.get_value('Leave Allocation', allocation.name, ['from_date', 'to_date'], as_dict=True)
            pending = gateway.get_all('Leave Application', filters={'employee': self.employee, 'leave_type': self.leave_type,
                'status': 'Pending Approval', 'use_comp_off': 0, 'from_date': ['<=', bounds.to_date],
                'to_date': ['>=', bounds.from_date]}, fields=['total_leave_days'])
            available = max(0, flt(allocation.balance_leaves) - sum(flt(r.total_leave_days) for r in pending))
        self.paid_days = min(flt(self.deduction_days), available)
        self.unpaid_days = flt(self.deduction_days - self.paid_days, 6)
        if self.unpaid_days and rules['insufficient'] == 'Reject':
            frappe.throw('Insufficient paid leave balance for this short leave.')
        self.allocation = allocation.name if self.paid_days else None
        if self.paid_days: self.ledger(-self.paid_days, 'Application')
        self.save_action('Approved', review_notes)
        self.reprocess()

    def review_permission(self):
        if not calculation_write.get():
            super().review_permission()

    @frappe.whitelist(methods=['POST'])
    def cancel_request(self, review_notes=None):
        self.reload_locked()
        if self.status == 'Approved':
            self.review_permission()
            if not (review_notes or '').strip(): frappe.throw('A cancellation reason is required.')
            # Financial locks apply, but a later roster correction must not prevent reversal.
            from sr_hrms.services.leave_settlement import assert_month_open
            assert_month_open(self.employee, self.leave_type, self.attendance_date, self.attendance_date)
            if frappe.db.exists('Salary Slip', {'employee': self.employee, 'status': ['!=', 'Cancelled'],
                    'start_date': ['<=', self.attendance_date], 'end_date': ['>=', self.attendance_date]}):
                frappe.throw('Withdraw or reverse covering payroll before cancellation.')
            if self.paid_days: self.ledger(self.paid_days, 'Cancellation')
        super().cancel_request(review_notes)

    def reprocess(self):
        if calculation_write.get():
            return
        if self.calculation_origin == 'HR':
            from sr_hrms.services.attendance.automation import apply_hr_request
            apply_hr_request(self)
            return
        if getdate(self.attendance_date) <= getdate(today()):
            from sr_hrms.services.attendance.processor import process_employee_attendance
            process_employee_attendance(self.employee, self.attendance_date)


def credit_seconds(employee, day, first, last, intervals=None, by_endpoint=False, exclude_automatic=False):
    """Credit only the approved missing interval; actual worked time and OT stay unchanged."""
    rows = active_rows(employee, day, day)
    def result(amount=0, kind='midday'):
        values = dict(late=0, early=0, midday=0)
        values[kind] = amount
        return values if by_endpoint else amount
    if not rows or not first or not last: return result()
    if len(rows) != 1: frappe.throw('Multiple approved short leaves require HR review.')
    row = rows[0]
    if exclude_automatic and row.calculation_origin in ('Punches','HR times'):
        return result()
    if row.request_type == 'Calculated Shortage':
        return result(max(0, flt(row.credited_minutes) * 60))
    begin, end = get_datetime(row.from_time), get_datetime(row.to_time)
    if row.request_type == 'Late Arrival':
        return result(max(0, (min(end, first) - begin).total_seconds()), 'late')
    if row.request_type == 'Early Departure':
        return result(max(0, (end - max(begin, last)).total_seconds()), 'early')
    if intervals is None:
        frappe.throw('Approved midday short leave requires paired IN/OUT tracking.')
    # Midday absence cannot excuse an unrelated late arrival or early departure.
    begin, end = max(begin, first), min(end, last)
    missing = max(0, (end - begin).total_seconds())
    for a, b in intervals:
        missing -= max(0, (min(end, b) - max(begin, a)).total_seconds())
    return result(max(0, missing))

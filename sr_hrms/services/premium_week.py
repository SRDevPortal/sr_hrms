"""Opt-in Sunday eligibility, using the assigned Monday–Sunday roster."""
from datetime import timedelta

import frappe
from frappe.utils import getdate, flt
from sr_hrms.services import employee_gateway


def required(policy, day):
    from sr_hrms.services.optional_work_policies import premium_day
    return bool(policy and policy.get('premium_requires_full_week') and premium_day(policy, day))


def eligible(employee, company, day):
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _approved_leave
    from sr_hrms.services.schedule_exceptions import effective_day
    from sr_hrms.services.holiday_benefits import work_event
    from frappe.utils import today
    day = getdate(day)
    monday = day - timedelta(days=day.weekday())
    if not employee or monday + timedelta(days=6) > getdate(today()):
        return False
    for offset in range(7):
        date = monday + timedelta(days=offset)
        assignment = _effective_assignment('Work Schedule Assignment', employee, company, date)
        if not assignment:
            return False
        schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule)
        row = effective_day(employee, date, _schedule_day(schedule, assignment.from_date, date))
        if not row:
            return False
        if not row.is_working_day or work_event(employee, company, date) in ('Holiday', 'Weekly Off'):
            continue
        leave = _approved_leave(employee, date)
        if leave and not leave.half_day:
            continue
        rows = employee_gateway.get_all('Attendance', filters={'employee': employee, 'company': company,
            'attendance_date': date, 'docstatus': ['<', 2]},
            fields=['name', 'attendance_status', 'processing_status'])
        if len(rows) != 1 or rows[0].processing_status not in ('Processed', 'Manual Override', 'Locked'):
            return False
        status = rows[0].attendance_status
        if status != 'Present' and not (leave and leave.half_day and status == 'Half Day' and _half_day_worked(rows[0].name)):
            return False
    return True


def _half_day_worked(name):
    # Half-day leave alone sets Half Day status, even without remaining work.
    from sr_hrms.services.attendance.grace import benefit_hours
    attendance = employee_gateway.get_doc('Attendance', name)
    policy = employee_gateway.get_value('Shift Type', attendance.shift_type, 'attendance_policy') if attendance.shift_type else None
    minimum = flt(employee_gateway.get_value('Attendance Policy', policy, 'minimum_hours_half_day')) if policy else 0
    return minimum > 0 and benefit_hours(attendance) >= minimum


def assert_payable(employee, company, day):
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(company, day, employee)
    if required(policy, day) and not eligible(employee, company, day):
        frappe.throw('Sunday premium eligibility has changed. Review the approved holiday work request: '
                     'all scheduled days in its Monday–Sunday week need completed attendance or approved leave.')


def sync_week_sunday(attendance):
    """Backfilled weekday attendance can complete an already recorded Sunday."""
    from frappe.utils import today
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.holiday_benefits import sync_attendance_benefit
    day = getdate(attendance.attendance_date)
    sunday = day + timedelta(days=6 - day.weekday())
    if day == sunday or sunday > getdate(today()):
        return
    policy = policy_for(attendance.company, sunday, attendance.employee)
    if not required(policy, sunday):
        return
    name = employee_gateway.get_value('Attendance', {'employee': attendance.employee,
        'company': attendance.company, 'attendance_date': sunday, 'docstatus': ['<', 2]}, 'name')
    if name:
        sync_attendance_benefit(employee_gateway.get_doc('Attendance', name))

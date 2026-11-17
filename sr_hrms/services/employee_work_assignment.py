"""Assign an employee's work schedule, shift and leave policy in one transaction."""
from datetime import date
import frappe
from frappe.utils import add_days, cint, getdate, today
from sr_hrms.services import employee_gateway
from sr_hrms.services.attendance.rules import require_company_hr_manager, validate_date_range

TYPES = (('Work Schedule Assignment', 'work_schedule', 'Work Schedule'),
         ('Shift Assignment', 'shift_type', 'Shift Type'),
         ('Leave Policy Assignment', 'leave_policy', 'Leave Policy'))


def _employee(name):
    person = frappe.get_doc('Employee', name)
    require_company_hr_manager(person.company)
    person.check_permission('write')
    return person


def _covers(row, start, end):
    return getdate(row.from_date) <= getdate(start) and (not row.to_date or
        bool(end) and getdate(row.to_date) >= getdate(end))


@frappe.whitelist()
def current(employee, effective_from=None):
    person = _employee(employee)
    day = getdate(effective_from or today())
    result = {}
    for dt, field, master in TYPES:
        rows = _overlaps(dt, employee, person.company, day, day)
        row = next((row for row in rows if _covers(row, day, day)), None)
        result[field] = row.get(field) if row else None
    return result


@frappe.whitelist(methods=['POST'])
def save(employee, work_schedule, shift_type, leave_policy, effective_from, effective_to=None):
    person = _employee(employee)
    if not effective_from:
        frappe.throw('Enter an effective start date.')
    validate_date_range(effective_from, effective_to)
    if person.date_of_joining and getdate(effective_from) < getdate(person.date_of_joining):
        frappe.throw('Assignments cannot start before the joining date.')
    values = dict(work_schedule=work_schedule, shift_type=shift_type, leave_policy=leave_policy)
    for dt, field, master in TYPES:
        if not values[field]:
            frappe.throw(f'Select {master}.')
        linked = frappe.get_doc(master, values[field])
        linked.check_permission('read')
        if linked.company != person.company or linked.get('disabled'):
            frappe.throw(f'{master} must be enabled and belong to the employee company.')
    # Lock order matches policy activation and leave workflows.
    frappe.get_doc('Company', person.company, for_update=True)
    frappe.get_doc('Employee', employee, for_update=True)
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(person.company, effective_from, employee)
    if policy and policy.leave_policy != leave_policy:
        frappe.throw('The effective HR policy uses a different leave policy. Review that policy assignment before changing leave entitlement.')
    planned = []
    for dt, field, master in TYPES:
        rows = _overlaps(dt, employee, person.company, effective_from, effective_to)
        same = next((row for row in rows if row.get(field) == values[field] and _covers(row, effective_from, effective_to)), None)
        planned.append((dt, field, rows, same))
    if any(not same for dt, field, rows, same in planned):
        _check_history(employee, person.company, effective_from, effective_to)
    frappe.db.savepoint('employee_work_leave')
    try:
        result = {}
        for dt, field, rows, same in planned:
            if same:
                result[field] = same.name
                continue
            for row in rows:
                _replace(row, dt, effective_from, effective_to)
            result[field] = employee_gateway.get_doc(dict(doctype=dt, employee=employee,
                company=person.company, from_date=effective_from, to_date=effective_to,
                status='Active', **{field: values[field]})).insert().name
        return result
    except Exception:
        frappe.db.rollback(save_point='employee_work_leave')
        raise


def _overlaps(doctype, employee, company, start, end):
    rows = employee_gateway.get_all(doctype, filters={'employee': employee, 'company': company,
        'status': 'Active', 'from_date': ['<=', end or '9999-12-31'],
        **({'docstatus': ['!=', 2]} if doctype != 'Work Schedule Assignment' else {})}, fields=['*'])
    return [row for row in rows if not row.to_date or getdate(row.to_date) >= getdate(start)]



def _check_history(employee, company, start, end):
    from sr_hrms.services.attendance.rules import ensure_period_is_open
    ensure_period_is_open(company, start, end or date.max, employee=employee)
    for dt, field in [('Attendance', 'attendance_date'), ('Employee Checkin', 'time'),
                      ('Salary Slip', 'end_date'), ('Leave Application', 'to_date'),
                      ('Attendance Permission Request', 'attendance_date'), ('Short Leave Request', 'attendance_date'),
                      ('Overtime Approval', 'attendance_date'), ('Holiday Work Request', 'work_date'),
                      ('Leave Ledger Entry', 'posting_date')]:
        filters = {'employee': employee, field: ['>=', start]}
        # For ranged documents, test intersection rather than only their end date.
        if end:
            start_field = {'Salary Slip': 'start_date', 'Leave Application': 'from_date'}.get(dt, field)
            if start_field == field:
                filters[field] = ['between', [start, str(end) + ' 23:59:59' if dt == 'Employee Checkin' else end]]
            else:
                filters[start_field] = ['<=', end]
        if frappe.db.exists(dt, filters):
            frappe.throw(f'{employee} has {dt} history from the selected date. Review that history before changing assignments.')


def _replace(row, doctype, start, end):
    old = employee_gateway.get_doc(doctype, row.name)
    old.check_permission('write')
    original_end = old.to_date
    tail = frappe.copy_doc(old) if end and (not original_end or getdate(original_end) > getdate(end)) else None
    if tail and doctype == 'Work Schedule Assignment':
        weeks = cint(frappe.db.get_value('Work Schedule', old.work_schedule, 'cycle_length_weeks')) or 1
        if weeks > 1 and ((getdate(add_days(end, 1)) - getdate(old.from_date)).days % (7 * weeks)):
            frappe.throw('This replacement would reset the rotational cycle. Use an open-ended replacement or a roster exception.')
    if getdate(old.from_date) < getdate(start):
        old.to_date = add_days(start, -1)
    else:
        old.status = 'Inactive'
    old.save()
    old.add_comment('Info', f'Updated from Employee Work & Leave Assignment from {start}' + (f' to {end}.' if end else '.'))
    if tail:
        tail.docstatus = 0
        tail.from_date, tail.to_date = add_days(end, 1), original_end
        tail.status = 'Active'
        if doctype == 'Shift Assignment':
            tail.start_date, tail.end_date = tail.from_date, tail.to_date
        tail.insert()

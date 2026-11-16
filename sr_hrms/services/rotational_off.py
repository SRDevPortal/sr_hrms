"""Opt-in monthly off reservations, scoped to explicitly rotational schedules."""
import json
import math
import frappe
from frappe.utils import getdate, get_first_day, get_last_day, flt, cint
from sr_hrms.services import employee_gateway as gateway

FIELDS = ('rotation_enabled rotation_monthly_days rotation_paid_fallback '
          'rotation_half_day rotation_partial_month').split()


def context(employee, company, day):
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day, _is_holiday
    from sr_hrms.services.schedule_exceptions import effective_day
    policy = policy_for(company, day, employee)
    if not policy or not policy.get('rotation_enabled'):
        return None
    assignment = _effective_assignment('Work Schedule Assignment', employee, company, day)
    if not assignment:
        return None
    schedule = gateway.get_doc('Work Schedule', assignment.work_schedule)
    if schedule.get('weekly_off_mode') != 'Rotational':
        return None
    row = effective_day(employee, day, _schedule_day(schedule, assignment.from_date, getdate(day)))
    if not row:
        frappe.throw('The rotational work schedule must cover every requested date.')
    return frappe._dict(policy=policy, working=bool(row.is_working_day),
                        holiday=bool(_is_holiday(schedule.holiday_list, getdate(day))))


def validate_policy(doc):
    if not doc.get('rotation_enabled'):
        return
    value = flt(doc.get('rotation_monthly_days'))
    if not math.isfinite(value) or not 0 <= value <= 31 or value * 2 != int(value * 2):
        frappe.throw('Monthly weekly-off quota must be 0 to 31 in half-day increments.')
    if doc.get('rotation_partial_month') not in ('Full Quota', 'Prorate Calendar Days'):
        frappe.throw('Choose the joining/exit month quota treatment.')


def month_balance(employee, company, day, exclude=None):
    from sr_hrms.services.leave import iter_dates
    info = context(employee, company, day)
    if not info:
        return None
    gateway.get_doc('Employee HRO', employee, for_update=True)
    first, last = get_first_day(day), get_last_day(day)
    person = gateway.get_doc('Employee HRO', employee)
    start = max(first, getdate(person.current_company_joining_date or person.original_joining_date))
    end = min(last, getdate(person.last_working_date)) if person.last_working_date else last
    quota = flt(info.policy.rotation_monthly_days)
    if info.policy.rotation_partial_month == 'Prorate Calendar Days':
        # Round down to a usable half day; never award more than prorated credit.
        quota = math.floor(quota * max(0, (end-start).days+1) / last.day * 2 + 1e-9) / 2
    scheduled = 0
    for date in iter_dates(start, end):
        row = context(employee, company, date)
        if row and not row.working and not row.holiday:
            scheduled += 1
    # A locking/current read sees reservations committed while this transaction
    # waited for the employee lock, even under MariaDB REPEATABLE READ.
    rows = frappe.db.sql('''select status, paid_unpaid_split from `tabLeave Application`
        where employee=%s and company=%s and status in ('Pending Approval','Approved')
        and name!=%s and from_date<=%s and to_date>=%s for update''',
        (employee, company, exclude or '', last, first), as_dict=True)
    pending = used = 0
    for row in rows:
        amount = sum(flt(v.get('weekly_off')) for date,v in json.loads(row.paid_unpaid_split or '{}').items()
                     if first <= getdate(date) <= last)
        if row.status == 'Approved':used += amount
        else:pending += amount
    return dict(month=str(first), quota=quota, scheduled=scheduled, used=used, reserved=pending,
                available=max(0, flt(quota-scheduled-used-pending, 2)),
                overdrawn=max(0, flt(scheduled+used+pending-quota, 2)))


def snapshot(doc):
    return json.loads(doc.get('paid_unpaid_split') or '{}')


def is_rotation(doc):
    return any(v.get('rotation_policy') for v in snapshot(doc).values())


def calculate(doc, dates):
    if doc.use_comp_off or not dates:
        return None
    old = gateway.get_value('Leave Application', doc.name, ['status','paid_unpaid_split'], as_dict=True) if doc.name else None
    frozen = snapshot(old) if old and old.status != 'Draft' and is_rotation(old) else None
    infos = {day:context(doc.employee, doc.company, day) for day in dates}
    if not frozen and not any(infos.values()):
        return None
    if not frozen and not all(infos.values()):
        frappe.throw('Split leave requests at fixed/rotational schedule or policy boundaries.')
    if get_first_day(doc.from_date) != get_first_day(doc.to_date):
        frappe.throw('Submit a separate rotational weekly-off/leave request for each calendar month.')
    from sr_hrms.services.leave import get_leave_type
    kind = get_leave_type(doc.leave_type, doc.company)
    paid_balance = 0 if kind.is_leave_without_pay else doc._available_paid_balance()
    balance = month_balance(doc.employee, doc.company, doc.from_date, doc.name)
    if not frozen and not balance:
        frappe.throw('No rotational policy covers the request start date.')
    remaining = balance['available'] if balance else 0
    split = {}
    for day,amount in sorted(dates.items()):
        if frozen:
            if day not in frozen:frappe.throw('Submitted rotational leave dates cannot change.')
            off = flt(frozen[day].get('weekly_off'))
            policy = frozen[day]['rotation_policy']
            fallback = frozen[day].get('paid_fallback', 0)
        else:
            policy = infos[day].policy.name
            allow_half = cint(infos[day].policy.rotation_half_day)
            off = min(remaining, amount) if amount == 1 or allow_half else 0
            if not allow_half:off = math.floor(off)
            remaining = flt(remaining-off, 2)
            fallback = cint(infos[day].policy.rotation_paid_fallback)
        paid = min(paid_balance, amount-off) if fallback else 0
        paid_balance = flt(paid_balance-paid, 2)
        split[day] = dict(weekly_off=off, paid=paid, unpaid=flt(amount-off-paid,2),
                          rotation_policy=policy, paid_fallback=fallback)
    if frozen and balance and sum(v['weekly_off'] for v in split.values()) > balance['available']:
        frappe.throw('Weekly-off quota changed after submission. Resolve the roster/quota before approval.')
    return split


@frappe.whitelist()
def preview(employee, from_date, to_date=None, leave_type=None, half_day=0, half_day_date=None, name=None):
    from sr_hrms.services.leave import calculate_chargeable_dates
    person = gateway.get_doc('Employee HRO', employee)
    person.check_permission('read')
    exclude = None
    if name:
        saved = gateway.get_doc('Leave Application', name)
        saved.check_permission('read')
        if saved.employee != employee:frappe.throw('Request employee does not match.',frappe.PermissionError)
        exclude = name
    balance = month_balance(employee, person.company, from_date)
    if balance is None:return {'enabled':False}
    result = dict(enabled=True, **balance)
    if leave_type and to_date:
        dates = calculate_chargeable_dates(employee, person.company, from_date, to_date, cint(half_day), half_day_date)
        doc = gateway.get_doc(dict(doctype='Leave Application',employee=employee,company=person.company,
            leave_type=leave_type,from_date=from_date,to_date=to_date,use_comp_off=0))
        doc.name = exclude
        split = calculate(doc, dates)
        result['split'] = split
        result.update({key:flt(sum(v.get(key,0) for v in (split or {}).values()),2)
                       for key in ('weekly_off','paid','unpaid')})
    return result

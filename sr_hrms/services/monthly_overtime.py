"""Apply one calendar-month gate before slicing dated OT for salary revisions."""
from collections import defaultdict
import frappe
from frappe.utils import getdate, flt


def apply(entries):
    months = defaultdict(list)
    for entry in entries:
        if entry.get('monthly_gate'):
            months[str(getdate(entry.date))[:7]].append(entry)
    for month, rows in months.items():
        configurations = {tuple(row.monthly_gate) for row in rows}
        if len(configurations) != 1:
            frappe.throw('Monthly OT threshold settings differ within '+month+'. Use consistent monthly threshold settings before payroll.')
        threshold, condition, mode = next(iter(configurations))
        total = sum(flt(row.hours) for row in rows)
        eligible = total > threshold + 1e-9 if condition == 'More Than' else total + 1e-9 >= threshold
        remaining = threshold if mode == 'Excess Hours Only' else 0
        for row in sorted(rows, key=lambda r:getdate(r.date)):
            if not eligible:
                row.hours = 0
            elif remaining:
                consumed = min(remaining, row.hours)
                row.hours -= consumed
                remaining = max(0, remaining-consumed)
            row.monthly_approved_hours = total
            row.monthly_threshold_hours = threshold
    return [row for row in entries if row.hours > 1e-9]


@frappe.whitelist()
def summary(employee, day, request=None):
    from frappe.utils import get_first_day, get_last_day
    from sr_hrms.services import employee_gateway as gateway
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.policy_overtime import overtime_hours
    person = gateway.get_doc('Employee HRO',employee)
    if request and not frappe.has_permission('Employee','read',doc=employee):
        approval = frappe.get_doc('Overtime Approval',request)
        approval.check_permission('read')
        if approval.employee != employee:frappe.throw('Employee does not match request.',frappe.PermissionError)
        return {'enabled':False}  # A named stage reviewer need not see the entire month's data.
    person.check_permission('read')
    policy = policy_for(person.company,day,employee)
    if not policy or not policy.get('ot_payroll_enabled') or not policy.get('ot_monthly_enabled'):
        return {'enabled':False}
    rows = overtime_hours(employee,person.company,get_first_day(day),get_last_day(day),_return_entries=True,_apply_monthly=False)
    approved = sum(row.hours for row in rows)
    payable = sum(row.hours for row in apply(rows))
    return dict(enabled=True,month=str(get_first_day(day)),approved_hours=approved,payable_hours=payable,
                threshold_hours=policy.ot_monthly_hours,condition=policy.ot_monthly_condition,payment=policy.ot_monthly_payment)

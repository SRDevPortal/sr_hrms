"""Read-only payroll quantity; salary rules own rates and final amounts."""
import frappe
from frappe.utils import flt, getdate, get_first_day, get_last_day
from sr_hrms.services.policy_math import payable_ot
import math


def checked_minutes(row):
    minutes=flt(row.overtime_minutes)
    hours=row.get('working_hours')
    if (not math.isfinite(minutes) or minutes < 0 or minutes > 1440 or
            (hours is not None and (not math.isfinite(flt(hours)) or flt(hours)<0 or minutes>flt(hours)*60+0.0001))):
        frappe.throw('Recorded overtime exceeds actual worked time or is invalid. Correct attendance before approval or payroll.')
    return minutes


def included_day(employee, company, day, policy):
    from sr_hrms.services.holiday_benefits import work_event
    if work_event(employee, company, day) in ('Weekly Off', 'Holiday') and not policy.ot_allow_off_days:
        return False
    if not policy.ot_allow_with_benefit and frappe.db.exists('Holiday Work Request', {
            'employee': employee, 'company': company, 'work_date': day, 'status': 'Approved'}):
        return False
    return True


def validate_reviewed_overtime(company, start, end, employees=None):
    """Do not close a period with payable OT that silently lacks a decision."""
    from sr_hrms.services.hr_policy import policy_for
    rows = frappe.get_all('Attendance', filters={'company': company, 'attendance_date': ['between', [start, end]],
        'overtime_minutes': ['>', 0], **({'employee': ['in', list(employees)]} if employees is not None else {})}, fields=['employee', 'attendance_date', 'overtime_minutes', 'working_hours'])
    for row in rows:
        policy = policy_for(company, row.attendance_date, row.employee)
        if policy and policy.get('ot_payroll_enabled'):
            checked_minutes(row)
        if (not policy or not policy.get('ot_payroll_enabled') or policy.ot_approval_mode == 'Recorded Attendance'
                or not included_day(row.employee, company, row.attendance_date, policy)
                or not payable_ot(row.overtime_minutes, policy.ot_min_minutes, policy.ot_max_minutes, policy.ot_round_minutes, policy.ot_rounding)):
            continue
        if not frappe.db.exists('Overtime Approval', {'employee': row.employee, 'company': company,
                'attendance_date': row.attendance_date, 'status': ['in', ['Approved', 'Rejected']]}):
            frappe.throw(f'Review recorded overtime for {row.employee} on {row.attendance_date} before closing attendance.')


def overtime_hours(employee, company, start, end, structure=None, _return_entries=False, _apply_monthly=True):
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.leave import iter_dates
    start, end = getdate(start), getdate(end)
    policies = [policy_for(company, day, employee) for day in iter_dates(start, end)]
    monthly = any(p and p.get('ot_payroll_enabled') and p.get('ot_monthly_enabled') for p in policies)
    window_start, window_end = (get_first_day(start), get_last_day(end)) if monthly else (start,end)
    rows = frappe.get_all('Attendance', filters={'employee': employee, 'company': company,
        'attendance_date': ['between', [window_start, window_end]],
        'processing_status': ['in', ['Processed', 'Manual Override', 'Locked']]},
        fields=['name', 'attendance_date', 'attendance_status', 'overtime_minutes', 'working_hours'], order_by='attendance_date')
    total = 0
    entries=[]
    seen = set()
    for row in rows:
        policy = policy_for(company, row.attendance_date, employee)
        if not policy or not policy.get('ot_payroll_enabled') or not flt(row.overtime_minutes):
            continue
        if row.attendance_date in seen:
            frappe.throw('Duplicate attendance dates cannot be paid as overtime.')
        seen.add(row.attendance_date)
        if not included_day(employee, company, row.attendance_date, policy):
            continue
        minutes = checked_minutes(row)
        limit=flt(row.working_hours)*60 if row.get('working_hours') is not None else 1440
        if policy.ot_approval_mode != 'Recorded Attendance':
            approvals = frappe.get_all('Overtime Approval', filters={'employee': employee, 'company': company,
                'attendance_date': row.attendance_date, 'status': 'Approved'}, pluck='approved_minutes')
            if len(approvals) > 1:
                frappe.throw('Multiple OT approvals cover one date.')
            if approvals and (not math.isfinite(flt(approvals[0])) or not 0 < flt(approvals[0]) <= 1440):
                frappe.throw('Approved overtime quantity is invalid. Review the approval before payroll.')
            minutes = min(minutes, flt(approvals[0])) if approvals else 0
            limit=min(limit,flt(approvals[0])) if approvals else 0
        hours=min(limit/60,float(payable_ot(minutes, policy.ot_min_minutes, policy.ot_max_minutes,
                                  policy.ot_round_minutes, policy.ot_rounding)))
        total += hours
        if hours:
            gate = (flt(policy.ot_monthly_hours),policy.ot_monthly_condition,policy.ot_monthly_payment) if policy.get('ot_monthly_enabled') else None
            entries.append(frappe._dict(date=row.attendance_date,hours=hours,attendance=row.get('name'),policy=policy.get('name'),monthly_gate=gate))
    if monthly and _apply_monthly:
        from sr_hrms.services.monthly_overtime import apply
        entries = apply(entries)
    entries = [entry for entry in entries if start <= getdate(entry.date) <= end]
    total = sum(entry.hours for entry in entries)
    if total and structure:
        # A rule variable without an earning line must not silently drop earned OT.
        configured = False
        for row in structure.earnings:
            if 'overtime_hours' in (row.get('formula') or ''):
                if row.get('depends_on_payment_days'):
                    frappe.throw('An overtime formula must not be prorated again by payment days.')
                configured = True
            if row.get('rule_mode') == 'Approved Payroll Rule':
                from sr_hrms.services.payroll_rules import approved_rule_segments
                rules = [s.rule for s in approved_rule_segments(company, row.salary_component, start, end)]
                for rule in rules:
                    if rule.get('use_recorded_overtime') or 'overtime_hours' in (rule.formula or ''):
                        if rule.proration_method != 'None':
                            frappe.throw('Overtime earning rules must use no proration; worked OT is already dated.')
                        configured = True
        if not configured:
            frappe.throw('Payable overtime exists. Add an approved overtime_hours earning rule to the salary structure.')
    return entries if _return_entries else total

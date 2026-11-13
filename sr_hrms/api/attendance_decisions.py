"""Reviewed, opt-in HR actions on the attendance screen."""
import hashlib
import json
import frappe
from frappe.utils import flt, getdate
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.attendance.automation import financial_lock, active_request, writing


def controls(company, day, employee):
    from sr_hrms.services.hr_policy import policy_for
    policy = policy_for(company, day, employee)
    if not policy or not policy.get('attendance_hr_controls'):
        return policy, []
    return policy, [v.strip() for v in (policy.attendance_hr_actions or '').splitlines() if v.strip()]


@frappe.whitelist(methods=['POST'])
def review(employee, date, action, reason, modified=None, minutes=None, save=0, quote=None, absence_type='Other shortage'):
    from sr_hrms.api.manual_attendance import scope, context
    company, day = scope(date)
    gateway.get_doc('Employee HRO', employee, for_update=True)
    person, schedule, pattern, shift, blocked = context(employee, company, day)
    if blocked: frappe.throw(blocked)
    policy, actions = controls(company, day, employee)
    if action not in actions or action not in ('Short Leave', 'Approve suggestion', 'Return to automatic'):
        frappe.throw('This HR attendance action is not enabled.', frappe.PermissionError)
    if not (reason or '').strip(): frappe.throw('Enter a reason for this attendance decision.')
    financial_lock(employee, day)
    name = frappe.db.get_value('Attendance', {'employee': employee, 'attendance_date': day})
    doc = frappe.get_doc('Attendance', name) if name else None
    if (str(doc.modified) if doc else None) != (modified or None):
        frappe.throw('Attendance changed. Reload the table before reviewing again.')
    if doc and doc.processing_status == 'Locked': frappe.throw('Attendance is locked.')
    request = active_request(employee, day)
    result = dict(employee=employee, employee_name=person.full_name, action=action, reason=reason,
                  policy=policy.name, leave_type=policy.sl_leave_type,
                  previous=doc.attendance_status if doc else 'Not marked')
    if action == 'Short Leave':
        if not shift or not pattern.is_working_day: frappe.throw('Short leave requires an assigned working shift.')
        from sr_hrms.services.holiday_benefits import work_event
        if work_event(employee, company, day) != 'Additional Date': frappe.throw('Short leave is not available on a holiday or weekly off.')
        if not policy.short_leave_enabled: frappe.throw('Short Leave is disabled.')
        if request: frappe.throw('Resolve the existing short-leave request first.')
        from sr_hrms.services.optional_work_policies import short_leave_charge
        from sr_hrms.services.short_leave import active_rows
        from frappe.utils import get_first_day, get_last_day
        occupied = sum(int(r.allowance_used or 0) for r in active_rows(employee, get_first_day(day), get_last_day(day), ('Approved','Pending Approval'), for_update=True))
        rules = dict(max_minutes=flt(policy.sl_max_minutes), threshold=flt(policy.sl_threshold_minutes),
                     free_threshold=flt(policy.get('sl_free_threshold_minutes')),
                     free_count=policy.sl_free_count, short_days=flt(policy.sl_short_days),
                     long_days=flt(policy.sl_long_days), long_counts=policy.sl_long_counts == 'Yes')
        slot, charge = short_leave_charge(flt(minutes), occupied, rules)
        if absence_type not in ('Early Departure', 'Late Arrival', 'Other shortage'):
            frappe.throw('Choose a valid absence type.')
        attendance_policy = gateway.get_doc('Attendance Policy', shift.attendance_policy)
        grace_field = {'Early Departure':'early_exit_grace_minutes', 'Late Arrival':'late_entry_grace_minutes'}.get(absence_type)
        exempt = bool(grace_field and attendance_policy.get('grace_counts_as_work') and
                      flt(minutes) <= flt(attendance_policy.get(grace_field)))
        if exempt: slot, charge = 0, 0
        from sr_hrms.services.leave import get_active_allocation, get_leave_type
        allocation = get_active_allocation(employee, policy.sl_leave_type, day, day)
        if allocation:
            allocation = gateway.get_doc('Leave Allocation', allocation.name, for_update=True)
        available = 0
        if allocation and not get_leave_type(policy.sl_leave_type, company).is_leave_without_pay:
            pending = gateway.get_all('Leave Application', filters={'employee': employee,
                'leave_type': policy.sl_leave_type, 'status': 'Pending Approval',
                'from_date': ['<=', allocation.to_date], 'to_date': ['>=', allocation.from_date]}, fields=['total_leave_days'])
            available = max(0, flt(allocation.balance_leaves)-sum(flt(r.total_leave_days) for r in pending))
        paid = min(charge, available)
        if charge > paid and policy.sl_insufficient_balance == 'Reject':
            frappe.throw('Insufficient paid leave balance. This policy rejects unpaid short leave.')
        result.update(minutes=flt(minutes), absence_type=absence_type, grace_exempt=exempt, allowance_used=slot, deduction_days=charge,
                      paid_days=paid, unpaid_days=flt(charge-paid,6), approval=policy.attendance_hr_short_approval)
    else:
        if not doc: frappe.throw('Process attendance before using this action.')
        if action == 'Approve suggestion':
            suggested = doc.get('custom_sr_pending_status')
            if not suggested: frappe.throw('No pending attendance suggestion exists.')
            if request and request.status == 'Pending Approval':
                request.review_permission()
                result.update(suggested='Short Leave', request=request.name, deduction_days=request.deduction_days)
            elif suggested in ('Present', 'Half Day', 'Absent') and not request:
                result['suggested'] = suggested
            else:
                frappe.throw('Correct the missing/changed evidence or resolve its short-leave workflow before approval.')
        elif request:
            frappe.throw('Cancel/reverse the active short-leave request before returning to automatic calculation.')
    signature = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()
    result['quote'] = signature
    if not int(save): return result
    if quote != signature: frappe.throw('The preview changed. Review the current deduction before saving.')
    if action == 'Short Leave':
        from sr_hrms.services.attendance.processor import _shift_window
        from sr_hrms.services.attendance.automation import create_request, apply_hr_request
        start, end = _shift_window(day, shift)[:2]
        if flt(minutes) > (end-start).total_seconds()/60: frappe.throw('Short leave exceeds the assigned shift duration.')
        direct = policy.attendance_hr_short_approval == 'HR direct approval'
        if direct and person.user_id == frappe.session.user and not policy.sl_allow_self_approval:
            frappe.throw('Self approval is disabled.', frappe.PermissionError)
        with writing():
            request = create_request(employee, company, day, start, end, flt(minutes), 0,
                dict(reason=reason, policy=policy.name, minutes=flt(minutes), absence_type=absence_type, reviewer=frappe.session.user), 'HR', policy)
            if direct: request.approve(reason)
        if direct: apply_hr_request(request)
        result['request'] = request.name
    elif action == 'Approve suggestion':
        if request:
            request.approve(reason)
        else:
            doc.update(dict(attendance_status=result['suggested'], source='Manual', processing_status='Manual Override',
                            custom_sr_pending_status='', remarks='HR approved automatic suggestion: '+reason))
            with writing(): doc.save(ignore_permissions=True)
    else:
        from sr_hrms.services.attendance.processor import process_employee_attendance
        from sr_hrms.services.attendance.automation import resume_processing
        doc.update(dict(source='Automatic', processing_status='Draft', manual_in_time=None, manual_out_time=None,
            manual_break_minutes=0, custom_sr_pending_status='', custom_sr_auto_fingerprint='', custom_sr_short_leave_request=None))
        with writing(): doc.save(ignore_permissions=True)
        token = resume_processing.set(True)
        try: process_employee_attendance(employee, day)
        finally: resume_processing.reset(token)
    if doc: doc.add_comment('Info', 'HR attendance decision: '+frappe.utils.escape_html(json.dumps(result, default=str)))
    return result

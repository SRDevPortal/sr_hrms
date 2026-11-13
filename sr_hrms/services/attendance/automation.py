"""Opt-in punch decisions and auditable short-leave ledger reconciliation."""
import hashlib
import json
import math
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
import frappe
from frappe.utils import flt, getdate, get_datetime, get_first_day, get_last_day, now_datetime, today, add_days
from sr_hrms.services import employee_gateway as gateway
from sr_hrms.services.short_leave import calculation_write, CALCULATED_FIELDS
from sr_hrms.services.attendance.automation_policy import enabled
resume_processing = ContextVar('attendance_resume_processing', default=False)


def extra_processing_dates(company):
    policies = frappe.get_all('HR Policy Settings', filters={'company':company, 'status':'Active',
        'effective_from':['<=',today()], 'attendance_mode':['in',['Fully automatic','Automatic with approval']]},
        pluck='auto_wait_minutes')
    if not policies: return []
    windows = gateway.get_all('Shift Type', filters={'company':company}, pluck='allow_check_out_after_shift_end_time')
    lookback = 2 + math.ceil((max(map(flt,policies),default=0)+max(map(flt,windows),default=0))/1440)
    return [getdate(add_days(today(),-offset)) for offset in range(2,lookback)]


@contextmanager
def writing():
    token = calculation_write.set(True)
    try:
        yield
    finally:
        calculation_write.reset(token)


def financial_lock(employee, day):
    if frappe.db.exists('Salary Slip', {'employee': employee, 'status': ['!=', 'Cancelled'],
            'start_date': ['<=', day], 'end_date': ['>=', day]}):
        frappe.throw('Covering payroll must be withdrawn/reversed before changing attendance classification.')
    from sr_hrms.services.policy_requests import lock_day
    lock_day(employee, gateway.get_value('Employee HRO', employee, 'company'), day)


def active_request(employee, day):
    name = frappe.db.get_value('Short Leave Request', {'employee': employee, 'attendance_date': day,
        'status': ['in', ['Pending Approval', 'Approved']]}, 'name', for_update=True)
    return frappe.get_doc('Short Leave Request', name) if name else None


def request_note(request):
    charge = (f'{request.paid_days:g} paid leave / {request.unpaid_days:g} unpaid days' if request.status == 'Approved'
              else f'proposed deduction {request.deduction_days:g} days; balance allocation at approval')
    return f'Short Leave {request.status}: {request.requested_minutes:g} minutes; {charge}.'


def shortage(version, policy, start, end, first, last, work_seconds, expected_hours, intervals):
    """Return chargeable minutes and attendance credit, keeping actual work intact."""
    from sr_hrms.services.attendance.grace import endpoint_credits
    late, early = max(0, (first-start).total_seconds()), max(0, (end-last).total_seconds())
    grace_late, grace_early = endpoint_credits(policy, start, end, first, last)
    waive = grace_late + grace_early
    if policy.get('grace_counts_as_work') and version.auto_grace_treatment == 'Excess beyond grace':
        waive = min(late, flt(policy.late_entry_grace_minutes)*60) + min(early, flt(policy.early_exit_grace_minutes)*60)
    midpoint = max(0, (last-first).total_seconds()-work_seconds)
    if midpoint and not version.get('auto_include_midday'):
        return 0, 0
    required = flt(expected_hours)*3600 or (end-start).total_seconds()
    missing = (max(0, required-work_seconds) if version.auto_shortage_basis == 'Working hours'
               else late+early+(midpoint if version.get('auto_include_midday') else 0))
    minutes = max(0, missing-waive)/60
    credit = max(0, required-work_seconds-grace_late-grace_early)/60
    return minutes, credit


def create_request(employee, company, day, start, end, minutes, credit, evidence, origin, version):
    encoded = json.dumps(evidence, sort_keys=True, default=str)
    doc = frappe.get_doc(dict(doctype='Short Leave Request', employee=employee, company=company,
        attendance_date=day, request_type='Calculated Shortage', from_time=start, to_time=end,
        reason=('Automatic punch classification' if origin == 'Punches' else evidence['reason']),
        calculation_origin=origin, calculated_minutes=minutes, credited_minutes=credit,
        calculation_evidence=encoded, calculation_fingerprint=hashlib.sha256(encoded.encode()).hexdigest()))
    doc.insert(ignore_permissions=True)
    doc.submit_for_approval()
    return doc


def reprice_month(employee, day, force=False):
    """Reconcile date order and affected automatic paid/unpaid splits atomically."""
    from sr_hrms.services.optional_work_policies import short_leave_charge
    from sr_hrms.services.leave_settlement import assert_month_open
    rows = frappe.get_all('Short Leave Request', filters={'employee': employee,
        'attendance_date': ['between', [get_first_day(day), get_last_day(day)]],
        'status': ['in', ['Pending Approval', 'Approved']]}, fields=['name'],
        order_by='attendance_date asc, creation asc, name asc')
    occupied, plan, changed_days = 0, [], []
    for row in rows:
        doc = frappe.get_doc('Short Leave Request', row.name)
        rules = json.loads(doc.rules_snapshot)
        slot, charge = (0, 0) if doc.grace_exempt else short_leave_charge(doc.requested_minutes, occupied, rules)
        occupied += slot
        automatic = doc.calculation_origin in ('Punches','HR times')
        fully = automatic and json.loads(doc.calculation_evidence).get('mode') == 'Fully automatic'
        changed = (slot, charge) != (doc.allowance_used, flt(doc.deduction_days))
        if changed:
            if not automatic or (doc.status == 'Approved' and not fully):
                frappe.throw('Earlier attendance changes monthly allowance order. Review existing manually approved/reserved short leave first.')
            changed_days.append(getdate(doc.attendance_date))
        plan.append((doc, rules, slot, charge, automatic, fully))
    if not force and not changed_days: return
    start = min([getdate(day)] + changed_days)
    affected = [r for r in plan if r[4] and getdate(r[0].attendance_date) >= start and
                (r[0].status == 'Pending Approval' or r[5])]
    # Validate every affected financial record before reversing any balance.
    for doc, rules, slot, charge, automatic, fully in affected:
        financial_lock(employee, doc.attendance_date)
        assert_month_open(employee, doc.leave_type, doc.attendance_date, doc.attendance_date)
    # Refund the affected automatic range first, then consume in date order.
    # Otherwise a later unpaid request could stay unpaid after an earlier refund.
    for doc, rules, slot, charge, automatic, fully in affected:
        if doc.paid_days: doc.ledger(doc.paid_days, 'Cancellation')
        doc.paid_days = doc.unpaid_days = 0
        doc.allocation = None
        doc.allowance_used, doc.deduction_days = slot, charge
        rules.update(allowance_used=slot, deduction_days=charge)
        doc.rules_snapshot = json.dumps(rules, sort_keys=True)
        doc.save_action('Pending Approval', 'Reconciled in attendance-date order after punch processing.')
    for doc, rules, slot, charge, automatic, fully in affected:
        if fully: doc.approve('Automatic allowance and paid/unpaid reconciliation; actual work unchanged.')
        if getdate(doc.attendance_date) != getdate(day):
            frappe.db.set_value('Attendance', {'employee':employee, 'attendance_date':doc.attendance_date,
                'custom_sr_short_leave_request':doc.name}, 'remarks', request_note(doc), update_modified=False)


def classify(result, employee, company, day, shift, policy, version, first, last, seconds,
             expected_hours, intervals, off_day=False, regularization=None, punches=None, manual_evidence=None):
    if not enabled(version) or regularization or off_day:
        return result
    from sr_hrms.services.attendance.processor import _shift_window
    start, end, _, window_end = _shift_window(getdate(day), shift)
    incomplete = bool(punches and policy.checkin_pairing_method == 'Every Valid IN / OUT Pair' and
                      (len(punches) % 2 or punches[0].log_type != 'IN' or punches[-1].log_type != 'OUT'))
    finalize = (window_end if not first or not last or incomplete or version.get('auto_finalize_at') == 'Punch window end' else end)
    if now_datetime() <= finalize + timedelta(minutes=flt(version.auto_wait_minutes)):
        result.update(processing_status='Draft', remarks='Awaiting shift completion and configured punch-sync window.')
        return result
    existing = frappe.db.get_value('Attendance', {'employee': employee, 'attendance_date': day},
        ['custom_sr_auto_fingerprint', 'custom_sr_pending_status'], as_dict=True)
    evidence = dict(first=str(first), last=str(last), seconds=seconds, policy=version.name,
                    attendance_policy=policy.name, mode=version.attendance_mode,
                    attendance_policy_modified=str(policy.modified),
                    basis=version.auto_shortage_basis, grace=version.auto_grace_treatment,
                    punches=[(str(p.time), p.log_type) for p in punches or []],
                    intervals=[(str(a), str(b)) for a,b in intervals or []], expected=expected_hours)
    if manual_evidence:
        evidence.update(evidence_source='HR times',reason='Calculated from HR-entered work times',break_minutes=manual_evidence.get('breaks',0))
    fingerprint = hashlib.sha256(json.dumps(evidence, sort_keys=True, default=str).encode()).hexdigest()
    result.update(custom_sr_auto_fingerprint=fingerprint, custom_sr_pending_status='', custom_sr_short_leave_request=None)
    if existing and existing.custom_sr_auto_fingerprint and existing.custom_sr_auto_fingerprint != fingerprint and version.auto_late_sync == 'HR review':
        result.update(processing_status='Exception', custom_sr_pending_status='Changed punches',
                      custom_sr_auto_fingerprint=existing.custom_sr_auto_fingerprint,
                      remarks='Punch evidence changed. HR must review this attendance.')
        return result
    if result.get('processing_status') == 'Exception' and result.get('remarks', '').startswith('Future punch'):
        return result
    if not first or not last or incomplete:
        request = active_request(employee, day)
        if request:
            result.update(processing_status='Exception', custom_sr_pending_status='Review shortage',
                custom_sr_short_leave_request=request.name, remarks='Punch evidence is incomplete. Review/reverse the existing short leave first.')
            return result
        action = version.auto_no_punch if not punches else version.auto_missing_punch
        result.update(attendance_status='Absent', processing_status='Exception' if action == 'Needs Review' else 'Processed')
        if action == 'Needs Review':
            result['custom_sr_pending_status'] = 'Missing Punch'
    else:
        minutes, credit = shortage(version, policy, start, end, first, last, seconds, expected_hours, intervals)
        eligible = (version.get('auto_short_leave') and
                    (result['attendance_status'] != 'Present' or version.auto_shortage_basis == 'Shift gaps')
                    and flt(version.auto_min_work_hours)*3600 <= seconds
                    and (not policy.get('half_day_before_short_leave')
                         or seconds > (flt(policy.get('maximum_half_day_hours'))
                                       or flt(policy.minimum_hours_half_day))*3600)
                    and 0 < minutes <= flt(version.sl_max_minutes))
        # Human requests and reviewed suggestions retain their frozen decision.
        request = active_request(employee, day)
        if request and request.calculation_origin not in ('Punches','HR times'):
            result['custom_sr_short_leave_request'] = request.name
            if request.status == 'Pending Approval':
                result.update(processing_status='Exception', custom_sr_pending_status='Short Leave')
            return result
        had_request = bool(request)
        from sr_hrms.services.attendance.time_marking import previewing, preview_short
        if previewing.get():
            return preview_short(result,employee,company,day,version,start,end,minutes,credit,eligible,request,evidence,
                'HR times' if manual_evidence else 'Punches')
        changed_evidence = False
        frappe.db.savepoint('automatic_short_leave')
        try:
            with writing():
                if request and request.calculation_fingerprint != fingerprint:
                    if json.loads(request.calculation_evidence).get('mode') != 'Fully automatic' and request.status == 'Approved':
                        frappe.throw('Reviewed attendance evidence changed. HR must reverse the approved short leave first.')
                    financial_lock(employee, day)
                    request.cancel_request('Punch evidence changed; reconcile open attendance.')
                    changed_evidence = True
                    request = None
                if eligible and not request:
                    tombstone = frappe.db.exists('Short Leave Request', {'employee': employee,
                        'attendance_date': day, 'calculation_fingerprint': fingerprint,
                        'status': ['in', ['Rejected', 'Cancelled']]})
                    if tombstone and not resume_processing.get():
                        frappe.throw('An earlier decision rejected/cancelled this punch evidence. HR review is required.')
                    financial_lock(employee, day)
                    request = create_request(employee, company, day, start, end, minutes, credit, evidence, 'HR times' if manual_evidence else 'Punches', version)
                    changed_evidence = True
                if not eligible and request:
                    financial_lock(employee, day)
                    request.cancel_request('Updated punches no longer qualify as short leave.')
                    changed_evidence = True
                    request = None
                if had_request or request:
                    reprice_month(employee, day, force=changed_evidence)
                if request:
                    request.reload()
                    if version.attendance_mode == 'Fully automatic' and request.status == 'Pending Approval':
                        request.approve('Automatically approved by the assigned attendance policy.')
                    result.update(custom_sr_short_leave_request=request.name, attendance_status='Present',
                        processing_status='Processed' if request.status == 'Approved' else 'Exception',
                        custom_sr_pending_status='' if request.status == 'Approved' else 'Short Leave',
                        remarks=request_note(request))
                    return result
        except frappe.ValidationError as exc:
            frappe.db.rollback(save_point='automatic_short_leave')
            result.update(processing_status='Exception', custom_sr_pending_status='Review shortage',
                          remarks='Automatic attendance needs HR review: '+str(exc))
            return result
    if version.attendance_mode == 'Automatic with approval' and result['processing_status'] == 'Processed':
        result.update(custom_sr_pending_status=result['attendance_status'], processing_status='Exception',
                      remarks='Automatic attendance suggestion awaits HR approval.')
    return result


def apply_hr_request(request):
    """HR-attested classification never fabricates a device punch or worked hours."""
    if request.status in ('Cancelled', 'Rejected'):
        name = frappe.db.get_value('Attendance', {'employee': request.employee,
            'attendance_date': request.attendance_date, 'custom_sr_short_leave_request': request.name})
        if name:
            doc = frappe.get_doc('Attendance', name)
            doc.update(dict(custom_sr_short_leave_request=None, custom_sr_pending_status='Review shortage',
                processing_status='Exception', remarks='HR short leave was cancelled; review attendance.'))
            with writing(): doc.save(ignore_permissions=True)
        return
    if request.status != 'Approved': return
    from sr_hrms.api.manual_attendance import context
    _, schedule, _, shift, blocked = context(request.employee, request.company, getdate(request.attendance_date))
    if blocked: frappe.throw(blocked)
    financial_lock(request.employee, request.attendance_date)
    name = frappe.db.get_value('Attendance', {'employee': request.employee, 'attendance_date': request.attendance_date})
    doc = frappe.get_doc('Attendance', name) if name else frappe.new_doc('Attendance')
    if doc.processing_status == 'Locked': frappe.throw('Attendance is locked.')
    doc.update(dict(employee=request.employee, company=request.company, attendance_date=request.attendance_date,
        work_schedule=schedule.name, shift_type=shift.name, attendance_status='Present', source='Manual',
        processing_status='Manual Override', custom_sr_pending_status='',
        custom_sr_short_leave_request=request.name, remarks='HR Short Leave: '+request.reason))
    with writing():
        doc.save(ignore_permissions=True)

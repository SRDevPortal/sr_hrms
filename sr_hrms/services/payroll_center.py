"""Monthly payroll workspace. Reuse the existing payroll and attendance transactions."""
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from contextvars import ContextVar

import frappe
from frappe.utils import add_months, flt, getdate, get_last_day, now_datetime, today

from sr_hrms.services import payroll_readiness as checks, payroll_wizard as wizard
from sr_hrms.services.company_workflows import settings_for
from sr_hrms.services.payroll import require_company_payroll_manager
from sr_hrms.services.payroll_rules import company_payroll_settings
from sr_hrms.single_company import company as site_company

BATCH = 'Payroll Center Batch'
inside = ContextVar('payroll_center', default=None)
FINAL = ('Paid/Locked', 'Cancelled', 'Reversed')


def company():
    owner = site_company()
    if not owner:
        frappe.throw('Configure the HRMS company first.')
    require_company_payroll_manager(owner)
    return owner


def dates(month):
    if not isinstance(month, str) or not re.fullmatch(r'(19|20)[0-9]{2}-(0[1-9]|1[0-2])', month):
        frappe.throw('Choose a valid payroll month.')
    start = getdate(month + '-01')
    return start, get_last_day(start)


def rules(owner):
    cfg = settings_for(owner)
    if not cfg or not cfg.get('center_rules'):
        cfg = frappe._dict()
    return frappe._dict(absence=flt(cfg.absence_alert or 80), variance=flt(cfg.net_alert or 10),
        hold=bool(cfg.hold_bank), together=bool(cfg.all_together), missing=bool(cfg.review_missing),
        chain=[(r.approver, r.department, flt(r.minimum_net)) for r in cfg.approval_steps or []],
        checker=bool(company_payroll_settings(owner).maker_checker_required))


def digest(value):
    return hashlib.sha256(json.dumps(value, default=str, sort_keys=True).encode()).hexdigest()


def compare_pay(current, prior, threshold):
    if not prior or not current:
        return {}
    change = flt(current['net_pay'] - prior['net_pay'], 2)
    pct = flt(change * 100 / abs(prior['net_pay']), 2) if prior['net_pay'] else None
    reasons = []
    for key, label in [('payable_days','Payable days'), ('gross_pay','Gross pay'),
                       ('total_deduction','Deductions'), ('pf_employee_contribution','PF'), ('tds_amount','TDS')]:
        delta = flt(current.get(key, 0) - prior.get(key, 0), 2)
        if delta:
            reasons.append(f'{label} {delta:+.2f}')
    return dict(previous=prior['net_pay'], delta=change, percent=pct,
        review=bool(change and (pct is None or abs(pct) >= threshold)),
        reasons=reasons or (['Check adjustments and reimbursements'] if change else []))


def attendance_summary(marks, threshold):
    daily = defaultdict(set)
    automatic = defaultdict(set)
    personal = defaultdict(list)
    for mark in marks:
        day = str(mark.attendance_date)
        personal[mark.employee].append(mark)
        if mark.attendance_status not in ('Weekly Off', 'Holiday', 'On Leave', 'Leave'):
            daily[day].add(mark.employee)
        if mark.attendance_status == 'Absent' and mark.source == 'Automatic':
            automatic[day].add(mark.employee)
    alerts = []
    for day, names in sorted(automatic.items()):
        total = len(daily[day])
        if total and len(names) * 100 >= total * threshold:
            alerts.append(dict(day=day, count=len(names), total=total))
    return personal, alerts


def attendance(owner, start, end):
    return frappe.get_all('Attendance', filters=dict(company=owner, attendance_date=['between',[start,end]],
        docstatus=['<',2], custom_sr_archived=0), fields=('name employee attendance_date attendance_status source processing_status modified '
                'first_checkin last_checkout in_time out_time manual_in_time manual_out_time custom_sr_time_based').split(),
        order_by='attendance_date, name')


def _describe(owner, start, end, rows, opts, marks=None):
    config = checks.center_config(owner)
    prior = add_months(start, -1)
    previous = defaultdict(list)
    for slip in frappe.get_all('Salary Slip', filters=dict(company=owner, status='Submitted',
            start_date=prior, end_date=get_last_day(prior)), fields=['employee','payable_days','gross_pay',
                'total_deduction','pf_employee_contribution','tds_amount','net_pay','currency']):
        previous[slip.employee].append(slip)
    currency = frappe.get_cached_value('Company', owner, 'default_currency')
    people, alerts = attendance_summary(marks if marks is not None else attendance(owner, start, end), opts.absence)
    alert_dates = {x['day'] for x in alerts}
    for r in rows:
        marks = people[r.employee]
        r.counts = dict(Counter(m.attendance_status or 'Unknown' for m in marks))
        r.auto_dates = [str(m.attendance_date) for m in marks if m.source=='Automatic' and m.attendance_status=='Absent']
        r.payment_hold = bool(r.bank_issues or r.bank=='Unchecked')
        r.comparison = {}
        if r.state == 'Excluded':
            continue
        if end == getdate(today()) and config.get('last_day_run'):
            for mark in marks:
                if getdate(mark.attendance_date) != end:
                    continue
                start_time = mark.first_checkin or mark.in_time or mark.manual_in_time
                finish_time = mark.last_checkout or mark.out_time or mark.manual_out_time
                if bool(start_time) != bool(finish_time) or (mark.custom_sr_time_based
                        and mark.attendance_status in ('Present','Half Day') and not finish_time):
                    r.errors.append('Last-day punch incomplete. Verify check-in and check-out before closing.')
        if opts.hold and r.bank_issues:
            r.errors = [v for v in r.errors if v not in r.bank_issues]
            r.warnings.extend('Payment hold · ' + v for v in r.bank_issues)
        if opts.missing and r.missing and not r.closed and end < getdate(today()):
            r.errors = [v for v in r.errors if 'working day(s) without attendance' not in v]
            r.warnings.append('Missing working dates require attendance processing')
        history = previous[r.employee]
        if len(history)==1 and history[0].currency == currency:
            r.comparison = compare_pay(r.projected or r.expected, history[0], opts.variance)
        elif history:
            r.warnings.append('Previous salary is not directly comparable')
        if r.expected:
            gross = r.expected['gross_pay']
            if not r.expected['net_pay']:
                r.warnings.append('Zero net pay. Verify attendance and deductions.')
            if config.get('deduction_alert') and gross > 0 and r.expected['total_deduction'] * 100 >= gross * config.deduction_alert:
                r.warnings.append('Deductions reached the configured share of gross pay.')
            if config.get('ot_alert') and (r.overtime_hours or 0) >= config.ot_alert:
                r.warnings.append(f'Check {r.overtime_hours} overtime hours against approvals.')
        if r.expected and r.expected['net_pay'] < 0:
            r.errors.append('Negative salary requires correction')
        if r.closed and not r.expected and not r.errors:
            r.errors.append('Calculation unavailable')
        r.result = 'Blocked' if r.errors else 'Review' if r.warnings else 'Ready'
    from sr_hrms.services.payroll_review import enrich
    enrich(owner, start, rows, people, alert_dates, config)
    return alerts


def _batches(owner, start, end):
    from sr_hrms.services.payroll_coverage import scope
    found = []
    for name in frappe.get_all('Payroll Entry', filters=dict(company=owner, start_date=start,
            end_date=end, payroll_type='Regular'), pluck='name', order_by='creation desc'):
        entry = frappe.get_doc('Payroll Entry', name)
        members = {r.employee for r in entry.employees} or scope(entry)
        found.append(dict(name=name,status=entry.status,net=entry.total_net_pay,
            employees=sorted(members) if members is not None else None,
            managed=bool(frappe.db.exists(BATCH, name))))
    return found


def _page_size(roster, offset, start, end):
    # Keep expensive salary simulations bounded, but avoid separate requests
    # for every 25 employees outside the period. Preserve the roster order.
    active = size = 0
    for person in roster[offset:offset + 200]:
        if checks.employment(person, start, end) != 'Excluded':
            if active >= 25:
                break
            active += 1
        size += 1
    return size


def _roster(owner, month, opts):
    roster = frappe.get_all('Employee', filters={'company':owner}, order_by='employee_name, name',
        fields=['name', 'employee_name', 'department', 'modified', 'status', 'custom_sr_status', 'date_of_joining',
                'custom_sr_last_working_date', 'relieving_date', 'custom_sr_archived'])
    token = digest([owner, month, today(), opts, roster])
    return roster, token


@frappe.whitelist()
def preview_plan(month):
    """Return a searchable roster without salary amounts or payment details."""
    owner = company()
    start, end = dates(month)
    roster, token = _roster(owner, month, rules(owner))
    offsets = [0]
    while offsets[-1] < len(roster):
        nxt = offsets[-1] + _page_size(roster, offsets[-1], start, end)
        if nxt >= len(roster):
            break
        offsets.append(nxt)
    return dict(company=owner, roster_token=token, offsets=offsets, rows=[
        dict(employee=p.name, employee_name=p.employee_name, department=p.department,
             state=checks.employment(p, start, end)) for p in roster])


@frappe.whitelist()
def overview(month, offset=None, roster_token=None):
    owner = company()
    start, end = dates(month)
    opts = rules(owner)
    marks = None
    if offset is None:
        data = checks.dashboard(month)
    else:
        if not re.fullmatch(r'[0-9]{1,8}', str(offset)):
            frappe.throw('Invalid payroll page.')
        offset = int(offset)
        roster, token = _roster(owner, month, opts)
        if (offset or roster_token is not None) and (roster_token != token or (offset and offset >= len(roster))):
            frappe.throw('Employees changed. Refresh payroll.')
        names = [p.name for p in roster]
        limit = _page_size(roster, offset, start, end)
        subset = names[offset:offset + limit]
        from sr_hrms.services.hr_policy import preview_policy_scope
        marks = attendance(owner, start, end)
        from sr_hrms.services import payroll_preview_reads
        with preview_policy_scope(owner), payroll_preview_reads.page(owner, subset, start, end):
            data = checks.dashboard_rows(owner, month, subset or None, names, marks=marks)
        data.update(roster_token=token, total=len(names),
                    next_offset=offset+limit if len(names)>offset+limit else None)
        cfg = checks.center_config(owner)
        if not offset and len(names)>limit and cfg.get('bank_controls') and cfg.bank_duplicate:
            # Only return the identities needing review. Never send bank data or account hashes.
            by_account = defaultdict(list)
            modes = {}
            for profile in frappe.get_all('Employee Payroll Profile', filters=dict(
                    company=owner, status='Active', effective_from=['<=', end]),
                    fields=['employee', 'payment_mode'], order_by='effective_from desc'):
                modes.setdefault(profile.employee, profile.payment_mode)
            for person in frappe.get_all('Employee', filters={'company':owner},
                    fields=['name','custom_sr_payment_mode','salary_mode','custom_sr_status']):
                if person.custom_sr_status in ('Exited', 'Pending Onboarding'):
                    continue
                mode = modes.get(person.name)
                if (mode or person.custom_sr_payment_mode or person.salary_mode) in ('Bank','Bank Transfer'):
                    number, code, _ = checks.bank_details(frappe.get_doc('Employee',person.name))
                    if number:
                        by_account[(number.upper(),code)].append(person.name)
            data['shared'] = [emp for ids in by_account.values() if len(ids)>1 for emp in ids]
    data['as_of'] = getdate(today())
    for row in data['rows']:
        if row.get('preview_note'):
            row.warnings.remove(row.preview_note)
    data['alerts'] = _describe(owner, start, end, data['rows'], opts, marks)
    data['batches'] = _batches(owner, start, end)
    for row in data['rows']:
        if row.get('preview_from') and row.result == 'Ready':
            row.result = 'Upcoming'
        row.batch = next((b['name'] for b in data['batches'] if b['status'] not in ('Cancelled','Reversed')
            and (b['employees'] is None or row.employee in b['employees'])), None)
    data['threshold'] = opts.variance
    data['together'] = opts.together
    data['hold_bank'] = opts.hold
    config = checks.center_config(owner)
    from sr_hrms.single_company import effective_roles
    data['can_review_attendance'] = frappe.session.user=='Administrator' or 'HR Manager HRO' in effective_roles()
    data['inline_corrections'] = bool(config.get('inline_corrections'))
    data['guided_confirmation'] = bool(config.get('guided_confirmation'))
    return data


def _selected(month, employees):
    owner = company()
    start, end = dates(month)
    ids = frappe.parse_json(employees)
    if not isinstance(ids, list) or not ids or not all(isinstance(k,str) and k for k in ids) or len(set(ids)) != len(ids):
        frappe.throw('Select one or more distinct employees.')
    if end >= getdate(today()) and not checks.last_day_enabled(owner, end):
        frappe.throw('Payroll is unavailable before month close. Check the last-day setting.')
    opts = rules(owner)
    if opts.together and set(ids) != {p['value'] for p in wizard.eligible_employees(owner, str(start))}:
        frappe.throw('This company requires all eligible employees in one batch.')
    return owner, start, end, ids, opts


def _attendance_call(fn, *args):
    marker = inside.set('checking')
    try:
        return fn(*args)
    finally:
        inside.reset(marker)


@frappe.whitelist()
def review(month, employees):
    result, _ = _review(month, employees)
    return result


def _review(month, employees, lock=False):
    owner, start, end, ids, opts = _selected(month, employees)
    result = _attendance_call(wizard.review, owner, str(start), ids)
    rows = checks.inspect_month(owner, start, end, ids)
    alerts = _describe(owner, start, end, rows, opts)
    issues = list(result['issues'])
    for r in rows:
        issues.extend(f'{r.employee} · {v}' for v in r.errors)
        if r.required:
            issues.append(f"{r.employee_name} · Confirm {', '.join(r.required).lower()} before proceeding")
    banks = _bank_snapshot(rows, lock)
    return dict(status=result['status'], period=result['period'], issues=list(dict.fromkeys(issues)),
        warnings=[f'{r.employee} · {w}' for r in rows for w in r.warnings], alerts=alerts,
        retryable=bool((result.get('processing') or {}).get('retryable')),
        token=digest([result['token'], opts, rows, alerts, banks])), banks


def _log(state, action, reason='', **extra):
    state['events'].append(dict(action=action, user=frappe.session.user, at=str(now_datetime()),
                                reason=reason, **extra))


def _save(record, state):
    record.state_json = json.dumps(state, default=str, sort_keys=True)
    record.save(ignore_permissions=True)


@frappe.whitelist(methods=['POST'])
def proceed(month, employees, token, action, reason=''):
    owner, start, end, ids, opts = _selected(month, employees)
    frappe.get_doc('Company',owner,for_update=True)
    result, banks = _review(month, ids, lock=True)
    if token != result['token'] or result['issues']:
        frappe.throw('Refresh attendance review and resolve issues before continuing.')
    if reason or result['warnings']:
        _reason(reason)
    latest = _attendance_call(wizard.review, owner, str(start), ids)
    if action=='close' and (latest['status']!='Closed'):
        response = _attendance_call(wizard.confirm_attendance, owner, str(start), ids, latest['token'])
        if reason and response.get('period'):
            frappe.get_doc('Attendance Period', response['period']).add_comment('Info',frappe.utils.escape_html(reason))
        return dict(status=response['status'])
    if action != 'calculate' or latest['status'] != 'Closed':
        frappe.throw('Wait for attendance to close and review the final figures.')
    marker = inside.set('creating')
    try:
        preview = wizard.calculate(owner, str(start), ids, latest['token'])
    finally:
        inside.reset(marker)
    if preview['issues']:
        frappe.throw('\n'.join(preview['issues']))
    name = preview['payroll_entry']
    state = dict(events=[], approvals=[], payments={}, maker=frappe.session.user)
    if checks.center_config(owner).get('bank_recheck'):
        state['banks'] = banks
    if end == getdate(today()):
        from sr_hrms.services.hr_policy import policy_for
        state['pending_settlement'] = any(policy_for(owner, start, emp) and
            frappe.db.exists('Leave Allocation', dict(employee=emp, company=owner, status='Active',
                from_date=['<=',end], to_date=['>=',start])) for emp in ids)
    _log(state,'Calculated',reason)
    _save(frappe.get_doc(dict(doctype=BATCH,company=owner,payroll_entry=name)), state)
    return dict(status='Calculated', name=name)


def guard_creation(entry):
    if entry.payroll_type != 'Regular' or inside.get() is not None:
        return
    cfg = settings_for(entry.company)
    if cfg and cfg.get('center_rules') and (cfg.approval_steps or cfg.all_together):
        frappe.throw('Start regular payroll in Payroll Center to follow the configured approval and selection rules.')


def guard(name, owner):
    """Protect center batches even if opened from the legacy entry or slip form."""
    if not name or inside.get() == name or not frappe.db.exists('DocType', BATCH):
        return
    if frappe.db.exists(BATCH, name):
        frappe.throw('Manage this batch in Payroll Center to preserve approvals and payment history.')


def _entry(name, lock=False):
    owner = company()
    if not isinstance(name, str) or not name:
        frappe.throw('Select a payroll entry.')
    if lock:
        frappe.get_doc('Company',owner,for_update=True)
    entry = frappe.get_doc('Payroll Entry',name,for_update=lock)
    if entry.company != owner or entry.payroll_type != 'Regular':
        frappe.throw('Payroll access denied.', frappe.PermissionError)
    entry.check_permission('read')
    return entry


def _state(entry, lock=False):
    if frappe.db.exists(BATCH, entry.name):
        record = frappe.get_doc(BATCH, entry.name, for_update=lock)
        if record.company != entry.company or record.payroll_entry != entry.name:
            frappe.throw('Batch identity mismatch.')
        return record, json.loads(record.state_json)
    return None, dict(events=[], approvals=[], payments={}, maker=entry.owner)


def _routing(opts, rows):
    departments = {r.department for r in rows}
    net = sum((r.expected or {}).get('net_pay',0) for r in rows)
    return list(dict.fromkeys(user for user, dept, minimum in opts.chain
        if (not dept or dept in departments) and net >= minimum))


def _bank_snapshot(rows, lock=False):
    result = {}
    for r in sorted(rows, key=lambda item: item.employee):
        if r.payment_mode in ('Bank', 'Bank Transfer'):
            doc = frappe.get_doc('Employee', r.employee, for_update=lock)
            result[r.employee] = digest(checks.bank_details(doc))
    return result


def _inspect(entry, state, lock=False):
    owner = entry.company
    start, end = getdate(entry.start_date), getdate(entry.end_date)
    opts = rules(owner)
    members = {r.employee for r in entry.employees}
    if not members or len(members) != len(entry.employees):
        frappe.throw('Review employee selection before proceeding.')
    rows = checks.inspect_month(owner, start, end, members)
    rows.sort(key=lambda x:x.employee)
    issues = checks.reconcile(rows, owner, start, end, entry)
    if state.get('pending_settlement') and end < getdate(today()):
        issues.append('Recalculate after month-end to include leave settlement before submission.')
    _describe(owner, start, end, rows, opts)
    current_banks = _bank_snapshot(rows, lock)
    config = checks.center_config(owner)
    for r in rows:
        if r.state=='Excluded' or not r.closed:
            issues.append(f'{r.employee} · Check employment dates and attendance closure')
        if not r.expected:
            issues.append(f'{r.employee} · Salary needs review')
        issues.extend(f'{r.employee} · {x}' for x in r.errors)
        if r.required and entry.status not in FINAL and entry.status!='Submitted':
            issues.append(f"{r.employee_name} · Confirm {', '.join(r.required).lower()} in employee details")
        r.received = state.get('received', {}).get(r.employee, 0)
        r.payment = state['payments'].get(r.employee, 'On hold' if r.payment_hold else 'Pending')
        if r.payment == 'Paid':
            r.received = (r.actual or {}).get('net_pay', r.received)
            r.payment_hold = False
        elif (entry.status not in FINAL and r.employee in current_banks and 'banks' in state
              and current_banks[r.employee] != state['banks'].get(r.employee)):
            r.warnings.append('Bank details changed. Confirm the beneficiary and payment reference.')
            if config.get('bank_recheck') or r.payment in ('Processing', 'File generated','Part paid'):
                r.bank_review = not r.payment_hold and r.payment not in ('Processing', 'File generated')
                r.payment_hold = True
    if entry.status == 'Calculated':
        for r in rows:
            if r.actual:
                issues.append('Unexpected existing slip. Review this batch.')
            r.match='Preview'
    source = [(a.employee, a.modified) for a in attendance(owner,start,end) if a.employee in members]
    for dt, field in [('Salary Structure Assignment','from_date'),('Employee Payroll Profile','effective_from'),
                      ('Additional Salary','payroll_date'),('Leave Application','from_date')]:
        source.extend((dt,x.name,x.modified) for x in frappe.get_all(dt,filters=dict(company=owner,
            employee=['in',sorted(members)], **{field:['<=',end]}), fields=['name','modified'],order_by='name'))
    signature = digest([opts, source, [(r.employee,r.state,r.expected,r.days,r.breakdown,r.payment_mode) for r in rows]])
    chain = _routing(opts,rows)
    stale = bool(state.get('signed') and state['signed'] != signature)
    approved = [] if stale else state['approvals']
    pending = [u for u in chain if u not in approved]
    return dict(name=entry.name, status=entry.status, currency=entry.currency, maker=state['maker'],
        can_submit=end < getdate(today()), pending_settlement=bool(state.get('pending_settlement')),
        rows=rows, issues=list(dict.fromkeys(issues)), signature=signature, stale=stale,
        next_approver=pending[0] if pending else None, approvals=approved, checker=opts.checker,
        events=state['events'], token=digest([signature,entry.modified,state,issues,current_banks,
            [(r.employee,r.actual,r.payment_hold,r.match) for r in rows]]))


@frappe.whitelist()
def detail(name):
    entry = _entry(name)
    record, state = _state(entry)
    if not record:
        frappe.throw('Use the original Payroll Entry for this existing batch.')
    return _inspect(entry,state)


def _status(entry, *allowed):
    if entry.status not in allowed:
        frappe.throw('This step is unavailable. Refresh the batch.')


def _reason(reason):
    if not isinstance(reason,str) or not reason.strip() or len(reason)>500:
        frappe.throw('Enter a reason or reference of up to 500 characters.')


def _record_reference(state, employee, reference):
    refs = state.setdefault('references', {}).setdefault(employee, [])
    value = reference.strip().casefold()
    if value in refs:
        frappe.throw('This payment reference is already recorded for the employee.')
    refs.append(value)


def _payment(entry, state, info, employee, target, reason):
    _status(entry, 'Submitted')
    _reason(reason)
    row = next((r for r in info['rows'] if r.employee==employee),None)
    if not row or row.payment=='Paid' or target not in ('On hold','Processing','Failed','Paid','Pending'):
        frappe.throw('Invalid payment transition.')
    transitions = {'Pending':('On hold','Processing','Paid'), 'On hold':('Pending',),
        'Processing':('Failed','Paid'), 'Failed':('Processing','On hold','Pending'),
        'File generated':('Processing','Paid','Failed')}
    if target not in transitions.get(row.payment, ()):
        frappe.throw('Invalid payment transition.')
    if row.payment_hold and target in ('Pending','Processing','Paid'):
        frappe.throw('Resolve the payment details first.')
    if target == 'Paid':
        _record_reference(state, employee, reason)
    state['payments'][employee]=target
    _log(state,target,reason,employee=employee,previous=row.payment,net=row.actual['net_pay'])


@frappe.whitelist(methods=['POST'])
def action(name, token, step, reason='', employee=None, target=None):
    if reason:
        _reason(reason)
    entry = _entry(name, True)
    record, state = _state(entry,True)
    if not record or entry.status in FINAL:
        frappe.throw('Select an open Payroll Center batch.')
    info = _inspect(entry,state,lock=True)
    if token != info['token']:
        frappe.throw('Payroll changed. Refresh the batch and review again.')
    result = dict(name=name)
    marker = inside.set(name)
    try:
        if step in ('correct','reverse'):
            _reason(reason)
            if any(v in ('Paid','Processing','File generated','Part paid') for v in state['payments'].values()):
                frappe.throw('Resolve payments first. Use future adjustments for paid employees.')
            previous = [(r.employee,r.actual) for r in info['rows']]
            if step=='reverse':
                _status(entry,'Submitted')
                entry.reverse_payroll(reason)
                replacement = entry.create_replacement(reason)
                next_entry = _entry(replacement, True)
                next_entry.calculate_salary_days()
                new_state = dict(events=[], approvals=[], payments={}, maker=frappe.session.user)
                _log(new_state,'Replacement',reason,previous=name)
                _save(frappe.get_doc(dict(doctype=BATCH,company=entry.company,payroll_entry=replacement)),new_state)
                result['name']=replacement
            else:
                _status(entry,'Calculated','Generated','Reviewed','Approved')
                if entry.status!='Calculated':
                    entry.withdraw_for_recalculation(reason)
                entry.calculate_salary_days()
                if getdate(entry.end_date) < getdate(today()):
                    preview = wizard._salary_review(entry.name, settle=True)
                    if preview['issues']:
                        frappe.throw('\n'.join(preview['issues']))
                    state.pop('pending_settlement', None)
                state.update(approvals=[], signed=None, maker=frappe.session.user)
            _log(state,step,reason,previous=previous)
        else:
            if info['issues'] or info['stale']:
                frappe.throw('Inputs changed or need correction. Recalculate and obtain new approvals.')
            if step=='approve':
                _status(entry,'Calculated')
                if frappe.session.user != info['next_approver'] or state['maker']==frappe.session.user:
                    frappe.throw('The designated independent approver is required.', frappe.PermissionError)
                state['approvals'].append(frappe.session.user)
                state['signed']=info['signature']
            elif step=='generate':
                _status(entry,'Calculated')
                if info['next_approver']:
                    frappe.throw('Obtain the remaining approvals first.')
                if any(r.warnings for r in info['rows']):
                    _reason(reason)
                state['signed']=info['signature']
                if 'banks' not in state:
                    state['banks'] = _bank_snapshot(info['rows'], True)
                entry.generate_salary_slips()
                verified = _inspect(entry,state)
                if verified['issues'] or verified['stale']:
                    frappe.throw('Generated amounts differ from the preview. Recalculate before generating.')
            elif step=='review':
                _status(entry,'Generated')
                if not info['checker']:
                    frappe.throw('Maker-checker is disabled.')
                entry.mark_reviewed(reason)
            elif step=='authorize':
                _status(entry,'Reviewed')
                if entry.owner == frappe.session.user or state['maker']==frappe.session.user:
                    frappe.throw('An independent checker is required.',frappe.PermissionError)
                entry.approve_payroll()
            elif step=='submit':
                _status(entry, 'Approved' if info['checker'] else 'Generated')
                entry.submit_payroll()
            elif step == 'verify_bank':
                _status(entry, 'Calculated', 'Generated', 'Reviewed', 'Approved', 'Submitted')
                _reason(reason)
                row = next((r for r in info['rows'] if r.employee == employee), None)
                if not row or not row.bank_review:
                    frappe.throw('Select changed bank details eligible for verification.')
                person = frappe.get_doc('Employee', employee, for_update=True)
                person.check_permission('read')
                if frappe.session.user in (state['maker'], person.modified_by):
                    frappe.throw('Another payroll manager must verify this beneficiary.', frappe.PermissionError)
                state['banks'][employee] = digest(checks.bank_details(person))
                _log(state, 'Bank verified', reason, employee=employee)
            elif step=='payments':
                _status(entry, 'Submitted')
                from sr_hrms.services.payroll_review import payments
                payments(state,info,employee)
            elif step=='payment':
                _payment(entry,state,info,employee,target,reason)
            elif step=='lock':
                _status(entry,'Submitted')
                if not all(r.payment=='Paid' and not r.payment_hold for r in info['rows']):
                    frappe.throw('Confirm every payment before locking the payroll.')
                entry.mark_paid_and_lock()
            else:
                frappe.throw('Unknown action.')
            if step not in ('payment', 'payments', 'verify_bank'):
                _log(state,step,reason,totals=[(r.employee,r.expected['net_pay']) for r in info['rows']])
        _save(record,state)
        return result
    finally:
        inside.reset(marker)


def _cell(text):
    value = str(text or '')
    return "'" + value if value.lstrip().startswith(('=', '+','-','@')) else value


@frappe.whitelist(methods=['POST'])
def bank_file(name, token):
    from sr_hrms.single_company import effective_roles
    if frappe.session.user!='Administrator' and 'HR Manager HRO' not in effective_roles():
        frappe.throw('HR payroll export access required.',frappe.PermissionError)
    entry = _entry(name,True)
    _status(entry,'Submitted')
    record,state = _state(entry,True)
    if not record:
        frappe.throw('Use a Payroll Center batch.')
    info = _inspect(entry,state,lock=True)
    if token != info['token'] or info['stale'] or info['issues']:
        frappe.throw('Refresh and resolve outstanding payroll issues first.')
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['Employee','Beneficiary','Account','IFSC','Currency','Net pay','Slip'])
    selected = []
    for r in info['rows']:
        if r.payment_hold or r.payment!='Pending' or r.payment_mode not in ('Bank Transfer','Bank') or r.actual['net_pay']<=0:
            continue
        emp = frappe.get_doc('Employee',r.employee,for_update=True)
        emp.check_permission('read')
        account, code, beneficiary = checks.bank_details(emp)
        if checks.bank_errors(account,code,frappe.get_cached_value('Company',entry.company,'country')=='India',
                              checks.center_config(entry.company)):
            frappe.throw('Bank details changed. Refresh the batch.')
        writer.writerow([_cell(r.employee),_cell(beneficiary),
            _cell(re.sub(r'\s+', '', account)),_cell((code or '').strip().upper()),_cell(entry.currency),format(r.actual['net_pay'],'.2f'),_cell(r.slip)])
        state.setdefault('banks', {})[r.employee] = digest((account, code, beneficiary))
        selected.append(r.employee)
        state['payments'][r.employee]='File generated'
    if not selected:
        frappe.throw('No pending bank transfers are eligible.')
    _log(state,'Bank file generated',employees=selected)
    _save(record,state)
    frappe.local.response.filename='bank-'+name+'.csv'
    frappe.local.response.filecontent=buf.getvalue().encode('utf-8-sig')
    frappe.local.response.type='download'

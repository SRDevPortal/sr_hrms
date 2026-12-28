"""Guided payroll orchestration. Existing closing and payroll engines remain authoritative."""
import hashlib
import json
from datetime import timedelta
import frappe
from frappe.utils import getdate, get_first_day, get_last_day, today
from sr_hrms.services import employee_gateway as g
from sr_hrms.services.payroll import require_company_payroll_manager, calculate_employee_payroll_detail, calculate_salary_slip, validate_monthly_payroll_dates
from sr_hrms.services.attendance.period_scope import employees as period_employees, intersects


@frappe.whitelist()
def eligible_employees(company, month):
    require_company_payroll_manager(company)
    if not month:
        return []
    start, end = get_first_day(month), get_last_day(month)
    return [dict(value=p.name, label=p.employee_name, description=p.name) for p in frappe.get_all('Employee',
        filters={'company': company}, fields=['name', 'employee_name', 'date_of_joining', 'relieving_date', 'custom_sr_status'], order_by='employee_name')
        if p.custom_sr_status != 'Pending Onboarding' and (not p.date_of_joining or getdate(p.date_of_joining) <= end)
        and (not p.relieving_date or getdate(p.relieving_date) >= start)]


def _selection(company, month, employees):
    require_company_payroll_manager(company)
    if not month:
        frappe.throw('Choose a payroll month.')
    start, end = get_first_day(month), get_last_day(month)
    names = frappe.parse_json(employees)
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names) or len(names) != len(set(names)):
        frappe.throw('Select employees without empty or duplicate selections.')
    rows = frappe.get_all('Employee', filters={'company': company, 'name': ['in', names]},
        fields=['name', 'employee_name', 'date_of_joining', 'relieving_date', 'custom_sr_status'], order_by='employee_name')
    if len(rows) != len(names):
        frappe.throw('Selected employees must belong to this company.', frappe.PermissionError)
    for row in rows:
        if row.custom_sr_status == 'Pending Onboarding' or (row.date_of_joining and getdate(row.date_of_joining) > end) or (row.relieving_date and getdate(row.relieving_date) < start):
            frappe.throw(f'{row.employee_name}: onboarding or employment dates do not cover this month.')
    return start, end, rows


def _period(company, start, end, names, conflicts=None):
    matches = []
    conflicts = conflicts if conflicts is not None else []
    for row in frappe.get_all('Attendance Period', filters={'company': company,
            'from_date': ['<=', end], 'to_date': ['>=', start]}, pluck='name'):
        p = frappe.get_doc('Attendance Period', row)
        scope = period_employees(p)
        if intersects(scope, names):
            if scope == names and getdate(p.from_date) == start and getdate(p.to_date) == end:
                matches.append(p)
            else:
                affected = sorted(names if scope is None else names & scope)
                labels = frappe.get_all('Employee', filters={'company': company, 'name': ['in', affected]},
                    fields=['name', 'employee_name'], order_by='employee_name')
                conflicts.append(dict(period=p.name, employees=affected,
                    employee_names=[r.employee_name for r in labels], status=p.status,
                    start=str(p.from_date), end=str(p.to_date)))
    if conflicts:
        descriptions = []
        for item in conflicts:
            who = ', '.join(item['employee_names'])
            state = 'already finalised' if item['status'] == 'Closed' else 'already being verified' if item['status'] == 'Processing' else 'already saved separately'
            descriptions.append(f"{who}: attendance is {state} for {item['start']} to {item['end']}.")
        frappe.throw(' '.join(descriptions) + ' Run these employees separately, or remove them from this selection to continue with the remaining employees. No employee has been removed automatically.')
    if len(matches) > 1:
        frappe.throw('Multiple attendance periods match. Resolve the overlap before continuing.')
    return matches[0] if matches else None


def _entry(company, start, end, period=None):
    return g.get_doc(dict(doctype='Payroll Entry', company=company, start_date=start, end_date=end,
        payroll_type='Regular', payroll_frequency='Monthly', attendance_period=period.name if period else None,
        posting_date=today(), payment_date=end, status='Draft'))


def _draft(name, company, start, end):
    if not name:
        return None
    entry = g.get_doc('Payroll Entry', name)
    entry.check_permission('write')
    if entry.company != company:
        frappe.throw('Payroll belongs to another company.', frappe.PermissionError)
    if entry.status != 'Draft' or entry.payroll_type != 'Regular' or getdate(entry.start_date) != start or getdate(entry.end_date) != end:
        frappe.throw('Resume a Draft regular payroll for the same month, or start a new payroll.')
    if frappe.db.exists('Salary Slip', {'payroll_entry':name}):
        frappe.throw('This payroll already has salary slips. Open it to review the existing workflow.')
    return entry


def _collect(callback, issues):
    if frappe.local.message_log is None:
        frappe.local.message_log = []
    before = len(frappe.local.message_log)
    try:
        return callback()
    except frappe.ValidationError as exc:
        issues.append(str(exc))
    finally:
        del frappe.local.message_log[before:]


@frappe.whitelist()
def review(company, month, employees, payroll_entry=None):
    start, end, people = _selection(company, month, employees)
    draft = _draft(payroll_entry, company, start, end)
    names = {p.name for p in people}
    issues = []
    from sr_hrms.services.payroll_coverage import discover, scope
    coverage = discover(company, start, end, names)
    pending_names = names - set(coverage)
    conflicts = []
    period = _collect(lambda: _period(company, start, end, pending_names, conflicts), issues) if pending_names else None
    remaining = sorted(names - {name for conflict in conflicts for name in conflict['employees']}) if conflicts else []
    entry = _entry(company, start, end, period)
    from sr_hrms.services.payroll_readiness import blockers
    issues.extend(blockers(entry, names))
    _collect(lambda: validate_monthly_payroll_dates(entry), issues)
    if end > getdate(today()):
        issues.append('This month has not ended. Attendance cannot be finalised yet.')
    attendance = frappe.get_all('Attendance', filters={'company': company, 'employee': ['in', sorted(names)],
        'attendance_date': ['between', [start, end]], 'docstatus': ['<', 2]},
        fields=['name', 'employee', 'attendance_date', 'attendance_status', 'processing_status', 'modified'], order_by='employee, attendance_date')
    totals = []
    for person in people:
        rows = [r for r in attendance if r.employee == person.name]
        counts = {}
        for row in rows:
            counts[row.attendance_status or 'Unclassified'] = counts.get(row.attendance_status or 'Unclassified', 0) + 1
        totals.append(dict(employee=person.name, employee_name=person.employee_name, counts=counts,
            days=[dict(name=r.name, date=str(r.attendance_date), status=r.attendance_status, processing=r.processing_status) for r in rows],
            records=len(rows), missing_dates=[str(start + timedelta(days=i))
                for i in range((end-start).days+1)
                if (not person.date_of_joining or start + timedelta(days=i) >= getdate(person.date_of_joining))
                and (not person.relieving_date or start + timedelta(days=i) <= getdate(person.relieving_date))
                and start + timedelta(days=i) not in {getdate(r.attendance_date) for r in rows}]))
        _collect(lambda: calculate_employee_payroll_detail(person.name, entry), issues)
    # The same close guards are checked before HR confirms; final worker checks again.
    probe = period or frappe.get_doc(dict(doctype='Attendance Period', company=company, from_date=start,
        to_date=end, employee_scope='Selected Employees', scope_employees=[dict(employee=n) for n in sorted(names)]))
    _collect(probe._validate_ready_to_close, issues)
    existing = []
    for row in frappe.get_all('Payroll Entry', filters={'company': company, 'start_date': ['<=', end],
            'end_date': ['>=', start], 'payroll_type': 'Regular'}, fields=['name', 'attendance_period', 'status']):
        if draft and row.name == draft.name:
            continue
        existing_scope = scope(g.get_doc('Payroll Entry', row.name))
        if intersects(existing_scope, names):
            existing.append(row)
    if existing:
        issues.append('Payroll already exists for this selection. Open the existing payroll instead of starting another batch: ' + ', '.join(r.name for r in existing))
    from sr_hrms.services.attendance.period_processing import processing_health
    result = dict(company=company, start=str(start), end=str(end), employees=totals, issues=list(dict.fromkeys(issues)),
        selection_conflicts=conflicts, suggested_employees=remaining, attendance_coverage=coverage, pending_employees=sorted(pending_names),
        processing=processing_health(period) if period else None,
        period=period.name if period else None, status='Closed' if not pending_names else period.status if period else 'Not started',
        processing_error=period.processing_error if period else '',
        processed_days=period.processed_days if period else 0, total_days=period.total_processing_days if period else 0,
        existing_payroll=existing)
    result['token'] = hashlib.sha256(json.dumps(dict(result=result, attendance=attendance,
        draft=draft.as_dict() if draft else None), default=str, sort_keys=True).encode()).hexdigest()
    return result


@frappe.whitelist(methods=['POST'])
def confirm_attendance(company, month, employees, token, payroll_entry=None):
    from sr_hrms.services.attendance.rules import require_company_hr_manager
    require_company_payroll_manager(company)
    require_company_hr_manager(company)
    frappe.get_doc('Company', company, for_update=True)
    current = review(company, month, employees, payroll_entry)
    if current['issues']:
        frappe.throw('\n'.join(current['issues']))
    if current['token'] != token:
        frappe.throw('Attendance or setup changed. Review the latest figures before confirming.')
    if current['status'] == 'Closed' or (current['status'] == 'Processing' and not current['processing']['retryable']):
        return current
    p = frappe.get_doc('Attendance Period', current['period']) if current['period'] else frappe.get_doc(dict(
        doctype='Attendance Period', company=company, period_name=f'Payroll {current["start"][:7]}',
        from_date=current['start'], to_date=current['end'], employee_scope='Selected Employees',
        scope_employees=[dict(employee=name) for name in current['pending_employees']])).insert()
    p.close_period()
    return dict(period=p.name, status='Processing')


@frappe.whitelist(methods=['POST'])
def calculate(company, month, employees, token, payroll_entry=None):
    require_company_payroll_manager(company)
    frappe.get_doc('Company', company, for_update=True)
    current = review(company, month, employees, payroll_entry)
    if current['issues']:
        frappe.throw('\n'.join(current['issues']))
    if current['token'] != token:
        frappe.throw('Attendance or setup changed. Review again before calculating.')
    if current['status'] != 'Closed':
        frappe.throw('Attendance is still processing. Wait for completion and review the final attendance.')
    entry = _draft(payroll_entry, company, getdate(current['start']), getdate(current['end']))
    if entry:
        entry.attendance_period = None
        entry.custom_sr_attendance_coverage = json.dumps(current['attendance_coverage'], sort_keys=True)
        entry.employee = None
        entry.department = None
        entry.save()
    else:
        entry = _entry(company, getdate(current['start']), getdate(current['end']))
        entry.custom_sr_attendance_coverage = json.dumps(current['attendance_coverage'], sort_keys=True)
        entry.insert()
    entry.calculate_salary_days()
    return _salary_review(entry.name, settle=True)


@frappe.whitelist()
def salary_review(payroll_entry):
    return _salary_review(payroll_entry, settle=False)


def _salary_review(payroll_entry, settle):
    entry = g.get_doc('Payroll Entry', payroll_entry)
    require_company_payroll_manager(entry.company)
    entry.check_permission('read')
    rows, issues = [], []
    if entry.status not in ('Calculated', 'Generated'):
        frappe.throw('Calculate salary days before reviewing salary.')
    for detail in entry.employees:
        def preview():
            saved = frappe.db.get_value('Salary Slip', {'payroll_entry':entry.name,'employee':detail.employee}, 'name')
            slip = g.get_doc('Salary Slip', saved) if saved else g.get_doc(dict(doctype='Salary Slip', employee=detail.employee, company=entry.company,
                payroll_entry=entry.name, start_date=entry.start_date, end_date=entry.end_date, payment_date=entry.payment_date))
            if not saved:
                slip.flags.readiness_preview = not settle
                calculate_salary_slip(slip)
            return dict(employee=detail.employee, employee_name=detail.employee_name, payable_days=detail.payable_days,
                gross=slip.gross_pay, deductions=slip.total_deduction, net=slip.net_pay,
                components=[dict(component=r.salary_component, amount=r.amount, type=kind)
                    for kind in ('earnings', 'deductions') for r in slip.get(kind) or []])
        row = _collect(preview, issues)
        if row:
            rows.append(row)
    result = dict(payroll_entry=entry.name, rows=rows, issues=issues, currency=entry.currency)
    result['token'] = hashlib.sha256(json.dumps(dict(result=result, modified=entry.modified), default=str, sort_keys=True).encode()).hexdigest()
    return result


@frappe.whitelist(methods=['POST'])
def generate(payroll_entry, token):
    entry = g.get_doc('Payroll Entry', payroll_entry)
    require_company_payroll_manager(entry.company)
    entry.check_permission('read')
    entry._lock_saved_action()
    if entry.status != 'Generated':
        preview = salary_review(entry.name)
        if preview['issues']:
            frappe.throw('\n'.join(preview['issues']))
        if preview['token'] != token:
            frappe.throw('Salary setup changed. Refresh the salary preview before generating slips.')
    slips = entry.generate_salary_slips()
    return dict(payroll_entry=entry.name, created=slips, status=entry.status)

"""Company-scoped payroll checks. Use the salary engine on unsaved documents."""
import re
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe.utils import flt, getdate, get_first_day, get_last_day, today

from sr_hrms.services import payroll as engine, employee_gateway as gateway
from sr_hrms.services.company_workflows import settings_for
from sr_hrms.services.schedule_exceptions import effective_day
from sr_hrms.single_company import company as site_company


def bank_errors(account, ifsc, india=True):
    errors = []
    account = re.sub(r'\s+', '', account or '')
    if not account:
        errors.append('Missing bank account')
    elif not re.fullmatch(r'[A-Za-z0-9-]+', account) or not re.search('[1-9]', account) or re.match('^[Xx]{3}', account):
        errors.append('Check bank account format')
    if india and not re.fullmatch('[A-Z]{4}0[A-Z0-9]{6}', (ifsc or '').strip().upper()):
        errors.append('Missing or invalid IFSC')
    return errors


def employment(person, start, end):
    joined = person.date_of_joining
    left = person.custom_sr_last_working_date or person.relieving_date
    states = {person.custom_sr_status, person.status}
    if 'Pending Onboarding' in states or (joined and joined > end) or (left and left < start):
        return 'Excluded'
    if 'Suspended' in states or person.custom_sr_archived:
        return 'Hold'
    if states.intersection({'Exited', 'Left', 'Inactive'}) and not left:
        return 'Hold'
    return 'Final month' if left and left <= end else 'Active'


def coverage(rows, start, end):
    cursor = start
    for item in sorted(rows, key=lambda r: r.from_date):
        if item.from_date > end or (item.to_date and item.to_date < start):
            continue
        begins = max(item.from_date, start)
        if begins != cursor:
            return 'Overlap' if begins < cursor else 'Gap'
        cursor = (item.to_date or end) + timedelta(days=1)
    return 'Gap' if cursor <= end else None


def missing_days(employee, work, start, end, marks):
    if start > end:
        return []
    schedule = gateway.get_doc('Work Schedule', work.work_schedule)
    if schedule.disabled:
        frappe.throw('Work schedule is disabled.')
    holidays = engine._holiday_dates(schedule.holiday_list, start, end)
    leave = engine._leave_map(employee, start, end)
    grid = engine._schedule_map(schedule)
    gaps = []
    for day in engine.iter_dates(start, end):
        if day in marks or day in holidays:
            continue
        working = engine._is_working_day(day, grid, work.from_date, schedule.cycle_length_weeks)
        if not effective_day(employee, day, frappe._dict(is_working_day=working)).is_working_day:
            continue
        approved = leave.get(str(day), {})
        if sum(flt(approved.get(k)) for k in ('paid', 'lwp', 'weekly_off')) < 1:
            gaps.append(str(day))
    return gaps


def simulate(employee, company, start, end):
    detail = engine.calculate_employee_payroll_detail(employee, frappe._dict(
        company=company, start_date=start, end_date=end))
    if not detail:
        frappe.throw('Employment dates do not cover this payroll.')
    slip = gateway.get_doc(dict(doctype='Salary Slip', employee=employee, company=company,
                                start_date=start, end_date=end, payment_date=end))
    engine._copy_detail_to_slip(slip, frappe._dict(detail))
    engine.calculate_salary_slip(slip)
    return slip


METRICS = ('payable_days', 'gross_pay', 'total_deduction', 'net_pay', 'employer_contribution_total',
           'pf_employee_contribution', 'pf_employer_contribution', 'tds_amount', 'total_ctc',
           'esi_employee', 'esi_employer')


def amounts(slip):
    values = {k: flt(slip.get(k), 2) for k in METRICS}
    snapshot = frappe.parse_json(slip.calculation_snapshot or '{}')
    for part in snapshot.get('structure_segments') or [snapshot]:
        for rule in part.get('rules', []):
            last = (rule.get('effective_segments') or [rule])[-1]
            code = last.get('template_code')
            if code in ('ESI_EMPLOYEE', 'ESI_EMPLOYER'):
                values[code.lower()] += flt(rule.get('amount'), 2)
    return values


def components(slip):
    return sorted((kind, line.salary_component, flt(line.amount, 2))
                  for kind in ('earnings', 'deductions') for line in slip.get(kind) or [])


def compare(expected, actual):
    return {key: flt(flt(actual.get(key)) - flt(expected.get(key)), 2)
            for key in METRICS if flt(flt(actual.get(key)) - flt(expected.get(key)), 2)}


def inspect_employee(person, start, end, through, marks, india):
    from sr_hrms.services.payroll_rules import approved_rule, validate_esi_eligibility

    emp, owner = person.name, person.company
    row = frappe._dict(employee=emp, employee_name=person.employee_name, department=person.department,
                       state=employment(person, start, end), errors=[], warnings=[], missing=[],
                       bank='Unchecked', pf='Unchecked', esi='Unchecked', expected=None, dates_checked=False)
    if row.state == 'Excluded':
        return row
    fail, warn = row.errors.append, row.warnings.append
    if row.state == 'Hold':
        fail('Suspended employee on hold' if 'Suspended' in (person.status, person.custom_sr_status)
             else 'Review employment status before including this employee')
    if row.state == 'Final month':
        warn('Verify last working date and final-month pay')
    if not person.date_of_joining:
        fail('Missing joining date')
    if person.relieving_date != person.custom_sr_last_working_date:
        fail('Reconcile relieving date and last working date')
    left = max(start, person.date_of_joining or start)
    right = min(end, person.custom_sr_last_working_date or person.relieving_date or end)
    if left > right:
        fail('Invalid employment dates')
        return row

    def check(fn, *args):
        before = len(frappe.local.message_log or [])
        try:
            return fn(*args)
        except (frappe.ValidationError, frappe.DoesNotExistError) as exc:
            fail(str(exc))
            if frappe.local.message_log:
                del frappe.local.message_log[before:]

    base = dict(company=owner, employee=emp, from_date=['<=', right])
    salaries = frappe.get_all('Salary Structure Assignment',
        filters=dict(base, status=['in', ['Active', 'Approved']]),
        fields=['from_date', 'to_date', 'salary_structure', 'custom_sr_archived'])
    problem = coverage(salaries, left, right)
    if problem:
        fail(problem + ' in salary assignment coverage')
    works = frappe.get_all('Work Schedule Assignment', filters=dict(base, status='Active'),
        fields=['from_date', 'to_date', 'work_schedule', 'custom_sr_archived'])
    works = [w for w in works if not w.to_date or w.to_date >= left]
    if len(works) != 1 or coverage(works, left, right) or works[0].custom_sr_archived:
        fail('One active work schedule must cover the employment period')
    else:
        gaps = check(missing_days, emp, works[0], left, min(right, through), marks)
        row.dates_checked = gaps is not None and left <= through
        row.missing = gaps or []
        if row.missing:
            fail(f'{len(row.missing)} working day(s) without attendance')
    if any(count > 1 for day, count in marks.items() if left <= day <= right):
        fail('Duplicate attendance dates')

    profile = check(engine.get_active_payroll_profile, emp, owner, left, right)
    mode = person.custom_sr_payment_mode or person.salary_mode
    if profile:
        payment, archived = frappe.db.get_value('Employee Payroll Profile', profile.name, ['payment_mode', 'custom_sr_archived'])
        if archived:
            fail('Payroll profile is archived')
        mode = payment or mode
        row.pf = 'Enabled' if profile.pf_applicable else 'Off'
        row.esi = 'Enabled' if profile.esi_applicable else 'Off'
    bank_issues = []
    if mode in ('Bank Transfer', 'Bank'):
        doc = frappe.get_doc('Employee', emp)
        account = doc.get_password('custom_sr_bank_account_number', raise_exception=False) or doc.get('bank_ac_no')
        bank_issues = bank_errors(account, doc.get('custom_sr_ifsc') or doc.get('ifsc_code'), india)
        row.bank = 'Check' if bank_issues else 'Valid format'
    elif mode:
        row.bank = mode
    else:
        warn('Confirm payment mode')

    for item in salaries:
        if item.to_date and item.to_date < left:
            continue
        structure = check(gateway.get_doc, 'Salary Structure', item.salary_structure)
        if not structure:
            continue
        if (item.custom_sr_archived or structure.company != owner or not structure.custom_sr_is_active
                or structure.custom_sr_archived or structure.is_active == 'No'):
            fail('Salary structure or assignment inactive, archived or outside company')
            continue
        esi = set()
        for line in list(structure.earnings) + list(structure.deductions):
            if line.rule_mode == 'Approved Payroll Rule':
                rule = check(approved_rule, owner, line.salary_component, min(right, item.to_date or right))
                if rule and rule.template_code in ('ESI_EMPLOYEE', 'ESI_EMPLOYER'):
                    esi.add(rule.template_code)
                    check(validate_esi_eligibility, rule)
        if profile and profile.esi_applicable and len(esi) != 2:
            fail('ESIC enabled without both approved contribution rules')
        if profile and not profile.esi_applicable and esi:
            warn('ESIC rules present but profile is off. Confirm eligibility')
    if not row.errors and left <= through:
        slip = check(simulate, emp, owner, start, end)
        if slip:
            row.expected = amounts(slip)
            row.lines = components(slip)
            if slip.pf_employee_contribution or slip.pf_employer_contribution:
                row.pf = 'Calculated'
                if not person.custom_sr_uan_masked:
                    warn('Verify missing UAN')
            elif profile.pf_applicable and slip.gross_pay > 0:
                warn('PF enabled with zero contribution. Verify rule or exemption')
            if profile.esi_applicable:
                employee, employer = row.expected['esi_employee'], row.expected['esi_employer']
                row.esi = 'Calculated' if employee or employer else 'Zero'
                if row.esi == 'Zero':
                    warn('ESIC is enabled with zero contribution. Check eligibility and wages')
                elif bool(employee) != bool(employer):
                    warn('Verify one-sided ESIC contribution')
                if not person.custom_sr_esic_ip_number_masked:
                    warn('Verify missing ESIC number')
            if slip.net_pay < 0:
                warn('Review negative net pay')
    if left > through:
        warn('No completed employment dates in this month')
    row.errors = list(dict.fromkeys(row.errors + bank_issues))
    row.warnings = list(dict.fromkeys(row.warnings))
    return row


def inspect_month(owner, start, end, names=None):
    filters = {'company': owner}
    if names is not None:
        filters['name'] = ['in', sorted(names)]
    people = frappe.get_all('Employee', filters=filters, order_by='employee_name, name',
        fields='name employee_name department company date_of_joining relieving_date custom_sr_last_working_date status custom_sr_status custom_sr_archived custom_sr_payment_mode salary_mode custom_sr_uan_masked custom_sr_esic_ip_number_masked'.split())
    if names is not None and set(names) != {p.name for p in people}:
        frappe.throw('Invalid payroll selection.', frappe.PermissionError)
    through = min(end, getdate(today()) - timedelta(days=1))
    from sr_hrms.services.payroll_coverage import discover
    closed = discover(owner, start, end, {p.name for p in people})
    marks, pending = defaultdict(Counter), defaultdict(set)
    for a in frappe.get_all('Attendance', filters={'company': owner, 'attendance_date': ['between', [start, end]],
            'docstatus': ['<', 2], 'custom_sr_archived': 0}, fields=['employee', 'attendance_date', 'attendance_status', 'processing_status']):
        if a.processing_status in ('Draft', 'Exception'):
            pending[a.employee].add('Attendance in draft or exception')
        if a.attendance_status:
            marks[a.employee][a.attendance_date] += 1
    for doctype in ('Attendance Request', 'Leave Application', 'Attendance Regularization',
                    'Attendance Permission Request', 'Early Departure Request', 'Overtime Approval', 'Short Leave Request'):
        query = dict(company=owner, status='Pending Approval')
        if doctype in ('Attendance Request', 'Leave Application'):
            query.update(from_date=['<=', end], to_date=['>=', start])
        else:
            query.update(attendance_date=['between', [start, end]])
        if doctype == 'Attendance Regularization':
            query.update(status=['in', ['Pending Approval', 'Approved']])
        for emp in frappe.get_all(doctype, filters=query, pluck='employee'):
            pending[emp].add('Resolve ' + doctype)
    india = frappe.db.get_value('Company', owner, 'country') == 'India'
    rows = []
    for p in people:
        row = inspect_employee(p, start, end, through, marks[p.name], india)
        row.closed = p.name in closed
        if row.state != 'Excluded':
            row.errors.extend(sorted(pending[p.name]))
        rows.append(row)
    return rows


def reconcile(rows, owner, start, end, entry=None):
    filters = dict(company=owner, start_date=start, end_date=end, docstatus=['<', 2],
                   status=['!=', 'Cancelled'])
    if entry:
        filters['payroll_entry'] = entry.name
    slips = defaultdict(list)
    for slip in frappe.get_all('Salary Slip', filters=filters,
            fields=['name', 'employee', 'status', 'payroll_entry', 'net_pay', 'gross_pay', 'total_deduction']):
        slips[slip.employee].append(slip)
    problems = []
    expected = set()
    entries = [entry] if entry else [gateway.get_doc('Payroll Entry', n) for n in frappe.get_all(
        'Payroll Entry', filters=dict(company=owner, start_date=start, end_date=end, payroll_type='Regular',
            docstatus=['<', 2], status=['not in', ['Reversed', 'Cancelled', 'Draft', 'Calculated']]), pluck='name')]
    for saved in entries:
        members = {x.employee for x in saved.employees}
        expected.update(members)
        actual = [s for group in slips.values() for s in group if s.payroll_entry == saved.name]
        if len(actual) != len(saved.employees) or {s.employee for s in actual} != members:
            problems.append(f'{saved.name} • Employee list differs from slips')
        for key, field in [('gross_pay', 'total_gross_pay'), ('total_deduction', 'total_deductions'), ('net_pay', 'total_net_pay')]:
            if flt(sum(flt(s.get(key)) for s in actual) - flt(saved.get(field)), 2):
                problems.append(f'{saved.name} • Check {field.replace("_", " ")}')
    if set(slips) - {r.employee for r in rows}:
        problems.append('Unmatched salary slips outside the employee list')
    for row in rows:
        lines = row.pop('lines', None)
        group = slips[row.employee]
        row.actual = None
        row.differences = {}
        row.match = 'No slip'
        if len(group) > 1:
            row.errors.append('Multiple salary slips for one month')
            row.match = 'Duplicate'
        elif group:
            actual = group[0]
            row.slip = actual.name
            saved = gateway.get_doc('Salary Slip', actual.name)
            try:
                row.actual = amounts(saved)
            except (ValueError, AttributeError, TypeError):
                row.errors.append('Invalid saved salary snapshot')
                row.match = 'Unchecked'
                row.result = 'Blocked'
                continue
            row.match = 'Unchecked'
            if row.state == 'Excluded':
                row.errors.append('Slip for excluded employee')
            if row.expected:
                row.differences = compare(row.expected, row.actual)
                if lines != components(saved):
                    row.differences['components'] = True
                    row.errors.append('Earning or deduction lines differ')
                row.match = 'Variance' if row.differences else 'Matched'
                if row.differences:
                    row.errors.append('Saved slip differs from current payroll calculation')
        elif row.employee in expected:
            row.errors.append('Missing salary slip in generated payroll')
            row.match = 'Missing'
        row.result = ('Blocked' if row.errors else 'Excluded' if row.state == 'Excluded'
                      else 'Review' if row.warnings else 'Clear')
    return problems


def strict(owner):
    config = settings_for(owner)
    return bool(config and config.get('payroll_checks'))


def blockers(entry, names, verify=False):
    if not strict(entry.company):
        return []
    start, end = getdate(entry.start_date), getdate(entry.end_date)
    rows = inspect_month(entry.company, start, end, names)
    issues = reconcile(rows, entry.company, start, end, entry) if verify else []
    for row in rows:
        if row.state == 'Excluded':
            row.errors.append('Employee is outside payroll scope')
        issues.extend(f'{row.employee} • {issue}' for issue in row.errors)
    return issues


def enforce(entry, verify=False):
    issues = blockers(entry, {r.employee for r in entry.employees}, verify)
    if issues:
        frappe.throw('\n'.join(issues), title='Payroll readiness')


@frappe.whitelist()
def dashboard(month):
    owner = site_company()
    if not owner:
        frappe.throw('Configure the HRMS company first.')
    engine.require_company_payroll_manager(owner)
    if not isinstance(month, str) or not re.fullmatch(r'(?:19|20)[0-9]{2}-(?:0[1-9]|1[0-2])', month):
        frappe.throw('Choose a valid payroll month.')
    start = get_first_day(month + '-01')
    end = get_last_day(start)
    rows = inspect_month(owner, start, end)
    issues = reconcile(rows, owner, start, end)
    return dict(company=owner, month=month, currency=frappe.db.get_value('Company', owner, 'default_currency'),
                strict=strict(owner), complete=end < getdate(today()), through=min(end, getdate(today()) - timedelta(days=1)),
                rows=rows, issues=issues)

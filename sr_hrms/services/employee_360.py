"""HR employee overview. All lookups are scoped by employee and site company."""
import math
import re
from datetime import date
from collections import Counter

import frappe
from frappe.utils import get_first_day, get_last_day, getdate, today

from sr_hrms.services.assets import require_hr
from sr_hrms.services.employee_file import get_file, record_url
from sr_hrms.single_company import company

WORK = 'Work Schedule Assignment'
POLICY = 'Leave Policy Assignment'
ALLOCATION = 'Leave Allocation'
SALARY = 'Salary Structure Assignment'
PAYROLL = 'Employee Payroll Profile'
MASTERS = {WORK: ('Work Schedule', 'work_schedule', 'schedule_name'),
           POLICY: ('Leave Policy', 'leave_policy', 'policy_name'),
           ALLOCATION: ('Leave Type', 'leave_type', 'leave_type_name'),
           SALARY: ('Salary Structure', 'salary_structure', 'structure_name')}


def _rows(person, doctype, fields, **filters):
    if not frappe.has_permission(doctype, 'read'):
        return None
    if frappe.get_meta(doctype).has_field('custom_sr_archived'):
        filters['custom_sr_archived'] = 0
    matches = frappe.get_list(doctype, filters=dict(filters, employee=person.name,
        company=person.company, docstatus=['<', 2]), fields=['name', *fields.split()],
        order_by='modified desc', limit_page_length=0)
    for row in matches:
        row.url = record_url(doctype, row.name)
    return matches


def effective(rows, day, start='from_date', end='to_date'):
    if rows is None:
        return None
    return [r for r in rows if r.get(start) and getdate(r[start]) <= day
            and (not r.get(end) or getdate(r[end]) >= day)]


@frappe.whitelist()
def profile(employee, month):
    require_hr()
    if not isinstance(employee, str) or not employee.strip() or len(employee) > 140:
        frappe.throw('Select an employee.')
    if not isinstance(month, str) or not re.fullmatch(r'(19|20)[0-9]{2}-(0[1-9]|1[0-2])', month):
        frappe.throw('Select a valid month.')
    if not frappe.get_list('Employee', filters={'name': employee, 'company': company()}, pluck='name'):
        frappe.throw('Employee access denied.', frappe.PermissionError)
    person = frappe.get_doc('Employee', employee)
    person.check_permission('read')
    person.apply_fieldlevel_read_permissions()
    archive = get_file(employee)
    details = archive['employee']
    for field in ('department', 'designation', 'branch', 'reports_to', 'employment_type', 'company_email', 'cell_number'):
        details[field] = person.get(field)
    start = get_first_day(month + '-01')
    end = get_last_day(start)
    day = min(end, max(start, getdate(today())))
    if person.date_of_joining and person.date_of_joining <= end:
        day = max(day, getdate(person.date_of_joining))
    if person.relieving_date and person.relieving_date >= start:
        day = min(day, getdate(person.relieving_date))
    period = ['between', [start, end]]
    marks = _rows(person, 'Attendance', 'attendance_date attendance_status processing_status source working_hours',
                  attendance_date=period)
    if marks is not None:
        marks.sort(key=lambda x: x.attendance_date)
    totals = Counter(x.attendance_status or 'Unknown' for x in marks or [])
    leaves = _rows(person, 'Leave Application', 'leave_type from_date to_date status total_leave_days',
                   from_date=['<=', end], to_date=['>=', start])
    balances = effective(_rows(person, 'Leave Allocation',
        'leave_type from_date to_date balance_leaves used_leaves', status='Active'), day)
    for row in (balances or []) + (leaves or []):
        row.leave_type_label = frappe.get_cached_value('Leave Type', row.leave_type, 'leave_type_name') or row.leave_type
    work = effective(_rows(person, 'Work Schedule Assignment',
        'work_schedule from_date to_date', status='Active'), day)
    policy = effective(_rows(person, 'Leave Policy Assignment',
        'leave_policy from_date to_date', status='Active'), day)
    salary = effective(_rows(person, 'Salary Structure Assignment',
        'salary_structure salary_basis monthly_gross annual_ctc from_date to_date currency',
        status=['in', ['Active', 'Approved']]), day)
    payroll = effective(_rows(person, 'Employee Payroll Profile',
        'effective_from effective_to payment_mode pf_applicable esi_applicable tds_applicable',
        status='Active'), day, 'effective_from', 'effective_to')
    slips = _rows(person, 'Salary Slip', 'start_date end_date gross_pay total_deduction net_pay currency status',
                  start_date=['<=', end], end_date=['>=', start], status=['!=', 'Cancelled'])
    documents = [dict(kind=x.document_type, status=x.verification_status, expires=x.expiry_date,
                      attached=bool(x.document_file)) for x in person.get('custom_sr_employee_documents') or []]
    checks = []
    in_scope = (not person.date_of_joining or person.date_of_joining <= end) and (
        not person.relieving_date or person.relieving_date >= start)
    for title, rows, dt in [('Work schedule', work, 'Work Schedule Assignment'),
            ('Leave policy', policy, 'Leave Policy Assignment'), ('Leave allocation', balances, 'Leave Allocation'),
            ('Salary assignment', salary, 'Salary Structure Assignment'), ('Payroll profile', payroll, 'Employee Payroll Profile')]:
        if rows is None or not in_scope:
            continue
        state = 'Missing' if not rows else 'Review' if len(rows) > 1 and dt != ALLOCATION else 'Set'
        if dt == ALLOCATION:
            state = _allocation_state(person, day, policy, balances)
            if state == 'Missing':
                rows = []  # A second eligible leave type still needs an allocation.
        checks.append(dict(label=title, state=state, doctype=dt, url=rows[0].url if len(rows)==1 else None,
            can_assign=state == 'Missing' and details['status'] in ('Active', 'On Leave') and
            person.has_permission('write') and frappe.has_permission(dt, 'create')))
    return dict(employee=details, records=archive['records'], documents=documents, checks=checks,
                as_of=day, in_scope=in_scope, attendance=marks, counts=totals, leaves=leaves,
                balances=balances, work=work, policy=policy, salary=salary, payroll=payroll, slips=slips)


def _editor(employee, kind, lock=False):
    from sr_hrms.services.attendance.rules import require_company_hr_manager
    from sr_hrms.services.payroll import require_company_payroll_manager

    require_hr()
    if not isinstance(employee, str) or not employee or kind not in (*MASTERS, PAYROLL):
        frappe.throw('Invalid assignment.')
    owner = company()
    require_company_hr_manager(owner)
    if kind in (SALARY, PAYROLL):
        require_company_payroll_manager(owner)
    if not frappe.has_permission(kind, 'create') or not frappe.has_permission(kind, 'read'):
        frappe.throw('Assignment access required.', frappe.PermissionError)
    if lock:
        frappe.get_doc('Company', owner, for_update=True)
    person = frappe.get_doc('Employee', employee, for_update=lock)
    if person.company != owner:
        frappe.throw('Employee access denied.', frappe.PermissionError)
    person.check_permission('read')
    person.check_permission('write')
    if person.custom_sr_archived or (person.custom_sr_status or person.status) not in ('Active', 'On Leave'):
        frappe.throw('Only active employees can use quick assignment.')
    return person


def _policy(person, day):
    rows = effective(_rows(person, POLICY, 'from_date to_date leave_policy', status='Active'), day)
    if not rows or len(rows) != 1:
        frappe.throw('Assign one active leave policy for this date first.')
    policy = frappe.get_doc('Leave Policy', rows[0].leave_policy)
    policy.check_permission('read')
    if policy.company != person.company or policy.disabled or policy.docstatus != 1:
        frappe.throw('Choose an active leave policy.')
    return policy, rows[0]


def _allocation_state(person, day, policy, balances):
    if not policy or len(policy) != 1 or not frappe.has_permission('Leave Policy', 'read'):
        return 'Set' if balances else 'Review'
    master = frappe.get_doc('Leave Policy', policy[0].leave_policy)
    if (master.company != person.company or master.disabled or master.docstatus != 1
            or not master.has_permission('read') or not frappe.has_permission('Leave Type', 'read')):
        return 'Review'
    if _leave_options(master, person, day, balances):
        return 'Missing'
    return 'Set' if balances else 'No manual allocation due'


def _leave_options(policy, person, day, allocated=None):
    if allocated is None:
        allocated = effective(_rows(person, ALLOCATION, 'from_date to_date leave_type', status='Active'), day)
    existing = {a.leave_type for a in allocated or []}
    types = [d.leave_type for d in policy.leave_policy_details if d.leave_type not in existing
             and not (policy.enable_monthly_accrual and d.monthly_earned_leave)]
    if not types or not frappe.has_permission('Leave Type', 'read'):
        return []
    return frappe.get_list('Leave Type', filters=dict(company=person.company, name=['in', types],
        disabled=0, is_leave_without_pay=0), pluck='name', limit_page_length=0)


@frappe.whitelist()
def choices(employee, kind, day):
    person = _editor(employee, kind)
    if kind == PAYROLL:
        return []
    master, field, label = MASTERS[kind]
    query = {'company': person.company, 'docstatus': ['<', 2]}
    if frappe.get_meta(master).has_field('custom_sr_archived'):
        query['custom_sr_archived'] = 0
    if kind == SALARY:
        query.update(is_active='Yes', custom_sr_is_active=1, docstatus=1)
    else:
        query.update(disabled=0)
    if kind == POLICY:
        query['docstatus'] = 1
    if kind == ALLOCATION:
        policy, _ = _policy(person, getdate(day))
        options = _leave_options(policy, person, getdate(day))
        if not options:
            return []
        query.update(name=['in', options])
    rows = frappe.get_list(master, filters=query, fields=['name', label], order_by=label+' asc', limit_page_length=0)
    return [dict(value=r.name, label=r.get(label) or r.name) for r in rows]


def _number(value, label, positive=False):
    try:
        n = float(value)
    except (ValueError, TypeError):
        frappe.throw('Enter a valid ' + label + '.')
    if not math.isfinite(n) or n < 0 or (positive and not n):
        frappe.throw('Enter a valid ' + label + '.')
    return n


def _payment(values):
    mode = values.get('payment_mode')
    if mode not in ('Bank Transfer', 'Cheque', 'Cash'):
        frappe.throw('Choose a payment mode.')
    pf = values.get('pf_method')
    if pf not in ('Off', 'Percentage', 'Fixed Amount'):
        frappe.throw('Choose a PF method.')
    rate = _number(values.get('pf_amount'), 'PF value', True) if pf != 'Off' else 0
    if pf == 'Percentage' and rate > 100:
        frappe.throw('PF percentage cannot exceed 100.')
    limit = _number(values.get('pf_limit') or 0, 'PF wage limit') if pf == 'Percentage' else 0
    tax = _number(values.get('tds') or 0, 'monthly TDS')
    return dict(payment_mode=mode, pf_applicable=int(pf != 'Off'),
        pf_calculation_method='Fixed Amount' if pf == 'Fixed Amount' else 'Percentage',
        pf_percent=rate if pf == 'Percentage' else 0, pf_fixed_amount=rate if pf == 'Fixed Amount' else 0,
        pf_wage_limit_applicable=int(limit > 0), pf_wage_limit=limit, tds_applicable=int(tax > 0),
        tds_monthly_amount=tax, esi_applicable=int(str(values.get('esi')) == '1'))


@frappe.whitelist(methods=['POST'])
def assign(employee, kind, day, values):
    from sr_hrms.services import employee_gateway
    from sr_hrms.services.attendance.rules import ensure_period_is_open
    from sr_hrms.services.employee_work_assignment import _check_history
    from sr_hrms.services.hr_policy import policy_for
    from sr_hrms.services.leave_settlement import assert_month_open

    person = _editor(employee, kind, lock=True)
    values = frappe.parse_json(values)
    if not isinstance(values, dict) or not values.get('start') or not day:
        frappe.throw('Choose an effective date.')
    start = getdate(values['start'])
    end = getdate(values['end']) if values.get('end') else None
    if not start <= getdate(day) <= (end or date.max):
        frappe.throw('Dates must cover the selected profile date.')
    if person.date_of_joining and start < person.date_of_joining:
        frappe.throw('Start cannot precede joining.')
    if person.relieving_date and (not end or end > person.relieving_date):
        frappe.throw('Use an end date within employment.')
    ensure_period_is_open(person.company, start, end or date.max, employee=employee)
    scope = dict(employee=employee, company=person.company)
    if frappe.db.exists('Salary Slip', dict(scope, docstatus=['<', 2], status=['!=','Cancelled'],
            start_date=['<=', end or date.max], end_date=['>=', start])):
        frappe.throw('Salary slips exist in this period. Review payroll first.')
    first, last = ('effective_from', 'effective_to') if kind == PAYROLL else ('from_date', 'to_date')
    if kind == ALLOCATION:
        if not isinstance(values.get('master'), str) or not values['master']:
            frappe.throw('Select a leave type.')
        scope['leave_type'] = values['master']
    existing = frappe.db.get_values(kind, filters=dict(scope, status=['in', ['Active','Approved']],
        docstatus=['<', 2], **{first: ['<=', end or date.max]}), fieldname=[last], as_dict=True, for_update=True)
    if any(not r[last] or r[last] >= start for r in existing):
        frappe.throw('Assignment already exists for these dates. Refresh and review.')
    doc = dict(doctype=kind, status='Active', **scope, **{first:start, last:end})
    if kind != PAYROLL:
        selected = values.get('master')
        if not selected or selected not in [v['value'] for v in choices(employee, kind, day)]:
            frappe.throw('Choose an available record for this company.')
        doc[MASTERS[kind][1]] = selected
    if kind in (WORK, POLICY):
        _check_history(employee, person.company, start, end)
        if kind == POLICY:
            policy = policy_for(person.company, start, employee)
            if policy and policy.leave_policy != selected:
                frappe.throw('Use the leave policy from the effective HR policy.')
    elif kind == ALLOCATION:
        policy, link = _policy(person, start)
        if not end or (link.to_date and end > link.to_date):
            frappe.throw('Select an end date within the leave policy assignment.')
        assert_month_open(employee, selected, start, end)
        amount = _number(values.get('days'), 'leave balance', True)
        rule = next(r for r in policy.leave_policy_details if r.leave_type == selected)
        if rule.annual_allocation and amount > rule.annual_allocation:
            frappe.throw('Leave exceeds the policy entitlement.')
        if policy.enable_monthly_accrual and rule.monthly_earned_leave:
            frappe.throw('Use monthly accrual for this leave type to avoid duplicate credits.')
        doc.update(leave_policy=policy.name, leave_policy_assignment=link.name, allocated_leaves=amount)
    elif kind == SALARY:
        basis = values.get('basis')
        if basis not in ('Monthly Gross', 'Annual CTC'):
            frappe.throw('Select salary basis.')
        amount = _number(values.get('amount'), 'salary amount', True)
        doc.update(salary_basis=basis, manage_payroll_profile=0,
                   pf_cost_mode='Use existing setup', esi_cost_mode='Use existing setup',
                   change_reason='Initial assignment from Employee 360')
        doc['annual_ctc' if basis == 'Annual CTC' else 'monthly_gross'] = amount
    else:
        doc.update(_payment(values))
    saved = employee_gateway.get_doc(doc).insert()
    return dict(name=saved.name, url=record_url(kind, saved.name))

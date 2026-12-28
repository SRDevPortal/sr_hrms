"""HR review evidence, calendars and correction previews for the payroll workspace."""
from datetime import timedelta

import frappe
from frappe.utils import getdate, today, flt
from sr_hrms.services import payroll_center as pc
from sr_hrms.services import payroll_readiness as checks
from sr_hrms.services.attendance.rules import require_company_hr_manager, ensure_period_is_open
from sr_hrms.services.attendance.automation import financial_lock

EVENT = 'Payroll Review Event'


def enrich(owner, start, rows, marks, alerts, config):
    profiles = {p.name: p for p in frappe.get_all('Employee', filters={'company':owner},
        fields=['name','branch','designation','date_of_joining','relieving_date','custom_sr_last_working_date'])}
    history = {}
    if frappe.db.exists('DocType', EVENT):
        for evt in frappe.get_all(EVENT, filters={'company':owner,'month':str(start)[:7]},
                fields=['employee','kind','snapshot','owner','creation'], order_by='creation asc'):
            history[evt.employee,evt.kind,evt.snapshot] = evt
    for row in rows:
        p = profiles[row.employee]
        row.branch, row.designation = p.branch, p.designation
        row.required = []
        row.proofs = {}
        row.confirmed = []
        if row.state == 'Excluded':
            continue
        relevant = [m for m in marks[row.employee] if m.attendance_date <= getdate(today())]
        dates = sorted(str(m.attendance_date) for m in relevant
                       if m.source=='Automatic' and m.attendance_status=='Absent')
        row.mass_days = sorted(set(dates).intersection(alerts))
        row.auto_dates = dates
        def reviewed(kind, values):
            version = pc.digest([owner,row.employee,start,kind,values])
            proof = history.get((row.employee,kind,version))
            if proof:
                row.confirmed.append(dict(kind=kind, by=proof.owner, at=proof.creation))
                return True
            row.proofs[kind] = version
            if config.get('guided_confirmation'):
                row.required.append(kind)
            return False
        if dates and not reviewed('Attendance', [
                [(m.name, m.modified, m.attendance_date, m.attendance_status, m.source)
                 for m in relevant if str(m.attendance_date) in dates], row.mass_days]):
            row.warnings.append(f'Confirm {len(dates)} automatic absence(s)')
        if row.comparison.get('review') and not reviewed('Salary', [
                row.comparison, row.expected, row.projected, row.breakdown,
                [(m.name, m.modified) for m in relevant]]):
            row.warnings.append('Confirm salary change from last month')
        row.result = 'Blocked' if row.errors else 'Review' if row.warnings else 'Ready'


def _people(owner, names):
    names = frappe.parse_json(names)
    if (not isinstance(names,list) or not names or len(names)>200 or
            any(not isinstance(n,str) or not n for n in names) or len(names)!=len(set(names))):
        frappe.throw('Choose between 1 and 200 distinct employees.')
    found = frappe.get_all('Employee',filters={'company':owner,'name':['in',names]},pluck='name')
    if set(found)!=set(names):
        frappe.throw('Employee outside company.',frappe.PermissionError)
    return sorted(names)


@frappe.whitelist(methods=['POST'])
def confirm(month, kind, versions, reason, checked=0):
    owner = pc.company()
    if kind not in ('Attendance','Salary'):
        frappe.throw('Choose attendance or salary.')
    if kind == 'Attendance':
        require_company_hr_manager(owner)
    pc._reason(reason)
    versions = frappe.parse_json(versions)
    if not isinstance(versions,dict):
        frappe.throw('Refresh employee selection.')
    ids = _people(owner,list(versions))
    start,end = pc.dates(month)
    frappe.get_doc('Company',owner,for_update=True)
    rows = checks.inspect_month(owner,start,end,ids)
    pc._describe(owner,start,end,rows,pc.rules(owner))
    for row in rows:
        proof = row.proofs.get(kind)
        if not proof or proof != versions[row.employee]:
            frappe.throw('The review changed. Refresh before confirming.')
        if kind == 'Attendance' and row.mass_days and checked not in (1,'1'):
            frappe.throw('Check holidays and device sync for the flagged dates first.')
    for row in rows:
        frappe.get_doc(dict(doctype=EVENT, company=owner, employee=row.employee,
            month=month,kind=kind,snapshot=row.proofs[kind],reason=reason.strip())).insert(ignore_permissions=True)
    return len(rows)


def _access(owner):
    require_company_hr_manager(owner)
    if not checks.center_config(owner).get('inline_corrections'):
        frappe.throw('Payroll attendance corrections are disabled for this company.',frappe.PermissionError)


@frappe.whitelist()
def calendar(month, employee):
    from sr_hrms.api import manual_attendance as manual
    from sr_hrms.services.attendance.period_scope import employees
    owner = pc.company()
    _people(owner,[employee])
    require_company_hr_manager(owner)
    start,end = pc.dates(month)
    p = frappe.get_doc('Employee',employee)
    p.check_permission('read')
    marks = {m.attendance_date:m for m in pc.attendance(owner,start,end) if m.employee==employee}
    archived = set(frappe.get_all('Attendance', filters=dict(company=owner, employee=employee,
        attendance_date=['between',[start,end]],custom_sr_archived=1),pluck='attendance_date'))
    closed = []
    for name in frappe.get_all('Attendance Period',filters=dict(company=owner,status=['in',['Closed','Processing']],
            from_date=['<=',end],to_date=['>=',start]),pluck='name'):
        period = frappe.get_doc('Attendance Period',name)
        scope = employees(period)
        if scope is None or employee in scope:
            closed.append((getdate(period.from_date),getdate(period.to_date)))
    days = []
    last = p.custom_sr_last_working_date or p.relieving_date
    day = start
    while day <= end:
        mark = marks.get(day) or frappe._dict()
        status = mark.attendance_status or 'Missing'
        blocked = None
        if day > getdate(today()):
            blocked = status = 'Upcoming'
        elif not p.date_of_joining or day < getdate(p.date_of_joining) or (last and day > getdate(last)):
            blocked = status = 'Outside employment'
        elif not mark and day in archived:
            blocked = 'Archived record · contact HR admin'
        elif mark.processing_status=='Locked' or any(a<=day<=b for a,b in closed):
            blocked = 'Locked'
        if not mark and not blocked:
            try:
                _, schedule, pattern, shift, blocked = manual.context(employee,owner,day)
                if schedule and manual._is_holiday(schedule.holiday_list,day):
                    status='Holiday'
                elif pattern and not pattern.is_working_day:
                    status='Weekly Off'
            except frappe.ValidationError as exc:
                blocked = str(exc)
        days.append(dict(date=str(day),status=status,blocked=blocked,source=mark.source,
            first=mark.manual_in_time or mark.in_time or mark.first_checkin,
            last=mark.manual_out_time or mark.out_time or mark.last_checkout,
            modified=str(mark.modified) if mark.modified else None))
        day += timedelta(days=1)
    return dict(days=days,editable=bool(checks.center_config(owner).get('inline_corrections')))


@frappe.whitelist(methods=['POST'])
def correct(month, changes, reason, token=None, checked=0):
    from sr_hrms.api import manual_attendance as manual, absence
    owner = pc.company()
    _access(owner)
    start,end = pc.dates(month)
    pc._reason(reason)
    changes = frappe.parse_json(changes)
    if not isinstance(changes,list) or not 1<=len(changes)<=200 or any(not isinstance(x,dict) for x in changes):
        frappe.throw('Choose up to 200 attendance entries.')
    if any(not isinstance(x.get('employee'),str) for x in changes):
        frappe.throw('Choose employees.')
    ids = _people(owner,sorted({x['employee'] for x in changes}))
    frappe.get_doc('Company',owner,for_update=True)
    for name in ids:
        frappe.get_doc('Employee',name,for_update=True).check_permission('read')
    seen, previews, prepared = set(), [], []
    if any(x.get('status')=='Leave' for x in changes):
        options = absence.options()
        categories = {r['name'] for r in options['categories'] if r['behavior']=='Leave'}
        types = {r['name'] for r in options['leave_types']}
    for item in changes:
        emp = item['employee']
        stamp = item.get('date')
        if not isinstance(stamp,str) or not stamp.startswith(month+'-') or len(stamp)!=10 or str(getdate(stamp))!=stamp:
            frappe.throw('Invalid attendance date.')
        day=getdate(stamp)
        if (emp,day) in seen or not start<=day<=min(end,getdate(today())):
            frappe.throw('Select distinct dates within the elapsed month.')
        seen.add((emp,day))
        person = frappe.get_doc('Employee',emp)
        last = person.custom_sr_last_working_date or person.relieving_date
        if not person.date_of_joining or day<getdate(person.date_of_joining) or (last and day>getdate(last)):
            frappe.throw('Date outside employment.')
        ensure_period_is_open(owner,day,employee=emp)
        financial_lock(emp,day)
        if frappe.db.exists('Attendance',dict(employee=emp,attendance_date=day,company=owner,custom_sr_archived=1)):
            frappe.throw('An archived attendance record exists. Contact the HR administrator.')
        existing = frappe.db.get_value('Attendance',dict(employee=emp,attendance_date=day,company=owner,docstatus=['<',2]),
                     ['name','modified','processing_status','attendance_status','source'],as_dict=True,for_update=True)
        if existing and existing.processing_status=='Locked':
            frappe.throw('Attendance is locked.')
        modified = str(existing.modified) if existing else None
        if 'modified' in item and item['modified']!=modified:
            frappe.throw('Attendance changed. Reopen the calendar.')
        status = item.get('status')
        if status=='Absent':
            if existing and existing.source=='Automatic' and existing.attendance_status=='Absent':
                frappe.throw('Use the absence review to confirm automatic absences.')

        if status=='Leave':
            if item.get('leave_type') not in types or item.get('category') not in categories:
                frappe.throw('Choose a leave category and type.')
            previews.append(dict(employee=emp,date=stamp,old=existing.attendance_status if existing else 'Missing',
                                 new='Leave request',modified=modified))
            prepared.append((item,None,None))
            continue
        if status not in ('Present','Absent','Half Day','Calculate from times'):
            frappe.throw('Choose a supported attendance action.')
        change = dict(employee=emp,status=status,modified=modified,reason=reason,
                      break_minutes=item.get('break_minutes') or 0)
        if item.get('first') or item.get('last'):
            from sr_hrms.api.range_attendance import _change
            times = _change(dict(status='Present',manual_in=item.get('first'),manual_out=item.get('last'),
                            overnight=item.get('overnight'),break_minutes=change['break_minutes']),day,emp,reason)
            change.update(manual_in=times['manual_in'], manual_out=times['manual_out'])
        result=manual.review_changes(stamp,[change])
        if result['errors']:
            frappe.throw(result['errors'][0]['message'])
        view=result['preview'][0]
        previews.append(dict(employee=emp,date=stamp,old=view['old']['status'],new=view['new']['status'],
                             modified=modified,quote=result['quote']))
        prepared.append((item,change,result['quote']))
    signature=pc.digest([owner,frappe.session.user,changes,reason,previews])
    if not token:
        return dict(token=signature,rows=previews)
    if len(previews)>1 and any(p['new']=='Absent' for p in previews) and checked not in (1,'1'):
        frappe.throw('Check holidays, leave and device logs first.')
    if token!=signature:
        frappe.throw('Attendance changed. Preview again.')
    for item,change,quote in prepared:
        if change is None:
            absence.submit(item['category'],item['employee'],item['date'],item['date'],reason,
                           leave_type=item['leave_type'],direct=0)
        else:
            result=manual.review_changes(item['date'],[change],save=1,quote=quote)
            if result['errors'] or result['saved']!=1:
                frappe.throw('Attendance changed. Review the selection again.')
    return dict(saved=len(prepared))

def payments(state, info, entries):
    from decimal import Decimal, InvalidOperation
    entries = frappe.parse_json(entries)
    if not isinstance(entries, list) or not 1 <= len(entries) <= 200:
        frappe.throw('Choose 1 to 200 payments.')
    available = {r.employee:r for r in info['rows']}
    for line in entries:
        if not isinstance(line, dict) or not isinstance(line.get('employee'), str):
            frappe.throw('Invalid payment row.')
        row = available.pop(line['employee'], None)
        if (not row or row.payment_hold or not row.actual or
                row.payment not in ('Pending','File generated','Processing','Part paid')):
            frappe.throw('Choose distinct employees with open payments.')
        ref = line.get('reference')
        pc._reason(ref)
        try:
            amount = Decimal(str(line.get('amount')))
        except InvalidOperation:
            frappe.throw('Enter a valid payment amount.')
        balance = Decimal(str(row.actual['net_pay'])) - Decimal(str(row.received))
        if not amount.is_finite() or amount <= 0 or amount > balance or amount.as_tuple().exponent < -2:
            frappe.throw('Enter a positive payment up to the outstanding balance, with up to two decimal places.')
        pc._record_reference(state,row.employee,ref)
        state.setdefault('received', {})[row.employee] = flt(row.received + float(amount),2)
        status = 'Paid' if amount==balance else 'Part paid'
        state['payments'][row.employee]=status
        pc._log(state,status,ref,employee=row.employee,amount=float(amount),remaining=float(balance-amount))

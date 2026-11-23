import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import cint, getdate, date_diff, today
from sr_hrms.api.daily_overview import allowed_company
from sr_hrms.services.attendance.rules import employee_for_user, can_submit_employee_request, require_company_hr_manager
from sr_hrms.single_company import effective_roles


@frappe.whitelist()
def options():
    company = allowed_company(employee_access=True)
    manager = frappe.session.user == 'Administrator' or 'HR Manager HRO' in effective_roles()
    config = frappe.get_single('Absence Settings')
    employee = employee_for_user()
    # Include standard active employees as well as managed Employee HRO records.
    # The managed status is blank on native/demo employees; it is not inactivity.
    employees = []
    if manager:
        employees = [dict(name=e.name, full_name=e.employee_name, employee_code=e.employee_number)
            for e in frappe.get_list('Employee', filters={'company':company,'status':'Active'},
                fields=['name','employee_name','employee_number','custom_sr_status'],
                order_by='employee_name asc', limit_page_length=0)
            if e.custom_sr_status in (None, '', 'Active', 'On Leave')]
    return dict(company=company, employee=employee, employee_name=employee_gateway.get_value('Employee HRO', employee, 'full_name') if employee else None, manager=manager,
        comp_off_leave_type=config.comp_off_leave_type,
        employees=employees,
        categories=[dict(name=r.name, label=r.label, behavior=r.behavior, half_day=r.allow_half_day)
                    for r in config.categories if r.enabled and r.behavior not in ('NH','DH')],
        leave_types=employee_gateway.get_all('Leave Type', filters={'company':company,'disabled':0,
            'leave_type_name':['not in',['Party','DH','NH']]}, fields=['name','leave_type_name','leave_category','allow_half_day','is_leave_without_pay']))


@frappe.whitelist(methods=['POST'])
def submit(category, employee, from_date, to_date, reason, leave_type=None, half_day=0,
           half_day_date=None, supporting_document=None, direct=0):
    company = allowed_company(employee_access=True)
    if not can_submit_employee_request(employee) or employee_gateway.get_value('Employee HRO',employee,'company') != company:
        frappe.throw('You cannot submit for this employee.', frappe.PermissionError)
    if cint(direct): require_company_hr_manager(company)
    config = frappe.get_single('Absence Settings')
    row = next((r for r in config.categories if r.name == category and r.enabled), None)
    if not row or row.behavior in ('NH','DH'): frappe.throw('Select an enabled request category. NH and DH are managed through the holiday calendar.')
    if not (reason or '').strip(): frappe.throw('Reason is required.')
    if cint(half_day) and not row.allow_half_day: frappe.throw('Half day is not allowed for this category.')
    values = dict(employee=employee, from_date=from_date, to_date=to_date, reason=reason,
                  half_day=cint(half_day), half_day_date=half_day_date, supporting_document=supporting_document)
    if row.behavior == 'Leave':
        lt = employee_gateway.get_value('Leave Type',leave_type,['company','disabled','leave_category','leave_type_name'],as_dict=True)
        if not lt or lt.company != company or lt.disabled or lt.leave_type_name in ('Party','DH','NH'):
            frappe.throw('Select an available Leave Type.')
        values.update(doctype='Leave Application',leave_type=leave_type,
                      use_comp_off=leave_type == config.comp_off_leave_type)
    elif row.behavior in ('Work From Home','Party','DH','NH'):
        values.update(doctype='Attendance Request',request_type=row.behavior)
    else: frappe.throw('Category is not configured.')
    doc = employee_gateway.get_doc(values).insert()
    doc.submit_for_approval()
    if cint(direct): doc.approve(review_notes='Direct HR HRO marking through Absence: '+reason)
    return dict(doctype=doc.doctype,name=doc.name,status=doc.status)


@frappe.whitelist()
def requests():
    allowed_company(employee_access=True)
    result=[]
    for dt in ('Leave Application','Attendance Request'):
        for row in employee_gateway.get_list(dt,fields=['name','employee_name','from_date','to_date','status'],order_by='creation desc',limit_page_length=50):
            row['doctype']=dt
            result.append(row)
    return result


@frappe.whitelist()
def request_page(start=0, page_length=25, status=None, employee=None, from_date=None, to_date=None):
    """Permission-aware merged queue; pending requests precede completed work.

    Fetch a bounded prefix from each source/bucket before merging so an older
    pending request can never disappear behind a source's newest 50 records.
    """
    company = allowed_company(employee_access=True)
    start = max(0, cint(start))
    page_length = min(100, max(1, cint(page_length)))
    if status and status not in ('Draft', 'Pending Approval', 'Approved', 'Rejected', 'Cancelled'):
        frappe.throw('Select a valid request status.')
    if from_date and to_date and getdate(from_date) > getdate(to_date):
        frappe.throw('End date must be on or after the start date.')
    filters = {'company': company}
    if employee:
        filters['employee'] = employee
    if from_date:
        filters['to_date'] = ['>=', getdate(from_date)]
    if to_date:
        filters['from_date'] = ['<=', getdate(to_date)]
    if status:
        filters['status'] = status
    result, total = [], 0
    for dt in ('Leave Application', 'Attendance Request'):
        # get_list, including its aggregate query, retains record permissions.
        count = employee_gateway.get_list(dt, filters=filters,
            fields=['count(name) as total'], limit_page_length=1)
        total += cint(count[0].total) if count else 0
        buckets = [filters] if status else [dict(filters, status='Pending Approval'),
            dict(filters, status=['!=', 'Pending Approval'])]
        kind = 'leave_type' if dt == 'Leave Application' else 'request_type'
        for bucket in buckets:
            rows = employee_gateway.get_list(dt, filters=bucket,
                fields=['name', 'employee', 'employee_name', 'from_date', 'to_date', 'status', 'reason', 'creation', kind],
                order_by='creation desc, name desc', limit_page_length=start + page_length)
            for row in rows:
                row['doctype'] = dt
                row['category'] = (employee_gateway.get_value('Leave Type', row.leave_type, 'leave_type_name')
                    if dt == 'Leave Application' else row.request_type) or kind
                row['age_days'] = max(0, date_diff(today(), row.creation))
                result.append(row)
    result.sort(key=lambda row: (row.status == 'Pending Approval', str(row.creation), row.doctype, row.name), reverse=True)
    return dict(rows=result[start:start + page_length], total=total, start=start, page_length=page_length)


@frappe.whitelist(methods=['POST'])
def review(doctype,name,action,reason=None):
    if doctype not in ('Leave Application','Attendance Request') or action not in ('approve','reject'):
        frappe.throw('Invalid review action.')
    doc=employee_gateway.get_doc(doctype,name)
    doc.check_permission('read')
    if doctype == 'Leave Application':
        from sr_hrms.services.policy_approvals import require_leave_reviewer
        require_leave_reviewer(doc)
    else:
        require_company_hr_manager(doc.company)
    getattr(doc,action)(review_notes=reason or '')
    return doc.status


@frappe.whitelist()
def my_schedule():
    from frappe.utils import getdate, add_days
    from sr_hrms.services.attendance.processor import _effective_assignment, _schedule_day
    company = allowed_company(employee_access=True)
    employee = employee_for_user()
    if not employee:
        return dict(days=[], message='Your employee profile is not linked. Contact HR HRO.')
    today = getdate()
    monday = add_days(today, -today.weekday())
    days = []
    for offset in range(7):
        day = add_days(monday, offset)
        assignment = _effective_assignment('Work Schedule Assignment', employee, company, day)
        schedule = employee_gateway.get_doc('Work Schedule', assignment.work_schedule) if assignment else None
        row = _schedule_day(schedule, assignment.from_date, day) if schedule else None
        from sr_hrms.services.schedule_exceptions import effective_day
        row = effective_day(employee, day, row)
        shift_assignment = _effective_assignment('Shift Assignment', employee, company, day)
        shift_id = (shift_assignment.shift_type if shift_assignment else None) or (row.shift_type if row else None) or (schedule.default_shift_type if schedule else None)
        if row and row.get('policy_exception'):
            shift_id = row.shift_type or (schedule.default_shift_type if schedule else None)
        from sr_hrms.services.hr_policy import policy_for
        from sr_hrms.services.holiday_benefits import work_event
        version = policy_for(company, day, employee)
        if version and version.get('holiday_shift_type') and work_event(employee, company, day) == 'Holiday':
            shift_id = version.holiday_shift_type
        shift = employee_gateway.get_value('Shift Type', shift_id, ['start_time', 'end_time'], as_dict=True) if shift_id else None
        status = employee_gateway.get_value('Attendance', {'employee':employee,'company':company,'attendance_date':day}, 'attendance_status') if day <= today else None
        days.append(dict(attendance_status=status, day=day.strftime('%a'), date=str(day), working=bool(row.is_working_day) if row else None,
                         start=str(shift.start_time) if shift else None, end=str(shift.end_time) if shift else None))
    return dict(days=days)


@frappe.whitelist()
def comp_off_balance(employee, as_of_date=None):
    from sr_hrms.services.payroll import get_comp_off_summary
    company = allowed_company(employee_access=True)
    if not can_submit_employee_request(employee) or employee_gateway.get_value('Employee HRO', employee, 'company') != company:
        frappe.throw('You cannot view this employee balance.', frappe.PermissionError)
    summary = get_comp_off_summary(employee, company, as_of_date)
    dates = [str(c.expiry_date) for c in summary.credits if c.balance > 0 and c.expiry_date]
    return dict(balance=summary.balance, reserved=summary.reserved, next_expiry=min(dates) if dates else None)


@frappe.whitelist()
def leave_preview(employee, leave_type, from_date, to_date, half_day=0, half_day_date=None):
    from sr_hrms.services.leave import calculate_chargeable_dates
    import json
    company = allowed_company(employee_access=True)
    if not can_submit_employee_request(employee) or employee_gateway.get_value('Employee HRO', employee, 'company') != company:
        frappe.throw('You cannot view this employee leave.', frappe.PermissionError)
    dates = calculate_chargeable_dates(employee, company, from_date, to_date, cint(half_day), half_day_date)
    doc = employee_gateway.get_doc(dict(doctype='Leave Application', employee=employee, company=company,
        leave_type=leave_type, from_date=from_date, to_date=to_date,
        chargeable_dates=json.dumps(dates), total_leave_days=sum(dates.values()),
        use_comp_off=leave_type == frappe.get_single('Absence Settings').comp_off_leave_type))
    doc._calculate_split()
    available = doc._available_paid_balance()
    eligible = doc.unpaid_leave_days > 0 or doc.total_leave_days <= available
    if doc.use_comp_off:
        from sr_hrms.services.payroll import get_comp_off_summary, comp_off_credit_order
        from frappe.utils import getdate
        summary=get_comp_off_summary(employee,company,from_date)
        available=summary.balance
        credits=sorted(summary.credits,key=comp_off_credit_order)
        eligible=True
        for day, amount in sorted(dates.items()):
            for credit in credits:
                if credit.expiry_date and getdate(credit.expiry_date)<getdate(day):continue
                portion=min(max(credit.balance,0),amount)
                credit.balance-=portion
                amount-=portion
            if amount>0:eligible=False
    return dict(paid=doc.paid_leave_days, unpaid=doc.unpaid_leave_days, total=doc.total_leave_days, available=available, eligible=eligible)


@frappe.whitelist()
def attendance_history(month, punches=0):
    from frappe.utils import getdate, get_first_day, get_last_day, add_days
    company = allowed_company(employee_access=True)
    employee = employee_for_user()
    if not employee:
        return []
    start = get_first_day(getdate(month))
    end = get_last_day(start)
    if cint(punches):
        rows = employee_gateway.get_list('Employee Checkin', filters={'employee':employee, 'company':company,
            'time':['between',[str(start)+' 00:00:00',str(end)+' 23:59:59']]},
            fields=['time','log_type'], order_by='time desc', limit_page_length=0)
        return rows
    return employee_gateway.get_list('Attendance', filters={'employee':employee, 'company':company,
        'attendance_date':['between',[start,end]]}, fields=['attendance_date','attendance_status','working_hours'],
        order_by='attendance_date desc', limit_page_length=0)


@frappe.whitelist()
def my_leave_summary():
    from frappe.utils import today
    from sr_hrms.services.payroll import get_comp_off_summary
    company = allowed_company(employee_access=True)
    employee = employee_for_user()
    if not employee:
        return dict(leaves=[], comp_off=None)
    rows = employee_gateway.get_list('Leave Allocation', filters={'employee':employee,'company':company,'status':'Active',
        'from_date':['<=',today()],'to_date':['>=',today()]}, fields=['leave_type','balance_leaves'],limit_page_length=0)
    leaves=[]
    for row in rows:
        kind=employee_gateway.get_value('Leave Type',row.leave_type,['leave_type_name','is_leave_without_pay'],as_dict=True)
        if kind and not kind.is_leave_without_pay and row.leave_type != frappe.get_single('Absence Settings').comp_off_leave_type:
            leaves.append(dict(label=kind.leave_type_name,balance=row.balance_leaves))
    comp=get_comp_off_summary(employee,company)
    expiry=[str(c.expiry_date) for c in comp.credits if c.balance>0 and c.expiry_date]
    return dict(leaves=leaves,comp_off=dict(earned=comp.earned,balance=comp.balance,next_expiry=min(expiry) if expiry else None))


@frappe.whitelist(methods=['POST'])
def request_correction(attendance_date, in_time, out_time, reason, next_day=0):
    from frappe.utils import getdate, today, add_days
    company=allowed_company(employee_access=True)
    employee=employee_for_user()
    if not employee: frappe.throw('Your employee profile is not linked. Contact HR HRO.')
    if getdate(attendance_date)>getdate(today()): frappe.throw('Select today or an earlier date.')
    if not in_time or not out_time or not (reason or '').strip(): frappe.throw('Enter both times and a reason.')
    out_date=add_days(attendance_date,1) if cint(next_day) else getdate(attendance_date)
    doc=employee_gateway.get_doc(dict(doctype='Attendance Regularization',employee=employee,
        attendance_date=attendance_date,request_type='Incorrect Time',
        requested_in_time=str(getdate(attendance_date))+' '+in_time,
        requested_out_time=str(out_date)+' '+out_time,reason=reason,
        existing_attendance=employee_gateway.get_value('Attendance',{'employee':employee,'attendance_date':attendance_date},'name'))).insert()
    doc.submit_for_approval()
    return doc.name


@frappe.whitelist()
def my_corrections():
    allowed_company(employee_access=True)
    employee=employee_for_user()
    if not employee:return []
    return employee_gateway.get_list('Attendance Regularization',filters={'employee':employee},
        fields=['attendance_date','requested_in_time','requested_out_time','status','review_notes'],order_by='creation desc',limit_page_length=50)

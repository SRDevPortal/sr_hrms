"""Read-only company-scoped HR HRO dashboard and employee register."""
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import getdate, today, add_days, flt
from sr_hrms.api.daily_overview import allowed_company

@frappe.whitelist()
def overview():
    company=allowed_company()
    people=employee_gateway.get_list('Employee HRO',filters={'company':company,'status':['in',['Active','On Leave']]},fields=['name','full_name','gender','current_company_joining_date'],limit_page_length=0)
    gender={}
    for p in people:
        label=p.gender or 'Not provided'
        gender[label]=gender.get(label,0)+1
    since=getdate(add_days(today(),-29))
    joiners=[dict(name=p.name,full_name=p.full_name,date=p.current_company_joining_date) for p in people if p.current_company_joining_date and since<=getdate(p.current_company_joining_date)<=getdate(today())]
    activity=[]
    for dt in ['Employee HRO','Leave Application','Attendance Regularization','Holiday Work Request','Payroll Entry']:
        fields=['name','modified','modified_by']
        if employee_gateway.get_meta(dt).has_field('employee_name'):fields.append('employee_name')
        if dt=='Employee HRO':fields.append('full_name')
        if employee_gateway.get_meta(dt).has_field('status'):fields.append('status')
        for row in employee_gateway.get_list(dt,filters={'company':company},fields=fields,order_by='modified desc',limit_page_length=5):
            activity.append(dict(doctype='Employee' if dt == 'Employee HRO' else dt,**row))
    return dict(active=len(people),gender=gender,joiners=joiners,activity=sorted(activity,key=lambda r:str(r['modified']),reverse=True)[:10])

@frappe.whitelist()
def register(from_date,to_date,employee=None):
    company=allowed_company()
    start,end=getdate(from_date),getdate(to_date)
    if end<start or (end-start).days>366:frappe.throw('Choose a date range of up to one year.')
    filters={'company':company}
    if employee:filters['name']=employee
    people=employee_gateway.get_list('Employee HRO',filters=filters,fields=['name','full_name','employee_code'],order_by='full_name',limit_page_length=0)
    ids=[p.name for p in people]
    if employee and not people:frappe.throw('Employee HRO is outside your permitted company.',frappe.PermissionError)
    if not ids:return dict(employees=[],summary=[],attendance=[],leaves=[],benefits=[])
    scope={'company':company,'employee':['in',ids]}
    attendance=employee_gateway.get_list('Attendance',filters=dict(scope,attendance_date=['between',[start,end]]),fields=['name','employee','employee_name','attendance_date','attendance_status','working_hours'],order_by='attendance_date desc, employee_name',limit_page_length=0)
    for row in attendance:
        if row.attendance_status in ('Weekly Off','Holiday HRO') and flt(row.working_hours)>0:
            row.attendance_status='Present ('+row.attendance_status+')'
    leaves=employee_gateway.get_list('Leave Application',filters=dict(scope,from_date=['<=',end],to_date=['>=',start]),fields=['name','employee_name','from_date','to_date','status','total_leave_days','paid_leave_days','unpaid_leave_days','use_comp_off'],order_by='from_date desc',limit_page_length=0)
    benefits=employee_gateway.get_list('Holiday Work Request',filters=dict(scope,work_date=['between',[start,end]]),fields=['name','employee_name','work_date','comp_off_days','benefit_type','extra_pay_amount','status'],order_by='work_date desc',limit_page_length=0)
    from sr_hrms.services.payroll import get_comp_off_summary,_leave_map
    summary=[]
    for p in people:
        records=[a for a in attendance if a.employee==p.name]
        status={}
        for r in records:status[r.attendance_status]=status.get(r.attendance_status,0)+1
        leave=_leave_map(p.name,start,end)
        ledger=employee_gateway.get_list('Leave Ledger Entry',
            filters=dict(company=company,employee=p.name,posting_date=['<=',end]),
            fields=['leave_type','sum(leaves) as days'],group_by='leave_type',limit_page_length=0)
        balances=[dict(label=employee_gateway.get_value('Leave Type',a.leave_type,'leave_type_name'),days=flt(a.days)) for a in ledger]
        comp=get_comp_off_summary(p.name,company,end)
        summary.append(dict(employee=p.name,employee_name=p.full_name,code=p.employee_code,recorded_days=len(records),present=sum(v for k,v in status.items() if k.startswith('Present')),half_day=status.get('Half Day',0),absent=status.get('Absent',0),paid=sum(x.paid for x in leave.values()),unpaid=sum(x.lwp for x in leave.values()),hours=round(sum(flt(r.working_hours) for r in records),2),balances=balances,comp_off=comp.balance))
    return dict(employees=people,summary=summary,attendance=attendance,leaves=leaves,benefits=benefits)

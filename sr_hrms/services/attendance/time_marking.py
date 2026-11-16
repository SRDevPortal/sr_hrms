"""Opt-in presence marking. Preview is read-only; saving uses the punch engine."""
from contextvars import ContextVar
from contextlib import contextmanager
import json
import frappe
from frappe.utils import flt, getdate, get_datetime, get_last_day
from sr_hrms.services import employee_gateway as gateway

previewing = ContextVar('attendance_time_preview', default=False)
calculating = ContextVar('attendance_time_marking', default=False)


@contextmanager
def context(preview=False):
    a=calculating.set(True); b=previewing.set(preview)
    try: yield
    finally: previewing.reset(b); calculating.reset(a)


def enabled(policy):
    return bool(policy and policy.get('attendance_time_based_marking'))


def require_complete_evidence(doc):
    if not ((doc.get('manual_in_time') and doc.get('manual_out_time')) or
            (doc.get('first_checkin') and doc.get('last_checkout'))):
        doc.update(attendance_status='Absent',processing_status='Exception',custom_sr_pending_status='Missing Punch',
            remarks='HR marked Present, but complete IN/OUT evidence is missing. Resolve before payroll.')
    elif doc.get('processing_status')=='Draft':
        doc.update(custom_sr_pending_status='Awaiting shift completion')


def short_summary(request):
    return dict(minutes=flt(request.requested_minutes),deduction_days=flt(request.deduction_days),
        paid_days=flt(request.paid_days),unpaid_days=flt(request.unpaid_days),status=request.status)


def preview_short(result,employee,company,day,version,start,end,minutes,credit,eligible,existing,evidence,origin):
    if existing and existing.calculation_origin not in ('Punches','HR times'):
        frappe.throw('Resolve the HR-reviewed short leave before recalculating times.')
    if not eligible: return result
    if existing and existing.calculation_fingerprint==result.get('custom_sr_auto_fingerprint'):
        result.update(attendance_status='Present',processing_status='Processed' if existing.status=='Approved' else 'Exception',
            custom_sr_pending_status='' if existing.status=='Approved' else 'Short Leave',_time_short=short_summary(existing))
        return result
    if existing and existing.status=='Approved' and json.loads(existing.calculation_evidence or '{}').get('mode')!='Fully automatic':
        frappe.throw('Reviewed attendance evidence changed. Reverse the approved short leave first.')
    request=frappe.get_doc(dict(doctype='Short Leave Request',name=existing.name if existing else None,
        employee=employee,company=company,attendance_date=day,request_type='Calculated Shortage',
        from_time=start,to_time=end,requested_minutes=minutes,calculated_minutes=minutes,credited_minutes=credit,
        calculation_origin=origin,calculation_evidence=json.dumps(evidence,default=str),reason='Time-based attendance preview'))
    request.prepare(version)
    paid=unpaid=0
    direct=version.attendance_mode=='Fully automatic'
    if direct:
        from sr_hrms.services.leave import get_active_allocation,get_leave_type
        allocation=get_active_allocation(employee,request.leave_type,day,day)
        available=0
        if allocation and not get_leave_type(request.leave_type,company).is_leave_without_pay:
            pending=gateway.get_all('Leave Application',filters={'employee':employee,'leave_type':request.leave_type,
                'status':'Pending Approval','use_comp_off':0,'from_date':['<=',allocation.to_date],
                'to_date':['>=',allocation.from_date]},fields=['total_leave_days'])
            available=max(0,flt(allocation.balance_leaves)+(flt(existing.paid_days) if existing else 0)-sum(flt(r.total_leave_days) for r in pending))
        paid=min(flt(request.deduction_days),available);unpaid=flt(request.deduction_days-paid,6)
        if unpaid and version.sl_insufficient_balance=='Reject':frappe.throw('Insufficient paid leave balance.')
    result.update(attendance_status='Present',processing_status='Processed' if direct else 'Exception',
        custom_sr_pending_status='' if direct else 'Short Leave',
        _time_short=dict(minutes=flt(minutes),deduction_days=flt(request.deduction_days),paid_days=paid,
            unpaid_days=unpaid,status='Approved' if direct else 'Pending Approval'))
    return result


def prepare(company,day,change,legacy_prepare,preview=True):
    from sr_hrms.api.attendance_decisions import controls
    from sr_hrms.api.manual_attendance import context as employee_context
    from sr_hrms.services.attendance.automation import financial_lock,active_request
    from sr_hrms.services.attendance.processor import _calculate_from_punches,_shift_window,_is_holiday
    policy,actions=controls(company,day,change['employee'])
    financial_lock(change['employee'],day)
    override=bool(change.get('override_result'))
    if override and not policy.get('attendance_allow_status_override'):
        frappe.throw('Explicit status overrides are disabled by policy.',frappe.PermissionError)
    if not override and change.get('status') not in ('Present','Absent'):
        frappe.throw('Choose Present or Absent; payable attendance is calculated from times.')
    person,schedule,pattern,shift,blocked=employee_context(change['employee'],company,day)
    if blocked:frappe.throw(blocked)
    if not shift:frappe.throw('Assign a shift before time-based attendance marking.')
    start,end,window_start,window_end=_shift_window(day,shift)
    punches=gateway.get_all('Employee Checkin',filters={'employee':person.name,'time':['between',[window_start,window_end]]},fields=['name','time','log_type'])
    existing=active_request(person.name,day)
    if override or change['status']=='Absent':
        from sr_hrms.services.attendance_permission import assert_no_permission
        assert_no_permission(person.name, day, day)
    if existing and existing.calculation_origin not in ('Punches','HR times'):
        frappe.throw('Resolve the HR-reviewed short leave before recalculating times.')
    if existing and (override or change['status']=='Absent'):
        frappe.throw('Cancel the active short leave before overriding the attendance result.')
    if change['status']=='Absent' and (punches or change.get('manual_in') or change.get('manual_out')) and not override:
        frappe.throw('Work evidence conflicts with Absent. Review the times or use an authorized override.')
    # Legacy preparation validates date, employee, future times, breaks and stale writes.
    with context(preview):
        doc,values,review=legacy_prepare(company,day,change)
        if override or change['status']=='Absent':
            values.update(custom_sr_time_based=0,custom_sr_presence_choice='Absent' if change['status']=='Absent' else 'Present')
            review['override']=override
            return doc,values,review
        manual=None
        # Explicit/stored corrections are evidence; raw device pairs stay device evidence.
        if change.get('manual_in') or doc.get('manual_in_time'):
            manual=dict(first=values['manual_in_time'],last=values['manual_out_time'],breaks=values['manual_break_minutes'],reason=change['reason'])
        off_day='Holiday HRO' if _is_holiday(schedule.holiday_list,day) else 'Weekly Off' if not pattern.is_working_day else None
        ap=gateway.get_doc('Attendance Policy',shift.attendance_policy)
        result=_calculate_from_punches(person.name,company,day,shift,ap,None,
            expected_working_hours=pattern.expected_working_hours,off_day=bool(off_day),manual_times=manual)
        if off_day:result['attendance_status']=off_day
        summary=result.pop('_time_short',None)
        if not preview:
            request=active_request(person.name,day)
            summary=short_summary(request) if request else None
        # Avoid silently repricing later reviewed days through a single HR edit.
        if preview and (summary or existing) and doc.get('custom_sr_auto_fingerprint')!=result.get('custom_sr_auto_fingerprint'):
            if frappe.db.exists('Short Leave Request',{'employee':person.name,'attendance_date':['between',[str(getdate(day)),str(get_last_day(day))]],
                    'name':['!=',existing.name if existing else ''],'status':['in',['Approved','Pending Approval']]}):
                frappe.throw('Review later short leaves in this month before changing this earlier attendance.')
        values.update(result)
        values.update(source='Automatic',custom_sr_time_based=1,custom_sr_presence_choice='Present',
            manual_in_time=manual['first'] if manual else None,manual_out_time=manual['last'] if manual else None,
            manual_break_minutes=manual['breaks'] if manual else 0)
        candidate=frappe._dict(values)
        require_complete_evidence(candidate)
        values.update(candidate)
        review['new'].update(status=values['attendance_status'],working_hours=values['working_hours'],
            result='Needs Review' if values.get('custom_sr_pending_status') else 'Short Leave' if summary else values['attendance_status'],
            short_leave=summary,presence='Present',processing_status=values['processing_status'])
        return doc,values,review

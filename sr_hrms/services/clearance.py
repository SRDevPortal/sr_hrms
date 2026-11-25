"""Department clearance attached to the existing Employee Separation workflow."""
import base64
import json
from contextvars import ContextVar
from pathlib import Path

import frappe
from frappe.utils import cint, today, now, getdate, add_days
from sr_hrms.single_company import company
from sr_hrms.services import assets, employee_gateway

CASE = 'HR Clearance Case'
SETTINGS = 'HR Clearance Settings'
WRITE = ContextVar('clearance_write', default=False)
DEFAULTS = dict(direct_hr=0,four_authority=1,final_reviewer='',settlement_approver='',letter_after='Payment',letter_signatory='',letter_designation='',letter_wording='This is to certify that {{employee_name}} was employed with {{company}} as {{designation}}{{department_clause}} from {{joining_date}} to {{last_working_date}} and has been relieved of their duties with effect from {{last_working_date}}.\n\nThey have been relieved from service as per the rules of the company.\n\nDuring their employment, we found them to be hardworking, dedicated and professional in their approach.\n\nWe wish them every success in their future endeavours.',email_notifications=1, reminders=1, due_days=7, departments=[
    dict(department='Reporting Manager',kind='General',mandatory=1,approver='',checklist='Work handover\nDocuments and responsibilities transferred'),
    dict(department='IT',kind='General',mandatory=1,approver='',checklist='Equipment and accessories returned\nAccess revocation scheduled'),
    dict(department='Finance',kind='Finance',mandatory=1,approver='',checklist='Advances and manual dues reviewed\nRecovery evidence verified'),
    dict(department='Asset Custodian',kind='Assets',mandatory=1,approver='',checklist='Physical assets and accessories received\nCondition and missing items recorded')])


def lock():
    frappe.db.sql('select name from tabCompany where name=%s for update', company())


def guard(doc, method=None):
    from sr_hrms.services.record_lifecycle import deleting
    if method == 'on_trash' and deleting(doc): return
    if not WRITE.get():
        frappe.throw('Use the Exit & Clearance workspace.', frappe.PermissionError)


def save(doc):
    token = WRITE.set(True)
    try:doc.save(ignore_permissions=True)
    finally:WRITE.reset(token)


def data(doc):
    return json.loads(doc.details or '{}')


def settings():
    name = frappe.db.get_value(SETTINGS, {'company':company()}, 'name')
    if not name:return dict(DEFAULTS,revision=0)
    doc = frappe.get_doc(SETTINGS,name)
    return dict(DEFAULTS,**dict(data(doc),revision=doc.revision))


def valid_approver(user, label="Approver"):
    if not user or not frappe.db.exists('User',{'name':user,'enabled':1,'user_type':'System User'}):
        frappe.throw(f'{label}: choose a person with an enabled employee login.')
    if user!='Administrator' and not assets.hr(user) and not frappe.db.exists('Employee',{'user_id':user,'company':company()}):
        frappe.throw('Approver must belong to this company.')


@frappe.whitelist(methods=['POST'])
def save_settings(values,revision):
    assets.require_hr();lock();v=frappe.parse_json(values)
    name=frappe.db.get_value(SETTINGS,{'company':company()},'name')
    doc=frappe.get_doc(SETTINGS,name) if name else frappe.new_doc(SETTINGS)
    if cint(revision)!=cint(doc.revision):frappe.throw('Settings changed. Refresh first.')
    rows=[]
    for item in v.get('departments',[]):
        label=assets.text(item.get('department'),'Department',True,80)
        if label.casefold() in [x['department'].casefold() for x in rows]:frappe.throw('Department names must be unique.')
        kind=item.get('kind')
        if kind not in ('General','Assets','Finance'):frappe.throw('Choose a valid department type.')
        checklist=assets.lines(item.get('checklist'))
        if not checklist:frappe.throw('Every department needs a checklist.')
        if item.get('approver'):valid_approver(item['approver'])
        rows.append(dict(department=label,kind=kind,checklist='\n'.join(checklist),mandatory=cint(bool(cint(item.get('mandatory')))),approver=item.get('approver') or ''))
    if not 1<=len(rows)<=20 or not any(x['mandatory'] for x in rows):frappe.throw('Add 1–20 departments, including a mandatory department.')
    days=cint(v.get('due_days'))
    if not 1<=days<=90:frappe.throw('Due days must be between 1 and 90.')
    strict=cint(v.get('four_authority'))
    # Retain the legacy JSON key for existing case snapshots. It enables
    # separate authority/HR review; the configured rows determine the count.
    if strict and not all(x['mandatory'] for x in rows):
        frappe.throw('Every configured authority must be mandatory before final HR review.')
    assigned=[x['approver'] for x in rows if x['approver']]
    if strict and len(assigned)!=len(set(assigned)):frappe.throw('Choose a different user for each authority.')
    for key in ('final_reviewer','settlement_approver'):
        if v.get(key):valid_approver(v[key])
    if v.get('settlement_approver') and not assets.hr(v['settlement_approver']):frappe.throw('Settlement approver must have HR/payroll access.')
    if v.get('final_reviewer') and not assets.hr(v['final_reviewer']):frappe.throw('Final reviewer must have HR access.')
    if strict and v.get('final_reviewer') in assigned:frappe.throw('Final HR reviewer must be separate from the configured authorities.')
    if v.get('letter_after','Payment') not in ('Payment','Clearance'):frappe.throw('Choose a valid letter issue stage.')
    extra={k:v.get(k,DEFAULTS[k]) for k in ('final_reviewer','settlement_approver','letter_after','letter_signatory','letter_designation','letter_wording')}
    for key in ('letter_signatory','letter_designation','letter_wording'):
        extra[key]=assets.text(extra[key],key,key=='letter_wording',10000 if key=='letter_wording' else 150)
    extra['four_authority']=strict
    extra['direct_hr']=cint(bool(cint(v.get('direct_hr'))))
    doc.company=company();doc.revision=cint(doc.revision)+1
    doc.details=json.dumps(dict(**extra,departments=rows,due_days=days,email_notifications=cint(bool(cint(v.get('email_notifications')))),reminders=cint(bool(cint(v.get('reminders'))))))
    save(doc);return settings()


def employee_user(doc):
    return frappe.db.get_value('Employee',doc.employee,'user_id')


def accessible(doc):
    if frappe.session.user=='Guest' or doc.company!=company():return False
    return assets.hr() or employee_user(doc)==frappe.session.user or any(t['approver']==frappe.session.user for t in data(doc)['tasks'])


def load(name,revision=None):
    doc=frappe.get_doc(CASE,name,for_update=revision is not None)
    if not accessible(doc):frappe.throw('Access denied.',frappe.PermissionError)
    if revision is not None and cint(revision)!=doc.revision:frappe.throw('Clearance changed. Refresh before continuing.')
    return doc


def task_visible(doc,task):
    return assets.hr() or employee_user(doc)==frappe.session.user or task['approver']==frappe.session.user


def task_editable(doc,task):
    return task['approver']==frappe.session.user and employee_user(doc)!=frappe.session.user


def asset_status(doc):
    # Internal reuse after case authorization; never expose another employee's assets.
    result=[]
    for row in frappe.get_all(assets.ASSET,filters={'company':doc.company},fields=['name','tag','title','status','employee','details']):
        exceptions=assets.return_exceptions(json.loads(row.details or '{}'),doc.employee)
        if row.employee==doc.employee or exceptions:
            result.append(dict(tag=row.tag,title=row.title,status=row.status,exceptions=exceptions))
    return dict(clear=not result,outstanding=result)


def view(doc):
    from sr_hrms.services.exit_completion import summary
    d=data(doc);tasks=[]
    if assets.hr():
        for delivery in d.get('delivery',[]):
            if delivery.get('queue'):
                delivery['status']=frappe.db.get_value('Email Queue',delivery['queue'],'status') or 'Queue missing'
    for t in d['tasks']:
        if task_visible(doc,t):
            item=dict(t,can_approve=task_editable(doc,t))
            # Finance details stay with HR, its approver and the affected employee.
            tasks.append(item)
        else:
            tasks.append({k:t[k] for k in ('id','department','kind','mandatory','status','due_date')})
    return dict(name=doc.name,employee=doc.employee,employee_name=frappe.db.get_value('Employee',doc.employee,'employee_name'),
        separation=doc.separation,last_working_date=str(doc.last_working_date),status=doc.status,revision=doc.revision,
        is_hr=assets.hr(),is_employee=employee_user(doc)==frappe.session.user,tasks=tasks,
        history=[h for h in d.get('history',[]) if assets.hr() or not h.get('task') or any(t['id']==h['task'] and task_visible(doc,t) for t in d['tasks'])],
        assets=asset_status(doc) if assets.hr() or employee_user(doc)==frappe.session.user or any(t['kind']=='Assets' and t['approver']==frappe.session.user for t in d['tasks']) else None,
        handover=d.get('handover'),four_authority=d.get('settings_snapshot',{}).get('four_authority',0),
        final_reviewer=d.get('settings_snapshot',{}).get('final_reviewer'),
        exit_completion=summary(doc,d),
        delivery=d.get('delivery') if assets.hr() else None,
        settlement_status=frappe.db.get_value('Employee Separation',doc.separation,'status') if assets.hr() else None)


def persist(doc,d,event,note='',task=None):
    d.setdefault('history',[]).append(dict(event=event,note=note,task=task,actor=frappe.session.user,at=now()))
    doc.details=json.dumps(d);doc.revision=cint(doc.revision)+1;save(doc)
    return view(doc)


def ready(d):
    return all(t['status']=='Cleared' for t in d['tasks'] if t['mandatory']) and not any(t['status']=='Action required' for t in d['tasks'])


def notify(doc,d,users,event):
    recipients=set(u for u in users if u and frappe.db.get_value('User',u,'enabled'))
    results=[]
    for user in recipients:
        notification=frappe.get_doc(dict(doctype='Notification Log',subject='Exit clearance: '+event,for_user=user,
            type='Alert',document_type=CASE,document_name=doc.name,from_user=frappe.session.user,
            link='/app/exit-clearance?case='+doc.name,open_reference_document=0,
            email_content='Open Exit & Clearance to review your pending actions.'))
        # Keep in-app delivery independent of personal email preferences.
        notification.db_insert()
        from frappe.desk.doctype.notification_log.notification_log import set_notifications_as_unseen
        set_notifications_as_unseen(user)
        frappe.publish_realtime('notification',after_commit=True,user=user)
        if settings()['email_notifications'] and d.get('settings_snapshot',{}).get('email_notifications',True):
            frappe.db.savepoint('clearance_email')
            try:
                from sr_hrms.services.exit_completion import approval_email
                if not frappe.db.exists('Email Account',{'enable_outgoing':1,'default_outgoing':1}):raise ValueError()
                previous = frappe.flags.clearance_notification
                try:
                    frappe.flags.clearance_notification = doc.name
                    queue=frappe.sendmail(recipients=[frappe.db.get_value('User',user,'email') or user],
                        subject='Exit clearance: '+event,message=approval_email(doc,d,user,event),
                        reference_doctype=CASE,reference_name=doc.name,now=False)
                finally:
                    frappe.flags.clearance_notification = previous
                queue_name = getattr(queue, 'name', None)
                if not isinstance(queue_name, str) or not frappe.db.exists('Email Queue',
                        {'name': queue_name, 'reference_doctype': CASE, 'reference_name': doc.name}):
                    raise ValueError('Clearance email was not queued')
                results.append(dict(user=user,status='Queued',queue=queue_name))
            except Exception:
                frappe.db.rollback(save_point='clearance_email');results.append(dict(user=user,status='Email failed; in-app notification available'))
    d['delivery']=(d.get('delivery',[])+[dict(r,event=event,at=now()) for r in (results or [dict(status='In-app notification sent; email disabled')])])[-100:]


@frappe.whitelist()
def overview():
    from sr_hrms.services.record_lifecycle import visible_filters
    if not company() or frappe.session.user=='Guest':frappe.throw('Access denied.',frappe.PermissionError)
    rows=[]
    for name in frappe.get_all(CASE,filters=visible_filters(CASE, {'company':company()}),pluck='name',order_by='modified desc'):
        doc=frappe.get_doc(CASE,name)
        if accessible(doc):
            d=data(doc)
            rows.append(dict(name=name,employee=doc.employee,employee_name=frappe.db.get_value('Employee',doc.employee,'employee_name'),
                status=doc.status,last_working_date=str(doc.last_working_date),cleared=sum(t['status']=='Cleared' for t in d['tasks']),total=len(d['tasks']),
                overdue=doc.status not in ('Completed','Cancelled') and any(t['due_date']<today() and t['status']!='Cleared' for t in d['tasks'])))
    return dict(is_hr=assets.hr(),cases=rows,settings=settings() if assets.hr() else None,
        scheduler_paused=bool(frappe.conf.get('pause_scheduler') or frappe.conf.get('disable_scheduler')),
        employees=frappe.get_all('Employee',filters={'company':company(),'status':'Active'},fields=['name','employee_name']) if assets.hr() else [])


@frappe.whitelist()
def get(name):return view(load(name))


@frappe.whitelist(methods=['POST'])
def create(employee,last_working_date,reason,approvers=None,final_reviewer=None,settlement_approver=None,direct_hr=None):
    assets.require_hr();lock()
    emp=frappe.get_doc('Employee',employee,for_update=True)
    if emp.company!=company() or emp.status!='Active' or emp.get('custom_sr_status') in ('Pending','Pending Onboarding','Inactive'):frappe.throw('Choose an active employee from this company.')
    if not last_working_date or getdate(last_working_date)<getdate(emp.date_of_joining):frappe.throw('Last working date must be on or after joining.')
    if frappe.db.exists(CASE,{'employee':employee,'status':['!=','Cancelled']}):frappe.throw('An active clearance already exists for this employee.')
    cfg=settings();mapping=frappe.parse_json(approvers) or {};tasks=[]
    if final_reviewer is not None:
        cfg['final_reviewer'] = final_reviewer
    if settlement_approver is not None:
        cfg['settlement_approver'] = settlement_approver
    cfg['direct_hr'] = cint(bool(cint(cfg.get('direct_hr') if direct_hr is None else direct_hr)))
    if cfg['direct_hr']:
        if emp.user_id == frappe.session.user:
            frappe.throw('Another HR employee must manage your clearance.', frappe.PermissionError)
        cfg.update(four_authority=0, final_reviewer=frappe.session.user,
            departments=[dict(department='HR clearance', kind='General', mandatory=1,
                approver=frappe.session.user, checklist='Handover reviewed\nCompany assets and dues reviewed')])
        mapping = {}
    employee_before=employee_gateway.get_doc('Employee HRO',employee)
    original_last_working_date=str(employee_before.last_working_date) if employee_before.last_working_date else None
    for i,row in enumerate(cfg['departments']):
        user=mapping.get(row['department']) or row['approver'];valid_approver(user, row['department'] + ' approver')
        if user==emp.user_id:frappe.throw('Employee cannot approve their own clearance.')
        tasks.append(dict(row,id=str(i),approver=user,status='Pending',due_date=add_days(today(),cfg['due_days']),
            checks=[],responses=[],files=[]))
    if cfg.get('four_authority'):
        if not 1<=len(tasks)<=20 or len({t['approver'] for t in tasks})!=len(tasks) or not all(t['mandatory'] for t in tasks):frappe.throw('Configure 1–20 distinct mandatory authority users.')
        valid_approver(cfg.get('final_reviewer'), 'Final HR reviewer')
        if not assets.hr(cfg['final_reviewer']) or cfg['final_reviewer'] in {t['approver'] for t in tasks}|{emp.user_id}:frappe.throw('Select a separate HR final reviewer.')
        valid_approver(cfg.get('settlement_approver'), 'Settlement approver')
        if not assets.hr(cfg['settlement_approver']):frappe.throw('Settlement approver must have HR/payroll access.')
        if cfg['settlement_approver']==emp.user_id:frappe.throw('Employee cannot approve their own settlement.')
    # Reuse a draft native separation if HR already created it.
    existing=frappe.db.get_value('Employee Separation',{'employee':employee,'status':['!=','Cancelled']},'name')
    token=WRITE.set(True)
    try:
        if existing:
            sep=frappe.get_doc('Employee Separation',existing)
            if sep.company!=company() or sep.status!='Draft':frappe.throw('Existing exit has already started. Review it before creating departmental clearance.')
            sep.last_working_date=last_working_date
        else:
            sep=employee_gateway.get_doc(dict(doctype='Employee Separation',employee=employee,company=company(),last_working_date=last_working_date))
        sep.reason=assets.text(reason,'Exit reason',True)
        sep.set('clearance_tasks',[dict(task=t['department'],responsible_team=t['department'],completed=0) for t in tasks])
        sep.save(ignore_permissions=True);sep.start_clearance()
        doc=frappe.get_doc(dict(doctype=CASE,company=company(),employee=employee,separation=sep.name,
            last_working_date=last_working_date,status='In progress',revision=0,details='{}'))
        d=dict(tasks=tasks,settings_snapshot=cfg,original_last_working_date=original_last_working_date)
        persist(doc,d,'Clearance started')
        if not cfg.get('four_authority'):notify(doc,d,[emp.user_id]+[t['approver'] for t in tasks],'Clearance started')
        return persist(doc,d,'Approvers notified')
    finally:WRITE.reset(token)


@frappe.whitelist(methods=['POST'])
def act(name,revision,action,task_id=None,values=None):
    if revision is None:frappe.throw('Refresh the clearance before continuing.')
    lock();doc=load(name,revision);d=data(doc);v=frappe.parse_json(values) or {}
    note=assets.text(v.get('note'),'Remarks',True)
    task=next((t for t in d['tasks'] if t['id']==str(task_id)),None)
    if action in ('add_approver','routing','finalize','reopen','cancel','replace','resend'):
        assets.require_hr()
    if action not in ('reopen','routing') and doc.status in ('Completed','Cancelled'):frappe.throw('This clearance is locked.')
    if action=='routing':
        if doc.status=='Cancelled':frappe.throw('Cancelled clearance is locked.')
        sep=frappe.get_doc('Employee Separation',doc.separation)
        if sep.status in ('Settlement Approved','Completed') or (d.get('relieving') or {}).get('status')=='Issued':frappe.throw('Withdraw approval or revoke issued documents before changing reviewers.')
        for key in ('final_reviewer','settlement_approver'):
            valid_approver(v.get(key))
            if not assets.hr(v[key]) or v[key]==employee_user(doc):frappe.throw('Choose an authorized HR reviewer other than the affected employee.')
        if v['final_reviewer'] in {t['approver'] for t in d['tasks']}:frappe.throw('Final HR must be separate from the configured authorities.')
        d['settings_snapshot'].update(final_reviewer=v['final_reviewer'],settlement_approver=v['settlement_approver'])
        d['hr_notified']=False
        if ready(d):notify(doc,d,[v['final_reviewer']],'Final review reassigned')
    elif action=='add_approver':
        if len(d['tasks']) >= 20:
            frappe.throw('A clearance can have up to 20 approval tasks.')
        label = assets.text(v.get('department'), 'Approval name', True, 80)
        if any(t['department'].casefold() == label.casefold() for t in d['tasks']):
            frappe.throw('Use a different approval name.')
        approver = v.get('approver')
        valid_approver(approver)
        if approver == employee_user(doc):
            frappe.throw('Employee cannot approve their own clearance.')
        cfg = d['settings_snapshot']
        if cfg.get('four_authority') and approver in {t['approver'] for t in d['tasks']} | {cfg.get('final_reviewer')}:
            frappe.throw('Use a distinct authority, separate from final HR.')
        checklist = assets.lines(v.get('checklist'))
        if not checklist:
            frappe.throw('Enter the checks this approver must complete.')
        task = dict(id=str(max(int(t['id']) for t in d['tasks']) + 1),
            department=label, kind='General', mandatory=1, approver=approver,
            checklist='\n'.join(checklist), status='Pending',
            due_date=add_days(today(), cfg['due_days']), checks=[], responses=[], files=[])
        d['tasks'].append(task)
        d['hr_notified'] = False
        doc.status = 'In progress'
        separation = frappe.get_doc('Employee Separation', doc.separation, for_update=True)
        token = WRITE.set(True)
        try:
            separation.append('clearance_tasks', dict(task=label, responsible_team=label, completed=0))
            separation.save(ignore_permissions=True)
        finally:
            WRITE.reset(token)
        if not cfg.get('four_authority') or d.get('handover'):
            notify(doc, d, [approver], 'Approval requested')
    elif action=='handover':
        if not assets.hr() and employee_user(doc)!=frappe.session.user:frappe.throw('Only HR or the employee can submit handover.',frappe.PermissionError)
        if d.get('handover'):frappe.throw('Handover is already submitted.')
        if not asset_status(doc)['clear']:frappe.throw('Record asset returns and resolve missing or damaged items first.')
        d['handover']=dict(actor=frappe.session.user,at=now(),note=note)
        notify(doc,d,[t['approver'] for t in d['tasks']],'Handover ready for approval')
    elif action in ('review','request','clear'):
        if d.get('settings_snapshot',{}).get('four_authority') and not d.get('handover'):frappe.throw('Submit completed handover before authority review.')
        if not task or not task_editable(doc,task):frappe.throw('Only the assigned approver can decide this task.',frappe.PermissionError)
        if task['status']=='Cleared':frappe.throw('HR must reopen a cleared department first.')
        if action=='clear':
            expected=assets.lines(task['checklist']);checks=v.get('checks') or []
            if set(checks)!=set(expected):frappe.throw('Verify every checklist item before clearing.')
            if task['kind']=='Assets' and not asset_status(doc)['clear']:frappe.throw('Return assigned assets and resolve every return exception first.')
            task.update(status='Cleared',checks=expected,cleared_by=frappe.session.user,cleared_at=now())
        else:task['status']='In review' if action=='review' else 'Action required'
        task['remarks']=note
        if action=='request':
            notify(doc,d,[employee_user(doc)],'Action required for department clearance')
    elif action=='respond':
        if not task or employee_user(doc)!=frappe.session.user or task['status']!='Action required':frappe.throw('Respond to an action-required task assigned to you.',frappe.PermissionError)
        task['responses'].append(dict(note=note,actor=frappe.session.user,at=now()))
        task['status']='In review';notify(doc,d,[task['approver']],'Employee responded')
    elif action=='replace':
        if not task:frappe.throw('Select a department.')
        valid_approver(v.get('approver'))
        if v['approver']==employee_user(doc):frappe.throw('Employee cannot approve their own clearance.')
        cfg=d.get('settings_snapshot',{})
        if cfg.get('four_authority') and v['approver'] in {t['approver'] for t in d['tasks'] if t['id']!=task['id']}|{cfg.get('final_reviewer')}:frappe.throw('Use a distinct authority, separate from final HR.')
        task['approver']=v['approver'];task['status']='Pending';task['checks']=[]
        task.pop('cleared_by',None);task.pop('cleared_at',None)
        notify(doc,d,[task['approver']],'Approver replaced')
    elif action=='reopen':
        if (d.get('relieving') or {}).get('status')=='Issued':frappe.throw('Revoke the issued letter before reopening clearance.')
        if doc.status=='Cancelled':frappe.throw('Cancelled clearance cannot be reopened.')
        sep=frappe.get_doc('Employee Separation',doc.separation,for_update=True)
        if sep.status in ('Settlement Approved','Completed'):frappe.throw('Withdraw settlement approval before reopening clearance.')
        if not task:frappe.throw('Select a department to reopen.')
        task['status']='Pending';task['checks']=[]
        task.pop('cleared_by',None);task.pop('cleared_at',None)
        token=WRITE.set(True)
        try:
            sep.flags.exit_action=True;sep.status='Clearance In Progress'
            for row in sep.clearance_tasks:row.completed=0
            sep.save(ignore_permissions=True)
        finally:WRITE.reset(token)
        doc.status='In progress';notify(doc,d,[task['approver']],'Clearance reopened')
    elif action=='finalize':
        cfg=d.get('settings_snapshot',{})
        if cfg.get('four_authority') and (frappe.session.user!=cfg.get('final_reviewer') or not d.get('handover')):frappe.throw('Only the configured final HR reviewer can finalize submitted handover.',frappe.PermissionError)
        if cfg.get('four_authority'):
            if v.get('formalities') != [True,True,True,True]:frappe.throw('Confirm all HR exit formalities.')
            d['formalities']=dict(confirmed_by=frappe.session.user,confirmed_at=now(),checks=v['formalities'])
        if employee_user(doc)==frappe.session.user:frappe.throw('You cannot finalize your own clearance.',frappe.PermissionError)
        if not ready(d):frappe.throw('Clear every mandatory department and resolve pending actions first.')
        if not asset_status(doc)['clear']:frappe.throw('Asset clearance is still pending.')
        token=WRITE.set(True)
        try:
            sep=frappe.get_doc('Employee Separation',doc.separation,for_update=True)
            sep.set('clearance_tasks',[dict(task=t['department'],responsible_team=t['department'],completed=1) for t in d['tasks'] if t['mandatory']])
            sep.save(ignore_permissions=True);sep.finish_clearance()
        finally:WRITE.reset(token)
        doc.status='Completed';d['completed_by']=frappe.session.user;d['completed_at']=now()
        for item in d['tasks']:
            if not item['mandatory'] and item['status']!='Cleared':item['status']='Not required'
        notify(doc,d,[employee_user(doc)],'Clearance completed')
    elif action=='cancel':
        # Cancellation affects clearance only; the exit draft remains reviewable.
        token=WRITE.set(True)
        try:
            sep=frappe.get_doc('Employee Separation',doc.separation,for_update=True)
            if sep.status not in ('Draft','Clearance In Progress'):frappe.throw('This exit can no longer be cancelled here.')
            sep.flags.exit_action=True;sep.status='Cancelled';sep.save(ignore_permissions=True)
            employee=employee_gateway.get_doc('Employee HRO',doc.employee)
            if str(employee.last_working_date)==str(doc.last_working_date):
                employee.last_working_date=d.get('original_last_working_date');employee.save(ignore_permissions=True)
        finally:WRITE.reset(token)
        doc.status='Cancelled'
    elif action=='resend':
        if d.get('settings_snapshot',{}).get('four_authority') and not d.get('handover'):frappe.throw('Submit handover before sending approval requests.')
        if d.get('last_resend') and frappe.utils.time_diff_in_seconds(now(),d['last_resend'])<60:frappe.throw('Wait one minute before retrying notifications.')
        notify(doc,d,[t['approver'] for t in d['tasks'] if t['status']!='Cleared'],'Pending clearance');d['last_resend']=now()
    else:frappe.throw('Unknown clearance action.')
    if ready(d) and doc.status not in ('Completed','Cancelled') and not d.get('hr_notified'):
        reviewer=d.get('settings_snapshot',{}).get('final_reviewer')
        if reviewer:notify(doc,d,[reviewer],'All authorities approved - HR review required')
        notify(doc,d,[employee_user(doc)],'All department approvals complete - final HR review pending')
        d['hr_notified']=True
    if not ready(d):d['hr_notified']=False
    if doc.status not in ('Completed','Cancelled'):doc.status='Ready for HR review' if ready(d) else 'In progress'
    return persist(doc,d,action.title(),note,task['id'] if task else None)


def validate_separation(doc,method=None):
    name=frappe.db.get_value(CASE,{'separation':doc.name},'name') if frappe.db.exists('DocType',CASE) else None
    if not name or WRITE.get():return
    case=frappe.get_doc(CASE,name);old=doc.get_doc_before_save()
    if old and (str(doc.last_working_date)!=str(old.last_working_date) or
        [(r.name,r.task,r.responsible_team,r.completed,r.completed_by,str(r.completed_on)) for r in doc.clearance_tasks]!=[(r.name,r.task,r.responsible_team,r.completed,r.completed_by,str(r.completed_on)) for r in old.clearance_tasks] or
        (doc.status!=old.status and doc.status in ('Cleared','Clearance In Progress','Cancelled'))):
        frappe.throw('Manage linked department clearance from Exit & Clearance.')
    cfg=data(case).get('settings_snapshot',{})
    if cfg.get('four_authority') and doc.status in ('Settlement Approved','Completed') and employee_user(case)==frappe.session.user:frappe.throw('You cannot approve or complete your own settlement.',frappe.PermissionError)
    if cfg.get('four_authority') and old and doc.status!=old.status and doc.status=='Settlement Approved':
        d=data(case)
        if frappe.session.user!=cfg.get('settlement_approver') or not d.get('settlement_prepared_by') or d['settlement_prepared_by']==frappe.session.user or old.modified_by==frappe.session.user:frappe.throw('Use configured independent settlement approval.',frappe.PermissionError)
    if doc.status in ('Cleared','Settlement Approved','Completed') and (case.status!='Completed' or not asset_status(case)['clear']):
        frappe.throw('Complete departmental and asset clearance first.')


def prevent_assignment(employee):
    if frappe.db.exists('DocType',CASE) and frappe.db.exists(CASE,{'employee':employee,'status':'Completed'}):
        frappe.throw('Reopen completed exit clearance before assigning more equipment.')


@frappe.whitelist(methods=['POST'])
def upload(name,revision,task_id,filename,content):
    if revision is None:frappe.throw('Refresh the clearance before continuing.')
    lock();doc=load(name,revision);d=data(doc);task=next((t for t in d['tasks'] if t['id']==str(task_id)),None)
    if doc.status in ('Completed','Cancelled') or not task or not task_visible(doc,task) or task['status']=='Cleared':frappe.throw('Evidence cannot be added to this task.',frappe.PermissionError)
    if len(content)>14*1024*1024:frappe.throw('Maximum evidence size is 10 MB.')
    try:raw=base64.b64decode(content,validate=True)
    except Exception:frappe.throw('Invalid file encoding.')
    if not raw or len(raw)>10*1024*1024 or len(task['files'])>=10:frappe.throw('Maximum 10 files, each up to 10 MB.')
    filename=Path(filename).name
    if Path(filename).suffix.lower() not in ('.pdf','.png','.jpg','.jpeg'):frappe.throw('Use PDF, PNG or JPEG evidence.')
    from sr_hrms.services.joining import scan_content
    from frappe.utils.file_manager import save_file
    scan_content(raw,filename)
    file=save_file(filename,raw,CASE,doc.name,is_private=1)
    # File ownership must not preserve an ex-approver's direct private-file access.
    file.db_set('owner','Administrator')
    task['files'].append(dict(id=frappe.generate_hash(length=12),file=file.name,label=filename))
    return persist(doc,d,'Evidence added','',task['id'])


@frappe.whitelist()
def preview(name,task_id,file_id):
    doc=load(name);task=next((t for t in data(doc)['tasks'] if t['id']==str(task_id)),None)
    if not task or not task_visible(doc,task):frappe.throw('Access denied.',frappe.PermissionError)
    item=next((f for f in task['files'] if f['id']==file_id),None)
    if not item:frappe.throw('Evidence not found.',frappe.PermissionError)
    file=frappe.get_doc('File',item['file'])
    if not file.is_private or file.attached_to_doctype!=CASE or file.attached_to_name!=doc.name:frappe.throw('Access denied.',frappe.PermissionError)
    frappe.local.response.update(type='download',filename=file.file_name,filecontent=file.get_content(),display_content_as='inline')


def reminders():
    if not company() or not settings()['reminders']:return
    for name in frappe.get_all(CASE,filters={'company':company(),'status':['in',['In progress','Ready for HR review']]},pluck='name'):
        lock();doc=frappe.get_doc(CASE,name,for_update=True);d=data(doc)
        if d.get('settings_snapshot',{}).get('four_authority') and not d.get('handover'):continue
        if d.get('last_reminded')==today():continue
        users=[t['approver'] for t in d['tasks'] if t['status']!='Cleared' and t['due_date']<=today()]
        if users:
            notify(doc,d,users,'Clearance overdue');d['last_reminded']=today();persist(doc,d,'Due reminders sent')

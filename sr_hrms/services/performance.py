"""Company-scoped warnings and performance plans with explicit, audited actions."""
import base64
import json
from contextvars import ContextVar
from pathlib import Path
from html import escape
from urllib.parse import quote, urlsplit

import frappe
from frappe.utils import add_days, cint, getdate, now, today
from sr_hrms.single_company import company, is_admin

CASE = 'Employee Performance Case'
WRITE = ContextVar('performance_write', default=False)
CLOSED = {'Closed', 'Withdrawn', 'Completed', 'Not Met', 'Cancelled'}


def hr(user=None):
    return is_admin(user) or 'HR HRO' in frappe.get_roles(user)


def require_hr():
    if not hr():
        frappe.throw('Only HR or Admin can perform this action.', frappe.PermissionError)


def guard(doc, method=None):
    from sr_hrms.services.record_lifecycle import deleting
    if method == 'on_trash' and deleting(doc): return
    if not WRITE.get():
        frappe.throw('Use the Warnings & PIP workspace actions.', frappe.PermissionError)


def permitted(doc, user=None, permission_type=None):
    # Native forms/exports are HR-only. Employee/manager responses use filtered APIs.
    return bool(company() and doc.company == company() and hr(user))


def query(user=None):
    return '`tabEmployee Performance Case`.company=' + frappe.db.escape(company()) if company() and hr(user) else '1=0'


def payload(doc):
    return json.loads(doc.details or '{}')


def employee_user(doc):
    return frappe.db.get_value('Employee', {'name':doc.employee, 'company':company()}, 'user_id')


def access(doc):
    if not company() or doc.company != company() or frappe.session.user == 'Guest':
        frappe.throw('Record access denied.', frappe.PermissionError)
    if hr():
        return 'hr'
    published=any(h.get('action') in ('Issue','Approve') for h in payload(doc).get('history',[]))
    if published and doc.status not in ('Draft', 'Pending Approval'):
        if employee_user(doc) == frappe.session.user:
            return 'employee'
        if doc.kind == 'PIP' and doc.manager == frappe.session.user:
            return 'manager'
    frappe.throw('Record access denied.', frappe.PermissionError)


def load(name, revision=None):
    doc = frappe.get_doc(CASE, name, for_update=revision is not None)
    access(doc)
    if revision is not None and cint(revision) != doc.revision:
        frappe.throw('This record changed. Refresh before trying again.')
    return doc


def text(value, label, required=True, limit=5000):
    value = str(value or '').strip()
    if (required and not value) or len(value) > limit:
        frappe.throw(f'{label} is required and must be at most {limit} characters.')
    return value


def persist(doc, data, action, note='', internal=False):
    data.setdefault('history', []).append(dict(action=action, note=note, actor=frappe.session.user,
        at=now(), internal=internal))
    doc.details = json.dumps(data)
    doc.revision = cint(doc.revision) + 1
    token = WRITE.set(True)
    try:
        doc.save(ignore_permissions=True)
    finally:
        WRITE.reset(token)


def notify(doc, users, subject):
    # In-app only: sensitive HR details never go into email notifications.
    for user in set(users) - {None, '', 'Guest', frappe.session.user}:
        if frappe.db.get_value('User', user, 'enabled'):
            notification=frappe.get_doc(dict(doctype='Notification Log', for_user=user, from_user=frappe.session.user,
                subject=subject, type='Alert', document_type=CASE, document_name=doc.name,
                link='/app/warnings-pip?case=' + doc.name))
            # Notification Log.after_insert may send email based on personal preferences.
            # Persist this trusted in-app alert directly and publish only after commit.
            notification.db_insert()
            from frappe.desk.doctype.notification_log.notification_log import set_notifications_as_unseen
            set_notifications_as_unseen(user)
            frappe.publish_realtime('notification',after_commit=True,user=user)


def queue_email(doc, event):
    """Queue separate, minimal messages in the workflow transaction; never send inline."""
    labels={'issue':'Warning issued','approve':'PIP activated','extend':'PIP extended',
        'complete':'PIP completed','not_met':'PIP final assessment recorded',
        'close':'Warning closed','withdraw':'Warning withdrawn','cancel':'PIP cancelled',
        'reminder':'PIP review due'}
    if event not in labels or not frappe.get_single('Performance Settings').email_notifications:
        return None
    if event=='cancel' and not any(h.get('action')=='Approve' for h in payload(doc).get('history',[])):
        return None  # Never disclose an unpublished cancelled draft.
    users=[doc.manager] if event=='reminder' else [employee_user(doc)]
    if event=='approve':users.append(doc.manager)
    recipients=[]
    for user in set(users)-{None,'','Guest'}:
        account=frappe.db.get_value('User',user,['enabled','email'],as_dict=True)
        if account and account.enabled and account.email:recipients.append(account.email)
    if not recipients:
        return dict(event=labels[event],at=now(),status='Not queued: no enabled linked login',queues=[])
    if not frappe.db.exists('Email Account',{'enable_outgoing':1,'default_outgoing':1}):
        frappe.throw('Configure a default outgoing Email Account before sending performance notifications, or disable email notifications in Performance Settings.')
    from sr_hrms.services.public_links import public_url
    base=public_url()
    if urlsplit(base).scheme not in ('http','https') or not urlsplit(base).netloc:
        frappe.throw('Configure the public site URL before sending performance emails.')
    target='/app/warnings-pip?case='+doc.name
    link=base+'/login?redirect-to='+quote(target,safe='')
    message=f'''<div style="font-family:Arial,sans-serif;line-height:1.6;max-width:600px;color:#243746">
<h2>{escape(labels[event])}</h2><p>Hello,</p>
<p>There is an update requiring your attention in the {escape(doc.company)} employee portal.</p>
<p>Please sign in to view the record and any actions available to you.</p>
<p><a href="{escape(link,quote=True)}" style="display:inline-block;padding:12px 20px;background:#147d73;color:#fff;text-decoration:none">Sign in to view</a></p>
<p>This notification contains no assessment details or attachments. Access is limited to authorized users.</p>
<p>Regards,<br>HR Team</p></div>'''
    queues=[]
    for recipient in sorted(set(recipients)):
        previous = frappe.flags.performance_notification
        try:
            frappe.flags.performance_notification = doc.name
            result=frappe.sendmail(recipients=[recipient],subject=doc.company+' | '+labels[event],
                message=message,now=False,reference_doctype=CASE,reference_name=doc.name)
        finally:
            frappe.flags.performance_notification = previous
        queue_name=getattr(result,'name',None)
        if not isinstance(queue_name, str) or not frappe.db.exists('Email Queue',
                {'name': queue_name, 'reference_doctype': CASE, 'reference_name': doc.name}):
            frappe.throw('Performance notification was not queued. Check outgoing email delivery and retry.')
        queues.append(queue_name)
    return dict(event=labels[event],at=now(),status='Queued',queues=queues)


def view(doc):
    role = access(doc)
    data = payload(doc)
    if role != 'hr':
        data.pop('internal_notes', None)
        data.pop('last_email', None)
        data['history'] = [x for x in data.get('history', []) if not x.get('internal')]
    if role=='hr' and data.get('last_email',{}).get('queues'):
        states=frappe.get_all('Email Queue',filters={'name':['in',data['last_email']['queues']],
            'reference_doctype':CASE,'reference_name':doc.name},pluck='status')
        if len(states) != len(set(data['last_email']['queues'])):
            data['last_email']['status'] = 'Queue missing'
        else:
            data['last_email']['status']='Failed' if 'Error' in states else 'Sent' if states and all(s=='Sent' for s in states) else 'Queued / pending delivery'
    elif role == 'hr' and data.get('last_email', {}).get('status') == 'Queued':
        data['last_email']['status'] = 'Queue missing'
    for item in data.get('files', []):
        item.pop('file', None)
    next_review = data.get('next_review')
    return dict(name=doc.name, employee=doc.employee,
        employee_name=frappe.db.get_value('Employee',doc.employee,'employee_name'),
        kind=doc.kind, status=doc.status, title=doc.title, manager=doc.manager,
        start_date=doc.start_date, end_date=doc.end_date, warning=doc.warning,
        revision=doc.revision, role=role, is_employee=employee_user(doc)==frappe.session.user, details=data,
        recipient_email=(frappe.db.get_value('User',{'name':employee_user(doc),'enabled':1},'email') if role=='hr' and employee_user(doc) else None),
        review_overdue=bool(doc.status=='Active' and next_review and getdate(next_review)<getdate(today())),
        end_overdue=bool(doc.status=='Active' and doc.end_date and getdate(doc.end_date)<getdate(today())))


@frappe.whitelist()
def get(name):
    return view(load(name))


@frappe.whitelist()
def overview():
    if frappe.session.user == 'Guest' or not company():
        frappe.throw('Sign in to your company account.', frappe.PermissionError)
    from sr_hrms.services.record_lifecycle import visible_filters
    filters = visible_filters(CASE, {'company': company()})
    if not hr():
        employees = frappe.get_all('Employee',filters={'company':company(),'user_id':frappe.session.user},pluck='name')
        names = frappe.get_all(CASE, filters=dict(filters,status=['not in',['Draft','Pending Approval']]),
            or_filters=[['employee','in',employees or ['']],['manager','=',frappe.session.user]],pluck='name')
    else:
        names = frappe.get_all(CASE,filters=filters,pluck='name',order_by='modified desc')
    rows=[]
    for name in names:
        doc=frappe.get_doc(CASE,name)
        try: row=view(doc)
        except frappe.PermissionError: continue
        row.pop('details')
        row['next_review']=payload(doc).get('next_review')
        rows.append(row)
    settings=frappe.get_single('Performance Settings')
    return dict(rows=rows,hr=hr(),settings=dict(default_days=settings.default_days or 30,
        review_days=settings.review_days or 7,categories=(settings.warning_categories or 'Performance\nConduct\nAttendance').splitlines(),
        reminders=bool(settings.reminders),scheduler_paused=bool(
            frappe.conf.get('pause_scheduler') and not frappe.conf.get('performance_reminder_external_scheduler'))))


def validate_plan(data, start, end):
    if not start or not end or getdate(start)>getdate(end):
        frappe.throw('Choose valid start and end dates; end cannot precede start.')
    goals=data.get('goals', [])
    if not isinstance(goals,list) or not 1<=len(goals)<=20:
        frappe.throw('Add between 1 and 20 measurable goals.')
    data['goals']=[dict(id=str(index+1),goal=text(g.get('goal'),'Goal',limit=1000),
        target=text(g.get('target'),'Measurable target',limit=1000)) for index,g in enumerate(goals)]
    data['support']=text(data.get('support'),'Training / support')
    if not data.get('next_review') or not getdate(start)<=getdate(data['next_review'])<=getdate(end):
        frappe.throw('First review date must fall within the PIP dates.')


@frappe.whitelist(methods=['POST'])
def save_draft(values, name=None, revision=None):
    require_hr()
    values=frappe.parse_json(values)
    doc=load(name,revision) if name else frappe.new_doc(CASE)
    if name and doc.status!='Draft': frappe.throw('Only drafts can be edited.')
    employee=frappe.get_doc('Employee',values.get('employee'))
    if not company() or employee.company!=company(): frappe.throw('Employee is outside your company.',frappe.PermissionError)
    kind=values.get('kind')
    if kind not in ('Warning','PIP'): frappe.throw('Choose Warning or PIP.')
    if name and (doc.employee!=employee.name or doc.kind!=kind): frappe.throw('Employee and record type cannot be changed.')
    data=payload(doc) if name else {}
    data.update(reason=text(values.get('reason'),'Concern / reason'),internal_notes=text(values.get('internal_notes'),'Internal notes',False))
    doc.update(dict(company=company(),employee=employee.name,kind=kind,status='Draft',title=text(values.get('title'),'Title',limit=140)))
    if kind=='Warning':
        if values.get('level') not in ('Verbal discussion recorded','Written warning','Final warning'): frappe.throw('Choose a warning level.')
        if not values.get('incident_date') or getdate(values['incident_date'])>getdate(today()): frappe.throw('Incident date cannot be in the future.')
        categories=(frappe.get_single('Performance Settings').warning_categories or 'Performance\nConduct\nAttendance').splitlines()
        if values.get('category') not in categories: frappe.throw('Choose a configured warning category.')
        data.update(level=values['level'],incident_date=values['incident_date'],category=values['category'])
    else:
        manager=values.get('manager')
        if manager==employee.user_id or not frappe.db.get_value('User',manager,'enabled'):
            frappe.throw('Choose an enabled reviewer other than the employee.')
        if not frappe.db.exists('Employee',{'company':company(),'user_id':manager}) and not hr(manager):
            frappe.throw('Reviewer must belong to this company.')
        if values.get('warning'):
            warning=load(values['warning'])
            if warning.kind!='Warning' or warning.employee!=employee.name or warning.status in ('Draft','Withdrawn'):
                frappe.throw('Choose an issued warning for this employee.')
        doc.update(dict(manager=manager,start_date=values.get('start_date'),end_date=values.get('end_date'),warning=values.get('warning')))
        data.update(goals=values.get('goals'),support=values.get('support'),next_review=values.get('next_review'))
        validate_plan(data,doc.start_date,doc.end_date)
    persist(doc,data,'Draft saved',internal=True)
    return view(doc)


@frappe.whitelist(methods=['POST'])
def act(name, revision, action, values=None):
    doc=load(name,revision);role=access(doc);data=payload(doc);values=frappe.parse_json(values) or {}
    note=''
    if action in ('issue','submit','approve','return','close','withdraw','complete','extend','not_met','cancel','note'):
        require_hr()
    if action=='issue' and doc.kind=='Warning' and doc.status=='Draft':
        doc.status='Issued'
    elif action=='submit' and doc.kind=='PIP' and doc.status=='Draft':
        doc.status='Pending Approval'
    elif action=='approve' and doc.kind=='PIP' and doc.status=='Pending Approval':
        # Lock employee so two concurrent approvals cannot create overlapping plans.
        frappe.get_doc('Employee',doc.employee,for_update=True)
        if frappe.db.exists(CASE,{'employee':doc.employee,'company':company(),'kind':'PIP','status':'Active','name':['!=',name]}):
            frappe.throw('This employee already has an active PIP.')
        validate_plan(data,doc.start_date,doc.end_date)
        if getdate(doc.end_date)<getdate(today()): frappe.throw('PIP end date is already past.')
        doc.status='Active';data['approved_by']=frappe.session.user
    elif action=='return' and doc.status=='Pending Approval':
        note=text(values.get('note'),'Reason');doc.status='Draft'
    elif action=='acknowledge' and doc.status not in CLOSED|{'Draft','Pending Approval'}:
        if employee_user(doc)!=frappe.session.user: frappe.throw('Only the employee can acknowledge.',frappe.PermissionError)
        if data.get('acknowledged_on'): return view(doc)
        data['acknowledged_on']=now();data['acknowledged_by']=frappe.session.user
        if doc.kind=='Warning':doc.status='Acknowledged'
        note='Receipt acknowledged; this does not imply agreement.'
    elif action=='respond' and doc.status not in CLOSED|{'Draft','Pending Approval'}:
        if employee_user(doc)!=frappe.session.user: frappe.throw('Only the employee can respond.',frappe.PermissionError)
        note=text(values.get('note'),'Response')
        data.setdefault('responses',[]).append(dict(at=now(),actor=frappe.session.user,note=note))
    elif action=='review' and doc.kind=='PIP' and doc.status=='Active':
        if role not in ('hr','manager'):frappe.throw('Only HR or the assigned reviewer can review.',frappe.PermissionError)
        review_date=values.get('review_date')
        if not review_date or not getdate(doc.start_date)<=getdate(review_date)<=getdate(today()): frappe.throw('Review date must be between the start date and today.')
        if data.get('reviews') and getdate(review_date)<getdate(data['reviews'][-1]['review_date']):frappe.throw('Review date cannot precede the previous review.')
        progress=values.get('progress',[])
        ids={g['id'] for g in data['goals']}
        if len(progress)!=len(ids) or {p.get('id') for p in progress}!=ids:frappe.throw('Assess every goal once.')
        for p in progress:
            if p.get('status') not in ('Not started','In progress','Achieved','Not met'):frappe.throw('Choose a valid goal status.')
            p['evidence']=text(p.get('evidence'),'Progress / evidence',limit=2000)
        next_date=values.get('next_review')
        if next_date and not max(getdate(today()),getdate(review_date))<getdate(next_date)<=getdate(doc.end_date):frappe.throw('Next review must be after today and within the plan dates. Leave blank for final review.')
        note=text(values.get('note'),'Review feedback')
        data.setdefault('reviews',[]).append(dict(review_date=review_date,at=now(),actor=frappe.session.user,progress=progress,note=note))
        data['next_review']=next_date
    elif action=='extend' and doc.kind=='PIP' and doc.status=='Active':
        note=text(values.get('note'),'Extension reason')
        end=values.get('end_date');next_date=values.get('next_review')
        if not end or getdate(end)<=max(getdate(doc.end_date),getdate(today())):frappe.throw('New end date must be later than the current end date and today.')
        if not next_date or not getdate(today())<getdate(next_date)<=getdate(end):frappe.throw('Choose a future review date within the extended plan.')
        note+=f' Previous end: {doc.end_date}; revised end: {end}.'
        doc.end_date=end;data['next_review']=next_date;data.pop('acknowledged_on',None)
    elif action in ('complete','not_met') and doc.kind=='PIP' and doc.status=='Active':
        note=text(values.get('note'),'Final assessment')
        if not data.get('reviews'):frappe.throw('Record a review before the final assessment.')
        if action=='complete' and any(p['status']!='Achieved' for p in data['reviews'][-1]['progress']):frappe.throw('All goals must be achieved to complete successfully.')
        doc.status='Completed' if action=='complete' else 'Not Met';data['next_review']=None
    elif action=='cancel' and doc.kind=='PIP' and doc.status not in CLOSED:
        note=text(values.get('note'),'Cancellation reason');doc.status='Cancelled'
    elif action in ('close','withdraw') and doc.kind=='Warning' and doc.status in ('Issued','Acknowledged'):
        note=text(values.get('note'),'Reason');doc.status='Closed' if action=='close' else 'Withdrawn'
    elif action=='note':
        note=text(values.get('note'),'Internal note')
    else:frappe.throw('This action is not available in the current status.')
    delivery=queue_email(doc,action)
    if delivery:data['last_email']=delivery
    persist(doc,data,action.replace('_',' ').title(),note,internal=action in ('note','return','submit'))
    if action in ('issue','approve','review','extend','complete','not_met','close','withdraw','cancel'):
        notify(doc,[employee_user(doc),doc.manager], 'Your performance record has an update')
    return view(doc)


@frappe.whitelist(methods=['POST'])
def upload(name, revision, filename, content):
    require_hr();doc=load(name,revision)
    if doc.status!='Draft':frappe.throw('Supporting documents can only be added to drafts.')
    if len(content)>14*1024*1024:frappe.throw('Maximum file size is 10 MB.')
    try:raw=base64.b64decode(content,validate=True)
    except Exception:frappe.throw('Invalid file encoding.')
    if not raw or len(raw)>10*1024*1024:frappe.throw('Maximum file size is 10 MB.')
    data=payload(doc)
    if len(data.get('files',[]))>=10:frappe.throw('Maximum 10 supporting documents.')
    from sr_hrms.services.joining import scan_content
    filename=Path(filename).name;scan_content(raw,filename)
    from frappe.utils.file_manager import save_file
    file=save_file(filename,raw,CASE,doc.name,is_private=1)
    data.setdefault('files',[]).append(dict(id=frappe.generate_hash(length=12),file=file.name,label=filename))
    persist(doc,data,'Supporting document added')
    return view(doc)


@frappe.whitelist()
def download(name, file_id):
    doc=load(name)
    item=next((x for x in payload(doc).get('files',[]) if x['id']==file_id),None)
    if not item:frappe.throw('Document not found.',frappe.PermissionError)
    file=frappe.get_doc('File',item['file'])
    if not file.is_private or file.attached_to_doctype!=CASE or file.attached_to_name!=name:frappe.throw('Document access denied.',frappe.PermissionError)
    frappe.local.response.filename=file.file_name
    frappe.local.response.filecontent=file.get_content()
    frappe.local.response.type='download'


def reminders():
    if not company() or not frappe.get_single('Performance Settings').reminders:return
    for name in frappe.get_all(CASE,filters={'company':company(),'status':'Active'},pluck='name'):
        doc=frappe.get_doc(CASE,name,for_update=True);data=payload(doc)
        due=data.get('next_review') or doc.end_date
        if due and getdate(due)<=getdate(today()) and data.get('last_reminded')!=today():
            delivery=queue_email(doc,'reminder')
            if delivery:data['last_email']=delivery
            notify(doc,[doc.manager, data.get('approved_by')],'Performance review is due — open Warnings & PIP')
            data['last_reminded']=today();persist(doc,data,'Review reminder',internal=True)


def validate_settings(doc, method=None):
    require_hr()
    if not 1<=cint(doc.default_days)<=365 or not 1<=cint(doc.review_days)<=cint(doc.default_days):
        frappe.throw('Choose 1–365 plan days and a review interval within that duration.')
    if not (doc.warning_categories or '').strip():frappe.throw('Add at least one warning category.')

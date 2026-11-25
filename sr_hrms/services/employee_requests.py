"""Scoped employee loans and department-transfer requests with immutable decisions."""
import json
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import frappe
from frappe.utils import today, now, getdate, cint, add_months
from sr_hrms.services import assets
from sr_hrms.single_company import company

REQUEST='HR Employee Request'
SETTINGS='HR Request Settings'
WRITE=ContextVar('hr_request_write',default=False)
DEFAULTS=dict(loan_approver='',transfer_approver='',hr_approver='',max_loan=100000,max_installments=24,email_notifications=1)


def guard(doc,method=None):
    from sr_hrms.services.record_lifecycle import deleting
    if method == 'on_trash' and deleting(doc): return
    if not WRITE.get():frappe.throw('Use Employee Requests to make changes.',frappe.PermissionError)


def permitted(doc,user=None,permission_type=None):
    return bool(assets.hr(user) and doc.company==company())


def query(user=None):
    return 'company='+frappe.db.escape(company()) if assets.hr(user) else '1=0'


def save(doc):
    token=WRITE.set(True)
    try:doc.save(ignore_permissions=True)
    finally:WRITE.reset(token)


def money(value):
    try:
        raw=Decimal(str(value))
        x=raw.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        if raw != x:raise ValueError()
        if not x.is_finite() or x<=0 or x>Decimal('100000000'):raise ValueError()
        return x
    except (InvalidOperation,ValueError,TypeError):frappe.throw('Enter a positive amount with at most two decimal places.')


def installment_count(value):
    try:
        number=Decimal(str(value))
        if not number.is_finite() or number != number.to_integral_value():raise ValueError()
        return int(number)
    except (InvalidOperation,ValueError,TypeError):frappe.throw('Installments must be a whole number.')


def lock():frappe.db.sql('select name from tabCompany where name=%s for update',company())


def logged_in():
    if frappe.session.user=='Guest' or not company():frappe.throw('Sign in to HRMS.',frappe.PermissionError)


def enabled_user(user):
    if not user or not frappe.db.exists('User',dict(name=user,enabled=1,user_type='System User')):frappe.throw('Choose an enabled system user as approver.')


def settings():
    name=frappe.db.get_value(SETTINGS,{'company':company()},'name')
    doc=frappe.get_doc(SETTINGS,name) if name else None
    return dict(DEFAULTS,**(json.loads(doc.details) if doc else {}),revision=doc.revision if doc else 0)


@frappe.whitelist(methods=['POST'])
def save_settings(values,revision):
    assets.require_hr();lock();old=settings()
    if cint(revision)!=old['revision']:frappe.throw('Settings changed. Reload.')
    v=frappe.parse_json(values) or {}
    for k in ('loan_approver','transfer_approver','hr_approver'):enabled_user(v.get(k))
    if not assets.hr(v['hr_approver']):frappe.throw('The final approver must have HR or Admin access.')
    if v['hr_approver'] in (v['loan_approver'],v['transfer_approver']):frappe.throw('First-stage and final HR approvers must be different users.')
    limit=money(v.get('max_loan'));months=installment_count(v.get('max_installments'))
    if not 1<=months<=120:frappe.throw('Maximum installments must be between 1 and 120.')
    cfg={k:v[k] for k in ('loan_approver','transfer_approver','hr_approver')}
    cfg.update(max_loan=str(limit), max_installments=months,
        email_notifications=int(bool(cint(v.get('email_notifications', old['email_notifications'])))))
    name=frappe.db.get_value(SETTINGS,{'company':company()},'name')
    doc=frappe.get_doc(SETTINGS,name) if name else frappe.new_doc(SETTINGS)
    doc.company=company();doc.details=json.dumps(cfg);doc.revision=old['revision']+1;save(doc)
    return settings()


def employee(name):
    emp=frappe.get_doc('Employee',name)
    if emp.company!=company():frappe.throw('Employee outside your company.',frappe.PermissionError)
    return emp


def visible(doc):
    logged_in()
    if doc.company!=company():frappe.throw('Access denied.',frappe.PermissionError)
    emp=employee(doc.employee)
    if not assets.hr() and frappe.session.user not in (emp.user_id,doc.approver,doc.first_approver,doc.hr_approver):frappe.throw('Access denied.',frappe.PermissionError)
    return emp


def cheque_details(v):
    number=assets.text(v.get('cheque_number'),'Security cheque number',True,30)
    if not number.isdigit() or len(number)!=6:frappe.throw('Enter the six-digit security cheque number, including leading zeroes.')
    bank=assets.text(v.get('cheque_bank'),'Bank name',True,140)
    holder=assets.text(v.get('cheque_holder'),'Account holder name',True,140)
    if not v.get('cheque_received_date'):frappe.throw('Cheque received date is required.')
    received=getdate(v['cheque_received_date'])
    if received>getdate(today()):frappe.throw('Cheque received date cannot be in the future.')
    if not cint(v.get('cheque_received_consent')):frappe.throw('Confirm physical receipt of the security cheque.')
    return dict(number=number,bank=bank,holder=holder,received_date=str(received),recorded_by=frappe.session.user,recorded_at=now())


def payload(doc):
    emp=visible(doc);d=json.loads(doc.details)
    own=frappe.session.user==emp.user_id
    actions=[]
    if doc.status in ('Pending Finance','Pending TL','Pending HR'):
        if assets.hr() and not own:actions.append('reassign')
        if own or assets.hr():actions.append('cancel')
        if frappe.session.user==doc.approver and not own and (doc.status!='Pending HR' or assets.hr()):actions+=['approve','reject']
    if assets.hr() and not own:
        if doc.kind=='Loan' and doc.status=='Approved':actions+=['disburse','cancel']
        if doc.kind=='Loan' and doc.status in ('Disbursed','Cancelled','Rejected'):
            if doc.status=='Disbursed' and Decimal(d.get('balance','0'))>0:actions+=['repay']
            elif d.get('security_cheque') and not d.get('cheque_return'):actions+=['return_cheque']
        if doc.kind=='Department Transfer' and doc.status=='Approved':
            actions+=['apply','cancel']
    if doc.kind=='Loan' and not own:
        if not d.get('security_cheque') and (doc.status in ('Pending HR','Approved','Disbursed') and assets.hr()):
            actions.append('record_cheque')
    if own and doc.kind=='Loan' and doc.status in ('Disbursed','Cancelled','Rejected') and d.get('cheque_return') and not d.get('cheque_acknowledgement'):
        actions.append('acknowledge_cheque')
    return dict(name=doc.name,employee=doc.employee,employee_name=emp.employee_name,kind=doc.kind,status=doc.status,approver=doc.approver,first_approver=doc.first_approver,hr_approver=doc.hr_approver,effective_date=str(doc.effective_date or ''),revision=doc.revision,details=d,actions=actions)


@frappe.whitelist()
def get(name):return payload(frappe.get_doc(REQUEST,name))


@frappe.whitelist()
def overview(start=0, page_length=25, kind=None, search=None):
    logged_in();hr=assets.hr();own=frappe.db.get_value('Employee',{'company':company(),'user_id':frappe.session.user},'name')
    start=max(0,cint(start));page_length=max(1,min(100,cint(page_length)))
    where=['r.company=%s'];params=[company()]
    if frappe.get_meta(REQUEST).has_field('custom_sr_archived'): where.append('COALESCE(r.custom_sr_archived,0)=0')
    if not hr:
        where.append('(r.employee=%s OR r.approver=%s OR r.first_approver=%s OR r.hr_approver=%s)')
        params.extend([own or '__none__']+[frappe.session.user]*3)
    scope=' AND '.join(where)
    counts=frappe.db.sql("SELECT status, count(*) n FROM `tabHR Employee Request` r WHERE "+scope+" GROUP BY status",params,as_dict=True)
    stats=dict(pending=sum(x.n for x in counts if x.status.startswith('Pending')),approved=sum(x.n for x in counts if x.status=='Approved'),active=sum(x.n for x in counts if x.status=='Disbursed'))
    if kind and kind!='All':where.append('r.kind=%s');params.append(kind)
    if search:
        where.append('(LOCATE(%s, CONCAT_WS(" ",r.name,r.employee,e.employee_name,r.status))>0)')
        params.append(str(search).strip()[:140])
    source=' FROM `tabHR Employee Request` r LEFT JOIN `tabEmployee` e ON e.name=r.employee WHERE '+' AND '.join(where)
    total=frappe.db.sql('SELECT count(*)'+source,params)[0][0]
    docs=frappe.db.sql('SELECT r.name'+source+' ORDER BY r.modified DESC,r.name DESC LIMIT %s OFFSET %s',params+[page_length,start],as_dict=True)
    rows=[payload(frappe.get_doc(REQUEST,r.name)) for r in docs]
    employees=frappe.get_all('Employee',filters={'company':company()},fields=['name','employee_name','status','department','designation']) if hr else ([dict(name=own,employee_name=employee(own).employee_name,department=employee(own).department,designation=employee(own).designation)] if own else [])
    return dict(rows=rows,total=total,start=start,page_length=page_length,stats=stats,hr=hr,employees=employees,settings=settings() if hr else None,currency=frappe.db.get_value('Company',company(),'default_currency'),designations=frappe.get_all('Designation',pluck='name'),departments=frappe.get_all('Department',filters={'company':company(),'is_group':0},pluck='name'))


@frappe.whitelist(methods=['POST'])
def create(values):
    logged_in();lock();v=frappe.parse_json(values) or {};emp=employee(v.get('employee'))
    if not assets.hr() and emp.user_id!=frappe.session.user:frappe.throw('You may request only for yourself.',frappe.PermissionError)
    if emp.status!='Active':frappe.throw('Only active employees may submit requests.')
    if v.get('kind') not in ('Loan','Department Transfer'):frappe.throw('Choose a request type.')
    cfg=settings();kind=v['kind'];approver=cfg['loan_approver' if kind=='Loan' else 'transfer_approver'];enabled_user(approver)
    final=cfg['hr_approver'];enabled_user(final)
    if not assets.hr(final):frappe.throw('Configure an authorized final HR approver.')
    if final==approver or emp.user_id in (approver,final):frappe.throw('Configure two independent approvers, different from the employee.')
    d=dict(reason=assets.text(v.get('reason'),'Reason',True),history=[],approvals=[],created_by=frappe.session.user,currency=frappe.db.get_value('Company',company(),'default_currency'))
    active=['Pending','Pending Finance','Pending TL','Pending HR','Approved','Disbursed'] if kind=='Loan' else ['Pending','Pending TL','Pending HR','Approved']
    if frappe.db.exists(REQUEST,dict(company=company(),employee=emp.name,kind=kind,status=['in',active])):frappe.throw('Complete or cancel the existing open request first.')
    effective=None
    if kind=='Loan':
        amount=money(v.get('amount'));months=installment_count(v.get('installments'))
        if amount>money(cfg['max_loan']) or not 1<=months<=cint(cfg['max_installments']):frappe.throw('Amount or installment count exceeds company settings.')
        if amount<months:frappe.throw('Each installment must be at least one currency unit.')
        d.update(amount=str(amount),installments=months,repayments=[],balance='0.00',interest_rate=0)
    else:
        target=v.get('department') or emp.department
        designation=v.get('designation') or emp.designation
        if not frappe.db.exists('Department',{'name':target,'company':company(),'is_group':0}):frappe.throw('Choose a department in this company.')
        if not designation or not frappe.db.exists('Designation',designation):frappe.throw('Choose a valid designation.')
        if target==emp.department and designation==emp.designation:frappe.throw('Change the department, designation, or both.')
        if not v.get('effective_date'):frappe.throw('Effective date is required.')
        effective=getdate(v['effective_date'])
        if effective<getdate(today()):frappe.throw('Effective date cannot be in the past.')
        d.update(from_department=emp.department,to_department=target,from_designation=emp.designation,to_designation=designation)
    doc=frappe.get_doc(dict(doctype=REQUEST,company=company(),employee=emp.name,kind=kind,status='Pending Finance' if kind=='Loan' else 'Pending TL',approver=approver,first_approver=approver,hr_approver=final,effective_date=effective,revision=0,details='{}'))
    return persist(doc,d,'Submitted',d['reason'])


def persist(doc,d,event,note):
    d.setdefault('history',[]).append(dict(event=event,note=note,actor=frappe.session.user,at=now()))
    doc.details=json.dumps(d);doc.revision=cint(doc.revision)+1;save(doc)
    # In-app notifications contain only a record link, never payroll or personal reasons.
    recipient=doc.approver if doc.status in ('Pending Finance','Pending TL','Pending HR') else employee(doc.employee).user_id
    if recipient and recipient!=frappe.session.user and frappe.db.exists('User',dict(name=recipient,enabled=1)):
        from sr_hrms.services.people_notifications import send_once
        send_once('employee-request:'+doc.name+':'+str(doc.revision),recipient,
            doc.kind+' request: '+doc.status,
            'Open Loans & transfers: /app/employee-requests?request='+doc.name,
            reference=doc,send_email=bool(settings().get('email_notifications')))
    return payload(doc)


def apply_transfer(doc,d):
    frappe.db.sql('select name from tabEmployee where name=%s for update', doc.employee)
    emp=employee(doc.employee)
    if emp.status!='Active':frappe.throw('Employee is no longer active.')
    if getdate(doc.effective_date)>getdate(today()):frappe.throw('The transfer effective date has not arrived.')
    if emp.department!=d['from_department'] or emp.designation!=d['from_designation']:frappe.throw('Employee department or designation changed after submission. Cancel and submit a fresh request.')
    if not frappe.db.exists('Department',dict(name=d['to_department'],company=company(),is_group=0)):frappe.throw('Destination department is no longer available.')
    if not frappe.db.exists('Designation',d['to_designation']):frappe.throw('Destination designation is no longer available.')
    emp.department=d['to_department'];emp.designation=d['to_designation'];emp.save(ignore_permissions=True)
    doc.status='Completed';d['applied_at']=now();d['applied_by']=frappe.session.user
    d.pop('application_error', None)


def apply_due_transfers():
    """Hourly catch-up; each request is atomic and rechecked under lock."""
    if not company():return
    previous_user = frappe.session.user
    try:
        frappe.set_user('Administrator')
        names = frappe.get_all(REQUEST, filters=dict(company=company(), kind='Department Transfer',
            status='Approved', effective_date=['<=', today()]), pluck='name')
        for name in names:
            frappe.db.savepoint('scheduled_transfer')
            try:
                lock()
                doc = frappe.get_doc(REQUEST, name, for_update=True)
                if doc.status != 'Approved' or getdate(doc.effective_date)>getdate(today()):continue
                d = json.loads(doc.details)
                if d.get('application_error'):continue
                apply_transfer(doc,d)
                persist(doc,d,'Automatically applied','Effective date reached; applied by scheduler.')
            except Exception:
                frappe.db.rollback(save_point='scheduled_transfer')
                doc = frappe.get_doc(REQUEST, name, for_update=True)
                d = json.loads(doc.details)
                d['application_error'] = 'Automatic application failed. HR must review the employee, destination and error log, then retry Apply or cancel.'
                d.setdefault('history', []).append(dict(event='Automatic application blocked',
                    note=d['application_error'],actor='Administrator',at=now()))
                doc.details=json.dumps(d);doc.revision=cint(doc.revision)+1;save(doc)
                frappe.log_error(title='Scheduled employee transfer failed', message=frappe.get_traceback())
    finally:
        frappe.set_user(previous_user)


@frappe.whitelist(methods=['POST'])
def act(name,revision,action,values=None):
    logged_in();lock();doc=frappe.get_doc(REQUEST,name,for_update=True);emp=visible(doc)
    if revision is None or cint(revision)!=doc.revision:frappe.throw('Request changed. Reload before continuing.')
    if action not in payload(doc)['actions']:frappe.throw('This action is not available to you.',frappe.PermissionError)
    v=frappe.parse_json(values) or {};note=assets.text(v.get('note'),'Remarks',True);d=json.loads(doc.details)
    if action=='record_cheque':
        d['security_cheque']=cheque_details(v)
    elif action=='return_cheque':
        if Decimal(d.get('balance','0'))!=0:frappe.throw('Repay the complete loan before returning the security cheque.')
        if not v.get('date'):frappe.throw('Cheque return date is required.')
        returned=getdate(v['date'])
        earliest=max([getdate(d['security_cheque']['received_date'])]+[getdate(x['date']) for x in d.get('repayments',[])])
        if returned>getdate(today()) or returned<earliest:frappe.throw('Return date must be after cheque receipt and final repayment, and no later than today.')
        if not cint(v.get('return_consent')):frappe.throw('Confirm that the original cheque was returned to the employee.')
        d['cheque_return']=dict(date=str(returned),reference=assets.text(v.get('reference'),'Handover reference',True,140),returned_by=frappe.session.user,at=now())
    elif action=='acknowledge_cheque':
        if not cint(v.get('consent')):frappe.throw('Explicit employee acknowledgement is required.')
        signature=assets.text(v.get('signature'),'Full name',True,140)
        if ' '.join(signature.casefold().split())!=' '.join(emp.employee_name.casefold().split()):frappe.throw('Type your full employee name to acknowledge receipt.')
        if Decimal(d.get('balance','0'))!=0:frappe.throw('Loan balance must be zero before closure.')
        d['cheque_acknowledgement']=dict(signature=signature,consent=True,actor=frappe.session.user,at=now(),cheque_number=d['security_cheque']['number'])
        if doc.status=='Disbursed':doc.status='Closed'
    elif action=='reassign':
        enabled_user(v.get('approver'))
        other=doc.first_approver if doc.status=='Pending HR' else doc.hr_approver
        if v['approver'] in (emp.user_id,other):frappe.throw('Choose an independent approver, different from the other stage.')
        if doc.status=='Pending HR' and not assets.hr(v['approver']):frappe.throw('Choose an HR or Admin user for final approval.')
        d.setdefault('approver_history',[]).append(dict(previous=doc.approver,replacement=v['approver'],by=frappe.session.user,at=now()))
        doc.approver=v['approver']
        if doc.status=='Pending HR':doc.hr_approver=v['approver']
        else:doc.first_approver=v['approver']
    elif action in ('approve','reject'):
        enabled_user(doc.approver)
        if emp.status!='Active':frappe.throw('Employee is no longer active.')
        stage='HR' if doc.status=='Pending HR' else ('Finance' if doc.kind=='Loan' else 'TL')
        if action=='approve' and doc.kind=='Loan' and stage=='HR':
            if not d.get('security_cheque'):d['security_cheque']=cheque_details(v)
            if not d.get('security_cheque'):frappe.throw('HR must record the received security cheque before approval.')
        d['approvals'].append(dict(stage=stage,decision=action,actor=frappe.session.user,at=now(),note=note))
        if action=='reject':doc.status='Rejected'
        elif stage=='HR':
            if not assets.hr():frappe.throw('Final approval requires HR access.',frappe.PermissionError)
            doc.status='Approved';d['decision_by']=frappe.session.user;d['decision_at']=now()
        else:
            enabled_user(doc.hr_approver)
            if not assets.hr(doc.hr_approver):frappe.throw('Final HR approver is no longer authorized.')
            doc.status='Pending HR';doc.approver=doc.hr_approver
    elif action=='cancel':doc.status='Cancelled'
    elif action=='apply':apply_transfer(doc,d)
    elif action=='disburse':
        if not d.get('security_cheque'):frappe.throw('Record the security cheque before disbursement.')
        if emp.status!='Active':frappe.throw('Employee is no longer active.')
        reference=assets.text(v.get('reference'),'Payment reference',True,140)
        if not v.get('date'):frappe.throw('Payment date is required.')
        paid=getdate(v['date'])
        if paid>getdate(today()) or paid<getdate(d['decision_at']):frappe.throw('Payment date must be between approval and today.')
        amount=money(d['amount']);n=d['installments'];part=(amount/n).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        d.update(payment_reference=reference,payment_date=str(paid),balance=str(amount),schedule=[dict(number=i+1,due_date=str(add_months(paid,i+1)),amount=str(part if i<n-1 else amount-part*(n-1))) for i in range(n)])
        doc.status='Disbursed'
    elif action=='repay':
        amount=money(v.get('amount'));balance=Decimal(d['balance']);reference=assets.text(v.get('reference'),'Receipt reference',True,140)
        if any(x['reference']==reference for x in d['repayments']):frappe.throw('This receipt reference was already recorded.')
        if not v.get('date'):frappe.throw('Receipt date is required.')
        date=getdate(v['date'])
        if date>getdate(today()) or date<getdate(d['payment_date']):frappe.throw('Receipt date must be between disbursement and today.')
        if amount>balance:frappe.throw('Repayment cannot exceed the outstanding balance.')
        d['repayments'].append(dict(amount=str(amount),reference=reference,date=str(date),recorded_by=frappe.session.user))
        d['balance']=str(balance-amount)
        # Keep the loan open at zero balance until the employee acknowledges cheque return.
    return persist(doc,d,action.title(),note)


def assert_exit_ready(employee_name):
    if not frappe.db.exists('DocType',REQUEST):return
    lock()
    rows=frappe.get_all(REQUEST,filters=dict(company=company(),employee=employee_name,kind='Loan',status=['in',['Pending','Pending Finance','Pending HR','Approved','Disbursed']]),pluck='name')
    for row in frappe.get_all(REQUEST,filters=dict(company=company(),employee=employee_name,kind='Loan',status=['in',['Cancelled','Rejected']]),fields=['name','details']):
        d=json.loads(row.details)
        if d.get('security_cheque') and not d.get('cheque_acknowledgement'):rows.append(row.name)
    if rows:frappe.throw('Resolve open employee loans before completing settlement: '+', '.join(rows)+'. Record verified recoveries or cancel undisbursed requests in Loans & transfers.')

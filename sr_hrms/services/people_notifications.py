"""Transactional, recipient-specific in-app notifications and retryable email outbox."""
from contextvars import ContextVar
import hashlib
import frappe
from sr_hrms.services import employee_gateway
from frappe.utils import today, getdate, escape_html, cint, date_diff, add_days
service_write = ContextVar('hr_message_write', default=False)


def hr_users():
    return employee_gateway.get_all('User',filters={'enabled':1,'hro_role':'HR HRO'},pluck='name')


def message_query(user=None):
    return '`tabHR Message`.recipient = ' + frappe.db.escape(user or frappe.session.user)


def message_permission(doc,user=None,ptype=None,**kwargs):
    return doc.recipient==(user or frappe.session.user) and ptype=='read'


def send_once(key,recipient,subject,message,reference=None,send_email=True):
    if not recipient or not employee_gateway.get_value('User',recipient,'enabled'): return
    name=hashlib.sha256((key+'|'+recipient).encode()).hexdigest()
    if employee_gateway.exists('HR Message',name): return
    token=service_write.set(True)
    try:
        row=employee_gateway.get_doc(dict(doctype='HR Message',subject=subject,recipient=recipient,message=message,
            reference_doctype=reference.doctype if reference else None,reference_name=reference.name if reference else None))
        frappe.db.savepoint('hr_message_create')
        try:
            row.insert(ignore_permissions=True,set_name=name)
        except frappe.DuplicateEntryError:
            frappe.db.rollback(save_point='hr_message_create')
            return
        # Stable name also makes in-app insertion replay safe.
        from sr_hrms.services.public_links import record_path
        target=record_path(row.reference_doctype,row.reference_name) if row.reference_doctype and row.reference_name else None
        if not employee_gateway.exists('Notification Log',name):
            employee_gateway.get_doc(dict(doctype='Notification Log',subject=subject,email_content=escape_html(message),
                for_user=recipient,from_user='Administrator',type='Alert',
                document_type=row.reference_doctype,document_name=row.reference_name,link=target)).insert(ignore_permissions=True,set_name=name)
        if send_email:queue_email(row)
        else:frappe.db.set_value('HR Message',row.name,'email_status','Skipped')
    finally: service_write.reset(token)


def queue_email(row):
    if ((row.subject == 'Joining today' and row.reference_doctype in {'Employee', 'Employee HRO'})
            or (row.subject == 'Joining application ready for review' and row.reference_doctype == 'Joining Application')):
        # Also stop retry jobs from reviving notices created before this change.
        frappe.db.set_value('HR Message', row.name, {
            'email_status': 'Skipped', 'email_error': 'Joining-date notices are in-app only.'})
        return
    if row.email_status == 'Queued' and frappe.db.exists('Email Queue',
            {'reference_doctype': 'HR Message', 'reference_name': row.name}):
        return
    from sr_hrms.services.request_notifications import REQUEST_TYPES, settings, relevant, email_enabled, recipients
    if row.reference_doctype in REQUEST_TYPES and row.reference_name and relevant(settings()):
        request = employee_gateway.get_doc(row.reference_doctype, row.reference_name)
        reminder = row.subject in ('Approval overdue', 'Escalated: Approval overdue')
        allowed = email_enabled(request, reminder)
        if request.status in ('Pending Approval', 'Pending Review') and not row.subject.startswith('Escalated:'):
            allowed = allowed and row.recipient in recipients(request, [])
        if not allowed:
            frappe.db.set_value('HR Message', row.name, {
                'email_status': 'Skipped', 'email_error': 'Request notification settings or current routing exclude this email.'})
            return
    account = employee_gateway.get_value('User', row.recipient, ['enabled', 'email'], as_dict=True)
    if not account or not account.enabled or not account.email:
        frappe.db.set_value('HR Message', row.name, {
            'email_status': 'Skipped', 'email_error': 'Recipient login is disabled or unavailable.'})
        return
    # Reserved demo domains cannot receive mail; retain the in-app notification.
    domain = account.email.rsplit('@', 1)[-1].lower()
    if domain in {'test', 'invalid', 'localhost', 'example.com', 'example.org', 'example.net'} or domain.endswith(('.test', '.invalid', '.localhost')):
        frappe.db.set_value('HR Message', row.name, {
            'email_status': 'Skipped', 'email_error': 'Demo email address; in-app notification retained.'})
        return
    if not employee_gateway.exists('Email Account',{'enable_outgoing':1,'default_outgoing':1}): return
    token=service_write.set(True)
    try:
        frappe.db.savepoint('hr_email_queue')
        try:
            from sr_hrms.services.email_template import notification_html
            previous = frappe.flags.hr_message_notification
            try:
                frappe.flags.hr_message_notification = row.name
                queued = frappe.sendmail(recipients=[account.email],subject=row.subject,message=notification_html(row),
                    reference_doctype='HR Message',reference_name=row.name,delayed=True)
            finally:
                frappe.flags.hr_message_notification = previous
            queue_name = getattr(queued, 'name', None)
            if not isinstance(queue_name, str) or not frappe.db.exists('Email Queue',
                    {'name': queue_name, 'reference_doctype': 'HR Message', 'reference_name': row.name}):
                raise ValueError('Notification email was not queued. Check outgoing email delivery.')
            row.email_status='Queued';row.email_error=None
        except Exception as error:
            frappe.db.rollback(save_point='hr_email_queue')
            row.email_status='Failed';row.email_error=str(error)[:500]
        row.save(ignore_permissions=True)
    finally: service_write.reset(token)


def employee_saved(employee):
    # Login invitations belong exclusively to explicit employee activation.
    notify_employee_dates(employee)


def notify_employee_dates(person):
    if person.status not in {'Active','On Leave'}: return
    day=getdate(today())
    if person.last_working_date and getdate(person.last_working_date)<day:return
    if person.current_company_joining_date and getdate(person.current_company_joining_date)==day:
        for user in set(hr_users()+([person.user_id] if person.user_id else [])):
            # This is a dashboard notice, not a second onboarding email. The
            # candidate invitation/OTP and explicit activation own email delivery.
            send_once(f'joining:{person.name}:{day}',user,'Joining today',f'{person.full_name} joins today ({day}).',person,send_email=False)
    lead_days = {max(0, cint(value)) for value in frappe.conf.get('hr_reminder_lead_days', [14, 7, 0])}
    if person.probation_end_date and date_diff(person.probation_end_date, day) in lead_days:
        remaining = date_diff(person.probation_end_date, day)
        manager=employee_gateway.get_value('Employee HRO',person.manager,'full_name') if person.manager else 'Not assigned'
        reporting=employee_gateway.get_value('Employee HRO',person.reports_to,'full_name') if person.reports_to else 'Not assigned'
        owners = [employee_gateway.get_value('Employee HRO', name, 'user_id') for name in
                  (person.manager, person.reports_to) if name]
        for user in set(hr_users() + [u for u in owners if u]):
            send_once(f'probation:{person.name}:{person.probation_end_date}:{remaining}',user,
                'Probation ends today' if remaining == 0 else f'Probation ends in {remaining} days',
                f'{person.full_name}: probation ends {person.probation_end_date}. Manager: {manager}. Reports to: {reporting}. Review confirmation separately.',person)
    if person.get('contract_end_date') and date_diff(person.contract_end_date, day) in lead_days:
        remaining = date_diff(person.contract_end_date, day)
        for user in hr_users():
            send_once(f'contract:{person.name}:{person.contract_end_date}:{remaining}', user,
                'Contract ends today' if remaining == 0 else f'Contract ends in {remaining} days',
                f'{person.full_name}: contract ends {person.contract_end_date}. Review renewal or exit arrangements.', person)


def overdue_approval_reminders():
    from sr_hrms.single_company import company
    reminder_days = max(1, cint(frappe.conf.get('hr_approval_reminder_days', 3)))
    escalation_days = max(reminder_days, cint(frappe.conf.get('hr_approval_escalation_days', 7)))
    admins = employee_gateway.get_all('User', filters={'enabled': 1, 'hro_role': 'Admin HRO'}, pluck='name')
    from sr_hrms.services.request_notifications import recipients, relevant, settings, email_enabled
    requests = [('Leave Application', 'Pending Approval'), ('Attendance Request', 'Pending Approval'),
                ('Attendance Regularization', 'Pending Approval'), ('Employee Profile Change Request', 'Pending Review')]
    if relevant(settings()):
        requests.extend((dt, 'Pending Approval') for dt in
                        ('Short Leave Request', 'Attendance Permission Request', 'Early Departure Request', 'Overtime Approval', 'Holiday Work Request'))
    for dt, status in requests:
        for row in employee_gateway.get_all(dt, filters={'company': company(), 'status': status,
                'modified': ['<=', add_days(today(), -reminder_days)]},
                fields=['name', 'employee', 'modified'], limit_page_length=0):
            age = date_diff(today(), row.modified)
            escalated = age >= escalation_days
            # One reminder and one escalation per unchanged pending revision.
            key = f'overdue:{dt}:{row.name}:{row.modified}:{"escalated" if escalated else "reminder"}'
            from sr_hrms.services.policy_approvals import reminder_recipients
            request = employee_gateway.get_doc(dt, row.name)
            users = recipients(request, reminder_recipients(dt, row.name, hr_users()))
            escalation = admins if escalated else []
            if relevant(settings()):
                from sr_hrms.services.policy_approvals import valid_user
                escalation = [u for u in escalation if valid_user(u, request.company)]
            for user in set(users + escalation):
                send_once(key, user, ('Escalated: ' if escalated else '') + 'Approval overdue',
                    f'{dt} {row.name} for {row.employee} has awaited action for at least {age} days.',
                    request, send_email=email_enabled(request, reminder=True))


def request_changed(doc,method=None):
    old=doc.get_doc_before_save()
    if not old or old.status==doc.status:return
    if (doc.doctype == 'Holiday Work Request' and doc.status == 'Pending Approval'
            and doc.flags.automatic_attendance_approval):
        return  # The policy service will approve in this transaction; no HR action is needed.
    if doc.status=='Pending Approval':
        users=hr_users();subject=f'{doc.doctype} awaiting approval'
    elif doc.status in {'Approved','Rejected'}:
        users=[employee_gateway.get_value('Employee HRO',doc.employee,'user_id')];subject=f'{doc.doctype} {doc.status.lower()}'
    else:return
    period = str(doc.get('from_date') or doc.get('work_date') or '')
    if doc.get('to_date') and str(doc.to_date) != period: period += ' to ' + str(doc.to_date)
    kind = 'Half day' if doc.get('half_day') else (doc.get('request_type') or 'Full day')
    text=f'{doc.employee_name or doc.employee}: {doc.name} - {doc.status}. {kind}: {period}. {doc.get("review_notes") or ""}'
    from sr_hrms.services.request_notifications import notify
    notify(doc, f'{doc.doctype}:{doc.name}:{doc.status}', users, subject, text)


def daily_reminders():
    from sr_hrms.single_company import company
    for name in employee_gateway.get_all('Employee HRO',filters={'company':company(),'status':['in',['Active','On Leave']]},pluck='name'):
        notify_employee_dates(employee_gateway.get_doc('Employee HRO',name))
    overdue_approval_reminders()
    # Never sweep historical HR messages into outgoing mail. This used to drain
    # old welcome messages to employees and HR in batches of 200 every midnight.
    # New workflow actions queue their own messages; login invitations belong
    # exclusively to employee_activation.activate.


@frappe.whitelist()
def inbox():
    if frappe.session.user=='Guest':frappe.throw('Please sign in.',frappe.PermissionError)
    return employee_gateway.get_list('HR Message',fields=['name','subject','message','email_status','creation'],order_by='creation desc',limit_page_length=12)

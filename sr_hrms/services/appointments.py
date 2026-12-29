"""Scoped appointment letters with frozen terms and authenticated acknowledgements."""
import hashlib
import base64
from io import BytesIO
from datetime import timedelta
import json
import re
from contextvars import ContextVar
from html import escape
from urllib.parse import quote, urlsplit

import frappe
from frappe.utils import cint, today, now, getdate, add_days, get_datetime, get_system_timezone
from sr_hrms.single_company import company, is_admin

LETTER = 'Employee Appointment Letter'
TEMPLATE = 'Appointment Letter Template'
WRITE = ContextVar('appointment_write', default=False)
TOKENS = ('employee_name', 'employee_id', 'company', 'designation', 'department', 'joining_date',
          'employment_type', 'salary', 'probation', 'notice_period', 'work_location', 'issue_date',
          'annual_ctc', 'monthly_ctc', 'reporting_time')
SAMPLE = '''Dear {{employee_name}},

We are pleased to offer you the position of {{designation}} in {{department}} at {{company}}, effective {{joining_date}}.

Employment type: {{employment_type}}
Work location: {{work_location}}
Compensation: {{salary}}
Probation: {{probation}}
Notice period: {{notice_period}}

[HR: Replace this paragraph with your approved employment terms before approving this template.]

Please review these terms carefully before acknowledging this appointment letter.'''

POLICIES = '''1. Professional conduct
Perform your responsibilities with care, respect colleagues and clients, and follow the reporting arrangements communicated by your manager. Raise concerns through the designated HR channel.

2. Attendance and leave
Follow your assigned work schedule and record attendance accurately. Submit leave requests through the company process and inform your manager promptly when you cannot attend work. Leave eligibility and holiday schedules follow the applicable company policy.

3. Confidentiality and information security
Use company and client information only for authorized work. Protect passwords, documents and personal data, and report suspected loss, unauthorized access or security incidents promptly.

4. Company assets and acceptable use
Take reasonable care of equipment and other assets issued to you. Use company systems for authorized purposes and return assigned assets and records during a transfer or separation as directed.

5. Performance and development
Your manager will communicate role expectations and review progress with you. Participate in relevant training, seek clarification when needed and discuss support required to meet agreed responsibilities.

6. Workplace respect and safety
Maintain a respectful and safe workplace. Follow the company's safety procedures and reporting channels for grievances, inappropriate conduct or unsafe conditions.

7. Changes and clarification
HR will communicate applicable policy updates. Ask HR to clarify any question about this letter or the policies before acknowledging the document.'''

APPOINTMENT_WORDING = '''Dear {{employee_name}},

We are pleased to appoint you as {{designation}} in the {{department}} department of {{company}}, with effect from {{joining_date}}. We look forward to your contribution and welcome you to the team.

Your appointment details
Employment type: {{employment_type}}
Primary work location: {{work_location}}
Compensation: {{salary}}
Probation period: {{probation}}
Notice period: {{notice_period}}

Your role and responsibilities will be communicated by your reporting manager. Please discuss your initial priorities, work schedule and any support needed to perform your duties with your manager when you join.

Please read this letter together with the attached employment policies. Your compensation follows the salary basis and components stated above. Your probation and notice arrangements are those stated above and in the company terms communicated to you.

If any detail requires clarification or correction, please contact HR before accepting. By acknowledging this document, you confirm that you have reviewed and accept the appointment terms and the accompanying policies.

We wish you a rewarding association with {{company}}.'''


def hr(user=None):
    return is_admin(user) or 'HR HRO' in frappe.get_roles(user)


def require_hr():
    if not company() or not hr() or frappe.session.user == 'Guest':
        frappe.throw('HR access required.', frappe.PermissionError)


def guard(doc, method=None):
    from sr_hrms.services.record_lifecycle import deleting
    if method == 'on_trash' and deleting(doc): return
    if not WRITE.get():
        frappe.throw('Use the Appointment Letters workspace.', frappe.PermissionError)


def permitted(doc, user=None, permission_type=None):
    return bool(company() and doc.company == company() and hr(user))


def query(user=None):
    return 'company=' + frappe.db.escape(company()) if company() and hr(user) else '1=0'


def data(doc):
    return json.loads(doc.details or '{}')


def save(doc):
    flag = WRITE.set(True)
    try:
        doc.save(ignore_permissions=True)
    finally:
        WRITE.reset(flag)


def clean(value, label, required=True, limit=5000):
    value = str(value or '').strip()
    if (required and not value) or len(value) > limit:
        frappe.throw(f'{label} is required and must be at most {limit} characters.')
    return value


def load(name, revision=None):
    doc = frappe.get_doc(LETTER, name, for_update=revision is not None)
    if not company() or doc.company != company() or frappe.session.user == 'Guest':
        frappe.throw('Access denied.', frappe.PermissionError)
    d = data(doc)
    if not hr() and not (d.get('recipient') == frappe.session.user and doc.status in ('Awaiting Employee', 'Completed', 'Declined', 'Cancelled')):
        frappe.throw('Access denied.', frappe.PermissionError)
    if revision is not None and cint(revision) != doc.revision:
        frappe.throw('This letter changed. Refresh and try again.')
    return doc


def persist(doc, d, action):
    d.setdefault('history', []).append(dict(action=action, actor=frappe.session.user, at=now()))
    doc.details = json.dumps(d)
    doc.revision = cint(doc.revision) + 1
    save(doc)
    return view(doc)


def invitation_expired(details):
    # New LOIs have an exact deadline. Previously issued letters retain their
    # original date-based promise; do not silently shorten existing invitations.
    if details.get('expires_at'):
        return get_datetime(now()) >= get_datetime(details['expires_at'])
    return bool(details.get('expires') and getdate(details['expires']) < getdate(today()))


def deadline_wording_warnings(template):
    if template.get('letter_kind') != 'Letter of Intent':
        return []
    wording = (template.get('body') or '') + ' ' + (template.get('policies') or '')
    if re.search(r'24\s*hours?[^.\n]*(?:receipt|receiv)|accept(?:ance)?[^.\n]*by email', wording, re.I):
        return ['Review acceptance wording: new LOIs require portal acceptance within 24 hours of issue, not receipt or email reply.']
    return []


def view(doc):
    d = data(doc)
    if hr():
        if doc.status == 'Draft':
            state, _ = template_approval(doc, d)
            d['template_approval_state'] = state
        d['recipient_preview'] = frappe.db.get_value('Employee',doc.employee,'user_id')
        if d.get('email_queue'):
            d['email_status'] = frappe.db.get_value('Email Queue',d['email_queue'],'status') or 'Queued'
    else:
        d.pop('email_queue',None)
        d.pop('offer', None)
        d['template_snapshot'].pop('offer_structure', None)
        d['template_snapshot'].pop('offer_labels', None)
        d['template_snapshot'].pop('letter_fields', None)
        for entry in d.get('history', []):
            if entry.get('action') == 'Manual salary override':
                entry.pop('reason', None)
    d['deadline_remaining_seconds'] = max(0, (get_datetime(d['expires_at']) - get_datetime(now())).total_seconds()) if d.get('expires_at') else None
    d['wording_warnings'] = deadline_wording_warnings(d['template_snapshot']) if doc.status in ('Draft','Pending Approval') else []
    return dict(name=doc.name, employee=doc.employee, status=doc.status, revision=doc.revision,
                template=doc.template, **d, expired=bool(doc.status == 'Awaiting Employee' and invitation_expired(d)))


def template_approval(doc, d):
    """Approval toggles may refresh drafts; changed terms require an explicit re-save."""
    current = get_template(doc.template)
    if not current.get('approved_wording'):
        return 'unapproved', current
    snapshot = d['template_snapshot']
    keys = (set(current) | set(snapshot)) - {'approved_wording', 'revision'}
    if any(current.get(key) != snapshot.get(key) for key in keys):
        return 'changed', current
    return 'approved', current


@frappe.whitelist()
def overview():
    from sr_hrms.services.record_lifecycle import visible_filters
    if frappe.session.user == 'Guest' or not company():
        frappe.throw('Please log in.', frappe.PermissionError)
    rows = frappe.get_all(LETTER, filters=visible_filters(LETTER, {'company':company()}), fields=['name','employee','status','details','revision'], order_by='modified desc')
    result = []
    for row in rows:
        d = data(row)
        if hr() or (d.get('recipient') == frappe.session.user and row.status in ('Awaiting Employee','Completed','Declined','Cancelled')):
            result.append(dict(name=row.name, employee=row.employee, employee_name=d.get('values',{}).get('employee_name'), status=row.status, expired=bool(row.status == 'Awaiting Employee' and invitation_expired(d)), modified=d.get('history', [{}])[-1].get('at')))
    return dict(is_hr=hr(), letters=result, templates=frappe.get_all(TEMPLATE, filters={'company':company()}, fields=['name','title','approved_wording']) if hr() else [], tokens=TOKENS, sample=APPOINTMENT_WORDING if hr() else '', sample_policies=POLICIES if hr() else '')


@frappe.whitelist()
def get(name):
    return view(load(name))


@frappe.whitelist()
def get_template(name):
    require_hr()
    doc = frappe.get_doc(TEMPLATE, name)
    if doc.company != company():
        frappe.throw('Access denied.', frappe.PermissionError)
    result = {k:doc.get(k) for k in ('name','title','body','company_address','signatory','signatory_title','signatory_image','signatory_display_name','accent_color','expiry_days','email_notifications','approved_wording','revision','logo_data','letter_heading','footer_text','font_size','page_size','hide_employee_code','heading_alignment','policies','policies_heading','layout_version','letter_kind','custom_letter_head')}
    from sr_hrms.services import letterheads
    result['letterhead_snapshot']=letterheads.snapshot(doc.get('custom_letter_head') or letterheads.default_name())
    from sr_hrms.services.appointment_offer import template_salary, split_default, template_labels
    labels = template_labels(doc)
    if labels:
        result['offer_labels'] = labels
    if split_default(doc):
        result['offer_ctc_split'] = 1
    options = json.loads(doc.get('letter_options') or '{}')
    for key in ('letter_fields', 'signature_position', 'signature_section'):
        if key in options:
            result[key] = options[key]
    result['offer_structure'], result['salary_breakup'] = template_salary(doc)
    return result


@frappe.whitelist(methods=['POST'])
def save_template(values, name=None, revision=None):
    require_hr()
    v = frappe.parse_json(values)
    doc = frappe.get_doc(TEMPLATE, name, for_update=True) if name else frappe.new_doc(TEMPLATE)
    if name and (doc.company != company() or cint(revision) != doc.revision):
        frappe.throw('Template changed or is inaccessible. Refresh and try again.')
    doc.company = company()
    from sr_hrms.services import letterheads
    letterheads.snapshot(v.get('custom_letter_head'))
    doc.custom_letter_head=v.get('custom_letter_head') or ''
    doc.letter_kind = v.get('letter_kind') or 'Appointment Letter'
    if doc.letter_kind not in ('Appointment Letter','Letter of Intent'):
        frappe.throw('Choose Appointment Letter or Letter of Intent.')
    for key in ('title','body','company_address','signatory_title'):
        doc.set(key, clean(v.get(key), key.replace('_',' ').title(), limit=30000 if key=='body' else 1000))
    doc.policies = clean(v.get('policies'), 'Policies', False, 30000)
    doc.policies_heading = clean(v.get('policies_heading') or 'Employment policies', 'Policies heading', limit=150)
    doc.layout_version = 3
    from sr_hrms.services.appointment_offer import save_defaults
    doc.salary_breakup = save_defaults(doc, v)
    from sr_hrms.services.appointment_fields import configuration
    config = configuration(v, json.loads(doc.get('letter_options') or '{}'))
    doc.letter_options = json.dumps(config) if config else None
    wording = doc.body + '\n' + doc.policies
    unknown = set(re.findall(r'{{\s*(.*?)\s*}}', wording)) - set(TOKENS) - {f['key'] for f in config.get('letter_fields', [])}
    if unknown or re.search(r'{[%#]',wording):
        frappe.throw('Use only the supported placeholders shown in the editor.')
    from sr_hrms.services.appointment_signatory import normalize_image
    try:
        doc.signatory_image = normalize_image(v.get('signatory_image', doc.get('signatory_image')))
    except ValueError as exc:
        frappe.throw(str(exc))
    doc.signatory_display_name = clean(v.get('signatory_display_name', doc.get('signatory_display_name')), 'Signatory display name', False, 200)
    doc.signatory = clean(v.get('signatory'), 'Signatory')
    if not frappe.db.get_value('User',doc.signatory,'enabled') or not hr(doc.signatory):
        frappe.throw('Signatory must be an enabled HR or Admin user.')
    doc.accent_color = v.get('accent_color') or '#166b65'
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',doc.accent_color):
        frappe.throw('Brand color must be a six-digit hex color.')
    doc.expiry_days = 1 if doc.letter_kind == 'Letter of Intent' else cint(v.get('expiry_days'))
    if not 1 <= doc.expiry_days <= 365:
        frappe.throw('Signing window must be 1 to 365 days.')
    doc.email_notifications = cint(v.get('email_notifications'))
    doc.approved_wording = cint(v.get('approved_wording'))
    doc.letter_heading = clean(v.get('letter_heading') or 'Appointment letter','Letter heading',limit=150)
    doc.footer_text = clean(v.get('footer_text'),'Footer',False,1000)
    doc.font_size = cint(v.get('font_size') or 14)
    doc.page_size = v.get('page_size') or 'A4'
    doc.hide_employee_code = cint(v.get('hide_employee_code', doc.get('hide_employee_code') or 0))
    doc.heading_alignment = v.get('heading_alignment', doc.get('heading_alignment')) or 'Left'
    if doc.hide_employee_code not in (0, 1) or doc.heading_alignment not in ('Left', 'Center', 'Right'):
        frappe.throw('Choose a valid employee-code visibility and heading alignment.')
    if not 10 <= doc.font_size <= 18 or doc.page_size not in ('A4','Letter'):
        frappe.throw('Choose a font size from 10 to 18 and A4 or Letter paper.')
    logo = v.get('logo_data') or ''
    if logo:
        from PIL import Image
        try:
            if len(logo) > 700000 or not re.match(r'^data:image/(png|jpeg);base64,',logo):
                raise ValueError()
            im = Image.open(BytesIO(base64.b64decode(logo.split(',',1)[1],validate=True)))
            if im.width * im.height > 4000000:
                raise ValueError()
            im.thumbnail((600,200))
            out = BytesIO(); im.convert('RGBA').save(out,format='PNG')
            logo = 'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()
        except Exception:
            frappe.throw('Use a PNG or JPEG logo below 500 KB and 4 megapixels.')
    doc.logo_data = logo
    if doc.approved_wording and '[HR:' in wording:
        frappe.throw('Replace the draft guidance with your approved wording first.')
    doc.revision = cint(doc.revision) + 1
    save(doc)
    return get_template(doc.name)


LETTER_LINK_LABELS = {
    'company': ('Company', 'company_name'),
    'designation': ('Designation', 'designation_name'),
    'department': ('Department', 'department_name'),
    'employment_type': ('Employment Type', 'employee_type_name'),
    'work_location': ('Branch', 'branch'),
}


def readable_letter_values(values):
    """Resolve master IDs in editable letter text without changing record links."""
    result = dict(values)
    for key, (doctype, field) in LETTER_LINK_LABELS.items():
        value = result.get(key)
        if value:
            result[key] = frappe.db.get_value(doctype, value, field) or value
    return result


@frappe.whitelist()
def editor_options():
    """Company-owned choices; letters retain readable text snapshots."""
    require_hr()
    result = {}
    for key in ('designation', 'department', 'employment_type', 'work_location'):
        doctype, label = LETTER_LINK_LABELS[key]
        filters = {'company': company()}
        if key == 'department':
            filters['is_group'] = 0
        rows = frappe.get_list(doctype, filters=filters, fields=['name', label],
            order_by=label + ' asc', limit_page_length=0)
        result[key] = sorted({row.get(label) or row.name for row in rows})
    return result


@frappe.whitelist()
def search_employees(text='', employee=None):
    require_hr()
    filters = {'company': company(), 'docstatus': ['<', 2]}
    if employee:
        filters['name'] = employee
    rows = frappe.get_list('Employee', filters=filters,
        or_filters=None if employee else {field: ['like', '%' + str(text or '')[:150] + '%']
            for field in ('employee_name', 'personal_email', 'company_email', 'custom_sr_login_email', 'name')},
        fields=['name', 'employee_name', 'personal_email', 'company_email', 'custom_sr_login_email'],
        order_by='employee_name asc, name asc', page_length=25)
    return [dict(value=r.name, employee_name=r.employee_name,
        email=r.custom_sr_login_email or r.company_email or r.personal_email or '') for r in rows]


@frappe.whitelist()
def employee_defaults(employee):
    require_hr()
    e = frappe.get_doc('Employee',employee)
    if e.company != company():
        frappe.throw('Employee is outside this company.', frappe.PermissionError)
    return readable_letter_values(dict(employee_name=e.employee_name, employee_id=e.name, company=e.company, designation=e.designation or '',
                department=e.department or '', joining_date=str(e.date_of_joining or ''), employment_type=e.employment_type or '',
                work_location=e.get('branch') or '', issue_date=today()))


def validate_ctc(values):
    from decimal import Decimal,InvalidOperation
    if not values.get('annual_ctc') or not values.get('monthly_ctc'):return
    def parse(value):
        text=re.sub(r'^(?:INR|Rs\.?|\u20b9)\s*','',str(value).strip(),flags=re.I).replace(',','')
        try:
            amount=Decimal(text)
            if not amount.is_finite() or amount<=0:raise ValueError()
            return amount
        except (InvalidOperation,ValueError):frappe.throw('Enter annual and monthly CTC as positive amounts, for example INR 312000 and INR 26000.')
    if abs(parse(values['annual_ctc'])-parse(values['monthly_ctc'])*12)>Decimal('.12'):
        frappe.throw('Annual CTC must match monthly CTC x 12. Correct the amounts before submitting.')


def render(template, values):
    from sr_hrms.services.appointment_fields import display
    custom = {f['key']: f for f in template.get('letter_fields', [])}
    missing = [key for key, f in custom.items() if f['required'] and not f['hidden'] and not values.get(key)]
    def replace(match):
        key = match.group(1).strip()
        value = str(values.get(key) or '').strip()
        if key in custom:
            field = custom[key]
            if field['hidden'] or (not value and not field['required']):
                return ''
            return display(field, value) or '[' + field['label'] + ']'
        if not value:
            missing.append(key)
        return value or '['+key.replace('_',' ').upper()+']'
    body = re.sub(r'{{\s*(.*?)\s*}}',replace,template['body'])
    return body, sorted(set(missing))


@frappe.whitelist(methods=['POST'])
def save_draft(employee, template, values, name=None, revision=None):
    require_hr()
    frappe.get_doc('Company', company(), for_update=True)
    if name and revision is None:
        frappe.throw('Refresh this draft before saving.')
    defaults = employee_defaults(employee)
    t = get_template(template)
    v = frappe.parse_json(values)
    vals = {key:clean(v.get(key,defaults.get(key,'')),key,False,5000) for key in TOKENS}
    # Identity is always read from the Employee, never accepted from the browser.
    for key in ('employee_name','employee_id','company'):
        vals[key] = defaults[key]
    vals = readable_letter_values(vals)
    from sr_hrms.services.appointment_fields import populate
    populate(t, vals, v, defaults)
    body, missing = render(t, vals)
    policies, policy_missing = render(dict(t, body=t.get('policies') or ''), vals)
    missing = sorted(set(missing + policy_missing))
    doc = load(name,revision) if name else frappe.new_doc(LETTER)
    if name and doc.status != 'Draft':
        frappe.throw('Only drafts can be edited. Create a new letter for revised terms.')
    doc.update(dict(company=company(),employee=employee,template=template,status='Draft'))
    old = data(doc)
    from sr_hrms.services import letterheads
    branding=letterheads.snapshot(v.get('letter_head')) if v.get('letter_head') else t.get('letterhead_snapshot')
    from sr_hrms.services.appointment_salary import resolve
    d = dict(values=vals, template_snapshot=t, letterhead_snapshot=branding, body=body, policies=policies, salary_breakup=resolve(v,t), missing=missing, history=old.get('history',[]))
    from sr_hrms.services.appointment_offer import attach
    attach(doc, d, v, old)
    from sr_hrms.services.appointment_employee import snapshot
    d['employee_profile_baseline'] = snapshot(frappe.get_doc('Employee', employee))
    if not name:
        # Company lock serializes simultaneous clicks/retries. Reuse only an
        # identical open draft; different terms remain separate revisions.
        for row in frappe.get_all(LETTER, filters={'company':company(), 'employee':employee,
                'template':template, 'status':'Draft'}, fields=['name', 'details']):
            previous = json.loads(row.details or '{}')
            if all(previous.get(key) == value for key, value in d.items() if key != 'history'):
                return get(row.name)
    return persist(doc,d,'Draft saved')


@frappe.whitelist()
def preview_draft(employee, template, values, template_only=0):
    require_hr()
    sample = not employee and cint(template_only) == 1
    if sample:
        # Never reuse an earlier employee's fields in a blank template preview.
        defaults = dict(employee_name='[EMPLOYEE NAME]', employee_id='[EMPLOYEE ID]', company=company())
        v = {}
    else:
        defaults = employee_defaults(employee)
        v = frappe.parse_json(values)
    t = get_template(template)
    vals = {key:clean(v.get(key,defaults.get(key,'')),key,False,5000) for key in TOKENS}
    for key in ('employee_name','employee_id','company'):
        vals[key] = defaults[key]
    vals = readable_letter_values(vals)
    from sr_hrms.services.appointment_fields import populate
    populate(t, vals, v, defaults)
    body, missing = render(t,vals)
    policies, policy_missing = render(dict(t, body=t.get('policies') or ''), vals)
    missing = sorted(set(missing + policy_missing))
    from sr_hrms.services import letterheads
    branding=letterheads.snapshot(v.get('letter_head')) if v.get('letter_head') else t.get('letterhead_snapshot')
    from sr_hrms.services.appointment_salary import resolve
    doc = frappe._dict(name='Unsaved draft',company=company(),status='Draft',details=json.dumps(dict(values=vals,template_snapshot=t,letterhead_snapshot=branding,body=body,policies=policies,salary_breakup=resolve(v,t))))
    return dict(html=html(doc),missing=missing)


def invitation_email(doc, d):
    """Compose a concise branded invitation without exposing compensation in email."""
    t=d['template_snapshot'];v=d['values'];kind=t.get('letter_kind') or 'Appointment Letter'
    from sr_hrms.services.public_links import public_url
    base=public_url()
    if urlsplit(base).scheme not in ('https','http') or not urlsplit(base).netloc:
        frappe.throw('Configure the employee portal URL before sending invitations.')
    link=base+'/login?redirect-to='+quote('/app/appointment-letters?letter='+doc.name,safe='')
    e=lambda value:escape(str(value or ''),quote=True)
    deadline_note = ('Accept through the employee portal before this exact deadline. The 24-hour window starts at issue; resending does not extend it.'
                     if d.get('expires_at') else 'Please follow any acceptance deadline stated in your letter.')
    message=f'''<div style="background:#f2f5f6;padding:28px 12px;font-family:Arial,sans-serif;color:#253344">
<table role="presentation" style="width:100%;max-width:600px;margin:auto;border-collapse:collapse;background:#fff;border:1px solid #e1e7eb">
<tr><td style="padding:28px 32px;border-top:5px solid {e(t.get('accent_color') or '#166b65')}"><div style="font-size:22px;font-weight:bold;color:#183c42">{e(doc.company)}</div><div style="font-size:11px;letter-spacing:1px;color:#718087;margin-top:6px">HUMAN RESOURCES</div></td></tr>
<tr><td style="padding:0 32px 28px;font-size:15px;line-height:1.7">
<h1 style="font-size:25px;line-height:1.3;color:#183c42;margin:0 0 22px">Your {e(kind.lower())} is ready</h1>
<p>Dear {e(v.get('employee_name'))},</p>
<p>We are pleased to share your {e(kind.lower())} with {e(doc.company)}. Please review the complete document, including the employment terms and any accompanying policies, in your employee portal.</p>
<p><strong>Position:</strong> {e(v.get('designation') or 'As stated in your letter')}<br><strong>Letter reference:</strong> {e(doc.name)}</p>
<p style="margin:26px 0"><a href="{e(link)}" style="display:inline-block;background:{e(t.get('accent_color') or '#166b65')};color:#fff;text-decoration:none;padding:13px 24px;border-radius:6px;font-weight:bold">Review {e(kind)}</a></p>
<p><strong>What to do next</strong><br>1. Sign in using <strong>{e(d.get('recipient'))}</strong>.<br>2. Read all pages and confirm that your details are correct.<br>3. If you agree, select <strong>Review &amp; acknowledge</strong>, type your full name and confirm your consent.</p>
<p>The portal invitation is available until <strong>{e(d.get('expires'))} {e(d.get('deadline_timezone') or '')}</strong>. {e(deadline_note)}</p>
<p>If any information needs correction or you have questions about the terms, please contact HR before acknowledging the document.</p>
<p>We look forward to your contribution to the team.</p><p>Warm regards,<br><strong>HR Team</strong><br>{e(doc.company)}</p>
<p style="font-size:12px;color:#718087;border-top:1px solid #e1e7eb;padding-top:18px">Button not opening? Copy this link into your browser:<br><a href="{e(link)}" style="color:#166b65;word-break:break-all">{e(link)}</a></p>
</td></tr><tr><td style="padding:18px 32px;background:#f8fafb;font-size:11px;line-height:1.6;color:#718087">This message is intended for the named recipient. Your letter is available after sign-in; confidential compensation details are not included in this email.</td></tr></table></div>'''
    return f'{doc.company} | Your {kind} is ready',message


def queue_invitation(doc,d):
    recipient=d.get('recipient')
    if not recipient or not frappe.db.get_value('User',recipient,'enabled'):
        frappe.throw('The recipient login is not enabled. Contact your administrator.')
    if not frappe.db.exists('Email Account',{'enable_outgoing':1,'default_outgoing':1}):
        frappe.throw('Configure a default outgoing email account before sending invitations.')
    subject,message=invitation_email(doc,d)
    previous = frappe.flags.appointment_invitation
    try:
        frappe.flags.appointment_invitation = doc.name
        queued=frappe.sendmail(recipients=[frappe.db.get_value('User',recipient,'email')],subject=subject,message=message,now=False,reference_doctype=LETTER,reference_name=doc.name)
    finally:
        frappe.flags.appointment_invitation = previous
    queue_name = getattr(queued, 'name', None)
    if not isinstance(queue_name, str) or not frappe.db.exists('Email Queue',
            {'name': queue_name, 'reference_doctype': LETTER, 'reference_name': doc.name}):
        frappe.throw('Appointment invitation was not queued. Check outgoing email delivery and retry.')
    d['email_queue']=queue_name
    d.setdefault('email_history',[]).append(dict(queue=queue_name,recipient=recipient,at=now()))


@frappe.whitelist(methods=['POST'])
def resend_invitation(name,revision):
    require_hr()
    if revision is None:frappe.throw('Refresh this letter before resending.')
    doc=load(name,revision);d=data(doc)
    if doc.status!='Awaiting Employee':frappe.throw('Only a letter awaiting employee acknowledgement can be resent.')
    if invitation_expired(d):frappe.throw('This invitation has expired. Create a new letter for the employee.')
    from frappe.utils import time_diff_in_seconds
    if d.get('last_resent_at') and time_diff_in_seconds(now(),d['last_resent_at'])<60:
        frappe.throw('Please wait one minute before resending again.')
    queue_invitation(doc,d);d['last_resent_at']=now()
    return persist(doc,d,'Invitation resent')


@frappe.whitelist(methods=['POST'])
def act(name, revision, action, signature=None, consent=0, reason=None):
    if revision is None:
        frappe.throw('Refresh this letter before continuing.')
    if action == 'approve':
        require_hr()
        frappe.get_doc('Company', company(), for_update=True)
    doc = load(name,revision)
    d = data(doc)
    t = d['template_snapshot']
    label = (t.get('letter_kind') or 'Appointment Letter').lower()
    if action != 'acknowledge' and action != 'decline':
        require_hr()
    if action in ('submit', 'approve') and d.get('offer'):
        from sr_hrms.services.appointment_offer import checked
        checked(doc.employee, d['values']['joining_date'], d['offer'], d['salary_breakup'])
    if action == 'submit' and doc.status == 'Draft':
        validate_ctc(d['values'])
        from sr_hrms.services.appointment_salary import validate_letter
        validate_letter(d.get('salary_breakup'), d['values'])
        _, body_missing = render(t,d['values'])
        _, policy_missing = render(dict(t, body=t.get('policies') or ''),d['values'])
        missing = sorted(set(body_missing + policy_missing))
        if missing:
            labels = {f['key']: escape(f['label']) for f in t.get('letter_fields', [])}
            frappe.throw('Complete these letter details before submitting: '+', '.join(labels.get(key) or key.replace('_',' ').title().replace('Ctc','CTC') for key in missing)+'. Open Edit details, fill them and save.')
        state,current = template_approval(doc,d)
        if state == 'unapproved':
            frappe.throw('Template "'+current['title']+'" is not approved. Open Templates & settings, review its wording, tick the wording approval checkbox and save.')
        if state == 'changed':
            frappe.throw('This template changed after the draft was saved. Open Edit details, save and review the updated preview before submitting.')
        # Only the approval flag/revision can differ here. No terms are silently replaced.
        t = current
        d['template_snapshot'] = current
        d['missing'] = []
        d['hash'] = hashlib.sha256(json.dumps(dict(body=d['body'],policies=d.get('policies',''),values=d['values'],template=t,letterhead=d.get('letterhead_snapshot'),salary_breakup=d.get('salary_breakup')),sort_keys=True).encode()).hexdigest()
        doc.status = 'Pending Approval'
    elif action == 'return' and doc.status == 'Pending Approval':
        d['return_reason'] = clean(reason,'Reason')
        doc.status = 'Draft'
    elif action == 'approve' and doc.status == 'Pending Approval':
        if frappe.session.user != t['signatory']:
            frappe.throw('Only the configured authorized signatory can approve and sign.',frappe.PermissionError)
        if not cint(consent):
            frappe.throw('Explicit consent is required.')
        recipient = frappe.db.get_value('Employee',doc.employee,'user_id')
        if not recipient or not frappe.db.get_value('User',recipient,'enabled'):
            frappe.throw('Link an enabled login account to this Employee before issuing.')
        d.update(company_signature=dict(name=clean(signature,'Signature',limit=200),user=frappe.session.user,at=now(),document_hash=d['hash'],consent=f'I approve these terms and authorize issuing this {label}.'),recipient=recipient,expires=str(add_days(today(),t['expiry_days'])))
        if t.get('letter_kind') == 'Letter of Intent':
            issued_at = d['company_signature']['at']
            deadline = str(get_datetime(issued_at) + timedelta(hours=24))
            d.update(issued_at=issued_at, expires_at=deadline, expires=deadline,
                     deadline_timezone=get_system_timezone(), acceptance_window_hours=24, deadline_wording_version=2)
        doc.status = 'Awaiting Employee'
        from sr_hrms.services.appointment_employee import apply as apply_employee_terms
        frappe.db.savepoint('appointment_issue')
        try:
            apply_employee_terms(doc, d)
            if t.get('email_notifications'):
                queue_invitation(doc,d)
            return persist(doc,d,action.title())
        except Exception:
            frappe.db.rollback(save_point='appointment_issue')
            raise
    elif action in ('acknowledge','decline') and doc.status == 'Awaiting Employee':
        if frappe.session.user != d.get('recipient'):
            frappe.throw('Only the intended employee can respond.',frappe.PermissionError)
        if invitation_expired(d):
            frappe.throw('This signing invitation has expired. Contact HR for a new letter.')
        if action == 'acknowledge':
            if not cint(consent):
                frappe.throw('Explicit consent is required.')
            d['employee_signature'] = dict(name=clean(signature,'Signature',limit=200),user=frappe.session.user,at=now(),consent=f'I have read and accept this {label} using my typed electronic acknowledgement.',document_hash=d['hash'])
            doc.status = 'Completed'
        else:
            d['decline_reason'] = clean(reason,'Reason')
            doc.status = 'Declined'
    elif action == 'cancel' and doc.status not in ('Completed','Cancelled','Declined'):
        d['cancel_reason'] = clean(reason,'Reason')
        doc.status = 'Cancelled'
    else:
        frappe.throw('This action is not available in the current state.')
    return persist(doc,d,action.title())


@frappe.whitelist()
def acknowledgement_evidence(name):
    """Downloadable, permission-scoped record of this exact letter's consent."""
    doc = load(name)
    d = data(doc)
    if doc.status != 'Completed':
        frappe.throw('Evidence is available after both parties acknowledge the letter.')
    employee_signature = d.get('employee_signature') or {}
    if not d.get('company_signature') or employee_signature.get('document_hash') != d.get('hash'):
        frappe.throw('Acknowledgement evidence is incomplete. Contact HR.')
    result = dict(reference=doc.name, status=doc.status, company=doc.company,
        employee=doc.employee, method='Authenticated login, explicit consent and typed acknowledgement',
        document_hash=d['hash'], company_signature=d['company_signature'],
        employee_signature=employee_signature, history=d.get('history', []),
        issued_at=d.get('issued_at') or d['company_signature'].get('at'),
        expires_at=d.get('expires_at'), deadline_timezone=d.get('deadline_timezone'),
        acceptance_window_hours=d.get('acceptance_window_hours'),
        deadline_mode='Exact timestamp' if d.get('expires_at') else 'Legacy date',
        legacy_expiry_date=d.get('expires') if not d.get('expires_at') else None,
        accepted_at=employee_signature.get('at'),
        note='Basic electronic acknowledgement; not an external provider digital-signature certificate.')
    frappe.local.response.filename = 'acknowledgement-' + doc.name + '.json'
    frappe.local.response.filecontent = json.dumps(result, indent=2).encode('utf-8')
    frappe.local.response.type = 'download'
    return result


def legacy_html(doc):
    d = data(doc); t = d['template_snapshot']
    parts = ''.join('<p>'+escape(p).replace('\n','<br>')+'</p>' for p in d['body'].split('\n\n'))
    signatures = ''
    for key, label in [('company_signature','For '+doc.company),('employee_signature','Employee acknowledgement')]:
        s = d.get(key)
        if s:
            signatures += '<section><b>'+escape(label)+'</b><p>'+escape(s['name'])+'<br>'+ (escape(t['signatory_title'])+'<br>' if key=='company_signature' else '')+'<small>'+escape(s['user'])+' • '+escape(s['at'])+'</small></p></section>'
    logo = '<img style="max-width:180px;max-height:65px;display:block;margin-bottom:12px" src="'+t['logo_data']+'">' if t.get('logo_data') else ''
    return '<!doctype html><html><head><meta charset="utf-8"><style>body{font:'+str(t.get('font_size') or 14)+'px/1.65 Arial,sans-serif;color:#20313d;margin:32px}header{border-bottom:3px solid '+t['accent_color']+';padding-bottom:18px}h1{font-size:25px}small{color:#657580}p{white-space:normal;overflow-wrap:anywhere}section{page-break-inside:avoid;margin-top:28px}footer{font-size:10px;word-break:break-all;border-top:1px solid #ddd;margin-top:32px;padding-top:12px}</style></head><body><header>'+logo+'<b>'+escape(doc.company)+'</b><br><small>'+escape(t['company_address']).replace('\n','<br>')+'</small></header><h1>'+escape(t.get('letter_heading') or 'Appointment letter')+'</h1><small>'+escape(doc.status)+' · '+escape(d['values']['issue_date'])+'</small>'+parts+signatures+'<footer>'+escape(t.get('footer_text') or '')+'<br>Reference: '+escape(doc.name)+'<br>Basic electronic acknowledgement · Terms SHA-256: '+escape(d.get('hash','Draft — not issued'))+'</footer></body></html>'


def second_generation_html(doc):
    d = data(doc); t = d['template_snapshot']
    if cint(t.get('layout_version')) < 2:
        return legacy_html(doc)
    def paragraphs(value, headings=False):
        result = []
        for block in value.split('\n\n'):
            first, sep, rest = block.partition('\n')
            if headings and sep:
                result.append('<div class="policy"><h3>'+escape(first)+'</h3><p>'+escape(rest).replace('\n','<br>')+'</p></div>')
            else:
                result.append('<p>'+escape(block).replace('\n','<br>')+'</p>')
        return ''.join(result)
    logo = '<img class="logo" src="'+t['logo_data']+'">' if t.get('logo_data') else ''
    header = '<header><div>'+logo+'<strong>'+escape(doc.company)+'</strong><small>'+escape(t['company_address']).replace('\n','<br>')+'</small></div><span class="tag">PEOPLE &amp; CULTURE</span></header>'
    policies = d.get('policies','')
    signatures = []
    for key,label in [('company_signature','For '+doc.company),('employee_signature','Employee acknowledgement')]:
        sig = d.get(key)
        from sr_hrms.services.appointment_signatory import company_cell
        if key == 'company_signature' and t.get('signatory_image'):
            signatures.append(company_cell(t, sig, label))
        else:
            signatures.append('<td><b>'+escape(label)+'</b><div class="signature">'+escape(sig['name'] if sig else 'Awaiting electronic acknowledgement')+'</div><small>'+escape((t['signatory_title'] if key=='company_signature' else d['values']['employee_name']))+'</small>'+('<small>'+escape(sig['user'])+'<br>'+escape(sig['at'])+'</small>' if sig else '')+'</td>')
    footer = '<footer>'+escape(t.get('footer_text') or 'Private and confidential | '+doc.company)+'<br>Reference: '+escape(doc.name)+'<br><span class="hash">Terms SHA-256: '+escape(d.get('hash','Draft - not issued'))+'</span></footer>'
    employee_code = '' if cint(t.get('hide_employee_code')) else '<span>Employee: '+escape(doc.employee if doc.get('employee') else d['values']['employee_id'])+'</span>'
    meta = '<div class="meta"><b>'+escape(d['values']['employee_name'])+'</b>'+employee_code+'<span>Issued: '+escape(d['values'].get('issue_date') or '-')+' | '+escape(doc.status)+'</span></div>'
    acceptance = 'Acknowledgement applies to this appointment letter and the employment policies on the following page.' if policies else 'Acknowledgement applies to the terms in this appointment letter.'
    first = header+'<div class="eyebrow">YOUR APPOINTMENT</div><h1>'+escape(t.get('letter_heading') or 'Appointment letter')+'</h1>'+meta+paragraphs(d['body'])+'<div class="acceptance">'+acceptance+'</div><table class="signatures"><tr>'+''.join(signatures)+'</tr></table>'+footer
    second = ''
    if policies:
        second = '<article class="sheet policies">'+header+'<div class="eyebrow">ANNEXURE A</div><h1>'+escape(t.get('policies_heading') or 'Employment policies')+'</h1><div class="meta"><b>'+escape(d['values']['employee_name'])+'</b><span>Read together with appointment letter '+escape(doc.name)+'</span></div>'+paragraphs(policies,True)+'<div class="acceptance">These policies form part of the terms presented for your electronic acknowledgement.</div>'+footer+'</article>'
    css = '''*{box-sizing:border-box}body{margin:0;background:#eaf0ef;color:#233d46;font-family:Arial,sans-serif;font-size:FONTpx;line-height:1.55}.sheet{background:white;margin:20px auto;padding:36px 44px;max-width:794px;min-height:1000px;border-top:5px solid ACCENT}header{display:table;width:100%;border-bottom:1px solid #dce5e3;padding-bottom:18px}header>div{display:table-cell}header strong{display:block;font-size:18px}small{display:block;color:#718087;font-size:10px;line-height:1.5}.logo{max-width:175px;max-height:48px;display:block;margin-bottom:6px}.tag{display:table-cell;text-align:right;vertical-align:top;font-size:9px;letter-spacing:1px;color:#718087}.eyebrow{margin-top:24px;font-size:10px;letter-spacing:2px;color:ACCENT;font-weight:bold}h1{font-size:29px;line-height:1.2;margin:8px 0 20px}p{margin:0 0 15px;overflow-wrap:anywhere}.meta{background:#f1f6f5;border-left:3px solid ACCENT;padding:12px 16px;margin-bottom:22px;font-size:11px}.meta span{display:block;color:#63757c;margin-top:2px}.acceptance{padding:12px 0;border-top:1px solid #dce5e3;font-size:11px;color:#63757c;margin-top:20px;page-break-inside:avoid}.signatures{width:100%;table-layout:fixed;margin-top:18px;border-collapse:collapse;page-break-inside:avoid}.signatures td{width:50%;vertical-align:top;padding-right:22px;font-size:12px}.signature{margin:14px 0 5px;color:ACCENT}.policy{page-break-inside:avoid;margin-bottom:15px}.policy h3{font-size:13px;margin:0 0 5px;color:ACCENT}.policy p{font-size:12px;margin:0}footer{margin-top:24px;border-top:1px solid #dce5e3;padding-top:12px;font-size:9px;color:#718087;page-break-inside:avoid}.hash{font-size:8px;word-break:break-all}@media print{body{background:white}.sheet{max-width:none;min-height:0;margin:0;padding:18px 24px 0;border-top-width:4px}.policies{page-break-before:always}}@media screen and (max-width:600px){.sheet{padding:22px;margin:10px;min-height:0}.tag{display:none}h1{font-size:25px}}'''.replace('FONT',str(t.get('font_size') or 14)).replace('ACCENT',t['accent_color'])
    return '<!doctype html><html><head><meta charset="utf-8"><style>'+css+'</style></head><body><article class="sheet">'+first+'</article>'+second+'</body></html>'


def redesigned(doc):
    return cint(data(doc)['template_snapshot'].get('layout_version')) >= 3 or doc.status == 'Draft'


def html(doc):
    markup = second_generation_html(doc)
    if not redesigned(doc):
        return markup
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(markup, 'html.parser')
    is_loi = data(doc)['template_snapshot'].get('letter_kind') == 'Letter of Intent'
    if is_loi:
        # Keep the reference's salary Annexure A distinct from these offer conditions.
        for eyebrow in soup.select('.eyebrow'):
            eyebrow.string = 'EMPLOYMENT OFFER' if 'APPOINTMENT' in eyebrow.get_text() else 'JOINING REQUIREMENTS'
        for meta in soup.select('.policies .meta span'):
            meta.string = 'Read together with letter of intent '+doc.name
        for paragraph in list(soup.select('.sheet > p')):
            lines=paragraph.get_text('\n').split('\n')
            if re.match(r'^\d+\)',lines[0]):
                section=soup.new_tag('div',attrs={'class':'policy'})
                heading=soup.new_tag('h3');heading.string=lines[0];section.append(heading)
                content=soup.new_tag('p');content.string='\n'.join(lines[1:]);section.append(content)
                paragraph.replace_with(section)
        policy_sheet=soup.select_one('.sheet.policies')
        if policy_sheet:
            # Balance the supplied LOI into offer/documents and conditions/acceptance.
            documents=next((p for p in policy_sheet.select('.policy') if re.match(r'^6\)',p.h3.get_text())),None)
            if documents:
                soup.select_one('.sheet .acceptance').insert_before(documents.extract())
            policy_sheet.h1.string='Employment conditions'
            policy_sheet.select_one('.eyebrow').string='POLICIES AND ACCEPTANCE'
            last=soup.select('.sheet')[-1]
            signature=soup.select_one('.signatures')
            if signature:
                signature.select('td')[-1].b.string='Received & accepted by candidate'
                last.footer.insert_before(signature.extract())
            for note in soup.select('.acceptance'):
                note.string='Please review all pages before accepting this Letter of Intent. Confirm your acceptance by email within 24 hours of receipt.'
        details = data(doc)
        if details.get('deadline_wording_version') == 2:
            instruction = ('Accept through the employee portal before ' + details['expires_at'] + ' ' +
                           details['deadline_timezone'] + '. The 24-hour window starts at issue; resending does not extend it.')
            for note in soup.select('.acceptance'):
                note.string = instruction
        for paragraph in soup.select('.policy p'):
            lines=paragraph.get_text('\n').split('\n')
            if any(line.startswith('- ') for line in lines):
                normal='\n'.join(line for line in lines if not line.startswith('- '))
                paragraph.string=normal
                ul=soup.new_tag('ul',attrs={'class':'document-list'})
                for line in lines:
                    if line.startswith('- '):
                        li=soup.new_tag('li');li.string=line[2:];ul.append(li)
                paragraph.insert_after(ul)
    for header in soup.select('header'):
        if header.select_one('.logo') and header.strong:
            header.strong.decompose()
        if header.select_one('.tag'):
            header.select_one('.tag').string = 'PRIVATE & CONFIDENTIAL'
    for paragraph in soup.select('.sheet > p'):
        lines = paragraph.get_text('\n').split('\n')
        if len(lines) > 2 and lines[0].strip() == 'Your appointment details' and all(':' in line for line in lines[1:] if line.strip()):
            table = soup.new_tag('table',attrs={'class':'terms-table'})
            for line in lines[1:]:
                if not line.strip():
                    continue
                label,value = line.split(':',1)
                tr=soup.new_tag('tr');th=soup.new_tag('th');td=soup.new_tag('td')
                th.string=label.strip();td.string=value.strip();tr.extend([th,td]);table.append(tr)
            paragraph.replace_with(table)
    if data(doc).get('salary_breakup'):
        from copy import deepcopy
        from sr_hrms.services.appointment_salary import markup as salary_markup
        sheet = soup.new_tag('article', attrs={'class':'sheet salary-annexure'})
        if soup.select_one('.sheet > header'):
            sheet.append(deepcopy(soup.select_one('.sheet > header')))
        fragment = BeautifulSoup(salary_markup(data(doc)['salary_breakup'], data(doc)['values']['employee_name']), 'html.parser')
        for element in list(fragment.contents):
            sheet.append(element.extract())
        sheet.append(soup.new_tag('footer'))
        soup.body.append(sheet)
        for note in soup.select('.sheet:not(.salary-annexure) .acceptance'):
            note.string = 'Please review all pages. Your acknowledgement covers this letter, its policies and the salary annexure.'
        if soup.select_one('.policies .eyebrow'):
            soup.select_one('.policies .eyebrow').string = 'EMPLOYMENT POLICIES'
    # Each section has one clear heading; omit the redundant uppercase subtitle.
    for subtitle in soup.select('.sheet > .eyebrow'):
        subtitle.decompose()
    total=len(soup.select('.sheet'))
    for i,footer in enumerate(soup.select('.sheet > footer'),1):
        footer.clear()
        footer.append(data(doc)['template_snapshot'].get('footer_text') or 'Private and confidential | '+doc.company)
        footer.append(soup.new_tag('br'))
        footer.append('Reference: '+doc.name+' | Section '+str(i)+' of '+str(total))
    css = soup.new_tag('style')
    css.string = '''
body{background:#e9ecef;color:#253344;line-height:1.6}
.sheet{display:flex;flex-direction:column;min-height:1122px;padding:44px 54px 28px;border-top:0;box-shadow:0 3px 20px #20334412}
.sheet>*{flex-shrink:0}header{padding-bottom:22px;border-bottom:2px solid #253344}.logo{max-width:190px;max-height:58px;margin:0 0 10px}.tag{font-size:8px;letter-spacing:1.4px;vertical-align:middle}
.eyebrow{margin-top:28px;letter-spacing:2.4px;font-size:9px}h1{font-family:Georgia,serif;font-size:34px;font-weight:normal;color:#182b3c;margin:6px 0 24px}
.meta{background:none;border-left:0;border-bottom:1px solid #dce2e8;padding:0 0 17px;margin-bottom:23px}.meta b{font-size:15px}.meta span{font-size:10px}
p{font-size:inherit;margin-bottom:17px}.terms-table{border-collapse:collapse;width:100%;margin:4px 0 22px;page-break-inside:avoid}.terms-table th,.terms-table td{border-bottom:1px solid #e2e7eb;padding:9px 13px;text-align:left;font-size:12px}.terms-table th{background:#f3f5f7;font-weight:normal;width:36%;color:#647383}.terms-table td{font-weight:bold;color:#253344}
.acceptance{font-size:10px;line-height:1.55;margin-top:10px;padding-top:13px}.signatures{margin:18px 0 28px}.signatures td{padding-right:26px}.signature{padding-top:14px;border-top:1px solid #abb7c0;margin-top:24px;font-size:11px}.signatures small{font-size:9px}
.policy{padding-bottom:12px;margin-bottom:14px;border-bottom:1px solid #edf0f2}.policy h3{font-size:13px;margin-bottom:6px;color:#253344}.policy p{font-size:12px;line-height:1.65}
.policy p{white-space:pre-line}.document-list{padding-left:19px;margin:10px 0 0;font-size:12px;line-height:1.65}.document-list li{padding:2px 0}
.salary-table{width:100%;border-collapse:collapse;table-layout:fixed;font-size:11px;margin-bottom:12px}.salary-table th,.salary-table td{padding:6px 9px;border-bottom:1px solid #dce2e8;text-align:right;overflow-wrap:anywhere}.salary-table th:first-child,.salary-table td:first-child{text-align:left;width:48%}.salary-table thead,.salary-group{background:#eef3f7}.salary-table thead{display:table-header-group}.salary-table tr{page-break-inside:avoid}.salary-totals{page-break-inside:avoid}.salary-totals tr:last-child{background:#e8f2ef;font-weight:bold}.salary-note{font-size:10px;line-height:1.5;margin-bottom:10px}.salary-annexure h1{font-size:28px}.salary-annexure .meta{margin-bottom:12px}.salary-annexure{page-break-before:always}.policies h3{page-break-after:avoid}
.sheet>footer{margin-top:auto;padding-top:12px;border-top:1px solid #b8c3cb;color:#7b8791;font-size:9px;line-height:1.6}
@media print{body{background:white}.sheet{display:block;box-shadow:none;min-height:0;max-width:none;margin:0;padding:0;border:0}.sheet>footer{display:none}header{padding-bottom:16px}.eyebrow{margin-top:21px}h1{font-size:31px;margin-bottom:20px}.terms-table th,.terms-table td{padding:7px 12px}.policies{page-break-before:always}}
@media screen and (max-width:600px){.sheet{padding:25px 22px;min-height:1000px}h1{font-size:28px}.terms-table th,.terms-table td{padding:8px;font-size:11px}}
'''
    soup.head.append(css)
    if is_loi:
        compact=soup.new_tag('style')
        compact.string='.sheet{line-height:1.45}.sheet h1{font-size:29px;margin-bottom:14px}.sheet .eyebrow{margin-top:10px}.sheet .meta{padding-bottom:10px;margin-bottom:14px}.sheet>p{margin-bottom:11px}.sheet .policy{padding-bottom:7px;margin-bottom:8px}.sheet .policy h3{margin:0 0 4px}.sheet .policy p,.sheet .document-list{font-size:12px;line-height:1.45}.sheet .document-list{margin-top:6px}.sheet .document-list li{padding:0}.sheet .acceptance{padding-top:7px;margin-top:6px}'
        soup.head.append(compact)
    alignment = data(doc)['template_snapshot'].get('heading_alignment') or 'Left'
    if alignment in ('Left', 'Center', 'Right'):
        headings = [soup.select_one('.sheet > h1'), soup.select_one('.salary-annexure > h1')]
        for heading in headings:
            if heading:
                heading['style'] = heading.get('style', '') + ';text-align:' + alignment.lower() + ';'
    if any(data(doc)['template_snapshot'].get(k) for k in ('letter_fields', 'signature_position', 'signature_section')):
        from sr_hrms.services.appointment_fields import decorate as decorate_fields
        decorate_fields(soup, data(doc))
    from sr_hrms.services.letterheads import decorate
    return decorate(str(soup),data(doc).get('letterhead_snapshot',data(doc)['template_snapshot'].get('letterhead_snapshot')))


def pdf_bytes(doc, without_letterhead=False):
    """Reserve footer space before pagination, then stamp each physical page."""
    if data(doc).get('letterhead_snapshot',data(doc)['template_snapshot'].get('letterhead_snapshot')):
        from sr_hrms.services.letterheads import pdf_bytes as branded_pdf
        return branded_pdf(html(doc),data(doc).get('letterhead_snapshot',data(doc)['template_snapshot'].get('letterhead_snapshot')),without_letterhead,
            (data(doc)['template_snapshot'].get('footer_text') or '')+' | Reference: '+doc.name)
    from frappe.utils.pdf import get_pdf
    options={'page-size':data(doc)['template_snapshot'].get('page_size') or 'A4','disable-javascript':'','disable-local-file-access':''}
    if not redesigned(doc):
        return get_pdf(html(doc),options=options)
    from reportlab.pdfgen import canvas
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from reportlab.lib.colors import HexColor
    from pypdf import PdfReader, PdfWriter
    t=data(doc)['template_snapshot']
    width=612 if options['page-size']=='Letter' else 595.28
    margin=42.52
    style=ParagraphStyle('letter-footer',fontName='Helvetica',fontSize=8,leading=11,textColor=HexColor('#657585'))
    footer=Paragraph(escape(t.get('footer_text') or 'Private and confidential | '+doc.company).replace('\n','<br/>'),style)
    _,footer_height=footer.wrap(width-2*margin,1000)
    reserved=max(68,footer_height+44)
    options.update({'margin-top':'16mm','margin-bottom':str(round(reserved/2.83465,2))+'mm','margin-left':'15mm','margin-right':'15mm'})
    reader=PdfReader(BytesIO(get_pdf(html(doc),options=options)));writer=PdfWriter()
    for i,page in enumerate(reader.pages,1):
        w,h=float(page.mediabox.width),float(page.mediabox.height)
        stream=BytesIO();c=canvas.Canvas(stream,pagesize=(w,h))
        c.setStrokeColor(HexColor('#bdc7ce'));c.setLineWidth(.5);c.line(margin,reserved-8,w-margin,reserved-8)
        footer.wrap(w-2*margin,1000);footer.drawOn(c,margin,reserved-19-footer_height)
        c.setFillColor(HexColor('#7a8791'));c.setFont('Helvetica',7)
        c.drawString(margin,20,'Reference: '+doc.name)
        c.drawRightString(w-margin,20,f'Page {i} of {len(reader.pages)}')
        c.save();page.merge_page(PdfReader(BytesIO(stream.getvalue())).pages[0]);writer.add_page(page)
    out=BytesIO();writer.write(out);return out.getvalue()


@frappe.whitelist()
def preview(name):
    return html(load(name))


@frappe.whitelist()
def pdf(name, without_letterhead=0):
    doc = load(name)
    frappe.local.response.filename = 'Appointment-'+doc.name+'.pdf'
    frappe.local.response.filecontent = pdf_bytes(doc,bool(cint(without_letterhead)))
    frappe.local.response.type = 'pdf'


@frappe.whitelist()
def offer_label_components():
    from sr_hrms.single_company import require_admin
    from sr_hrms.services.appointment_offer import label_components
    require_admin()
    return label_components()


@frappe.whitelist()
def offer_options():
    require_hr()
    from sr_hrms.services.appointment_offer import structures
    return dict(structures=structures(), can_configure=is_admin())


@frappe.whitelist(methods=['POST'])
def offer_assignment(employee, day):
    require_hr()
    from sr_hrms.services.appointment_offer import assignment
    from sr_hrms.services.company_workflows import settings_for
    row = assignment(employee, day)
    config = settings_for(company())
    if row and config and config.assignment_import:
        row.allow_import = True
    return row


@frappe.whitelist(methods=['POST'])
def calculate_offer(employee, day, options):
    require_hr()
    from sr_hrms.services.appointment_offer import calculate
    return calculate(employee, day, frappe.parse_json(options))

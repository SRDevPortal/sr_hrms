"""Joining workflow. Candidate authority comes only from a revocable scoped session."""
import base64
import hashlib
import hmac
import io
import json
import re
import secrets
import shutil
import subprocess
import tempfile
from datetime import timedelta
from contextvars import ContextVar
from pathlib import Path

import frappe
from frappe.utils import add_days, get_datetime, getdate, now_datetime, today, validate_email_address, get_url
from sr_hrms.single_company import is_admin, require_admin, company
from sr_hrms.services import company_workflows as workflows
from sr_hrms.services.joining_schema import FIELDS, REQUIRED, starter_requirements, checklist_snapshot

WRITE = ContextVar('joining_service_write', default=False)
CONVERTING = ContextVar('joining_employee_conversion', default=False)
APP = 'Joining Application'
EDITABLE = {'Draft', 'Changes Requested'}
TERMINAL = {'Rejected', 'Withdrawn', 'Converted'}


def parse(value, default=None):
    return json.loads(value) if isinstance(value, str) else value if value is not None else default


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


def settings():
    return frappe.get_single('Joining Settings')


def required_candidate_fields(doc=None):
    from sr_hrms.services.joining_schema import configured_required
    return configured_required(doc.get('required_fields_snapshot') if doc else None)


def require_hr():
    if not is_admin() and not set(frappe.get_roles()) & {'HR HRO', 'HR Manager HRO'}:
        frappe.throw('Only authorized HR may manage joining.', frappe.PermissionError)


def permitted(doc, user=None, permission_type=None):
    user = user or frappe.session.user
    return bool(company() and doc.company == company() and (is_admin(user) or
        (set(frappe.get_roles(user)) & {'HR HRO', 'HR Manager HRO'})))


def query(user=None):
    user = user or frappe.session.user
    if not company():
        return '1=0'
    condition = '`tabJoining Application`.company=' + frappe.db.escape(company())
    if is_admin(user) or set(frappe.get_roles(user)) & {'HR HRO', 'HR Manager HRO'}:
        return condition
    return condition + ' AND reviewer=' + frappe.db.escape(user) if set(frappe.get_roles(user)) & {'HR HRO', 'HR Manager HRO'} else '1=0'


def guard(doc, method=None):
    from sr_hrms.services.record_lifecycle import deleting
    if method == 'on_trash' and deleting(doc): return
    if not WRITE.get():
        frappe.throw('Use the Joining workspace actions to change this record.', frappe.PermissionError)


def save(doc, event, reason='', candidate=False):
    doc.revision = int(doc.revision or 0) + 1
    token = WRITE.set(True)
    try:
        doc.save(ignore_permissions=True)
        frappe.get_doc(dict(doctype='Joining Review Event', application=doc.name,
            action=event, actor='Candidate' if candidate else ('System' if frappe.session.user == 'Guest' else frappe.session.user),
            reason=reason[:2000], application_status=doc.status)).insert(ignore_permissions=True)
    finally:
        WRITE.reset(token)


def application(name, revision=None):
    require_hr()
    doc = frappe.get_doc(APP, name, for_update=True)
    if not permitted(doc):
        frappe.throw('This application is not assigned to you.', frappe.PermissionError)
    if revision is not None and int(revision) != doc.revision:
        frappe.throw('Application changed. Refresh before trying again.')
    return doc


def enabled():
    config = settings()
    if not config.enabled:
        frappe.throw('Joining invitations are currently disabled.')
    return config


def limited(key, maximum, seconds):
    cache = frappe.cache()
    key = cache.make_key('joining:limit:' + digest(key))
    count = cache.incr(key)
    if count == 1:
        cache.expire(key, seconds)
    if count > maximum:
        frappe.throw('Too many attempts. Please try again later.', frappe.RateLimitExceededError)


def session_doc(session, edit=False):
    enabled()
    limited('session:' + str(getattr(frappe.local, 'request_ip', 'local')), 240, 60)
    auth = frappe.cache().get_value('joining:session:' + digest(session), expires=True)
    if not auth:
        frappe.throw('Your session expired. Verify your invitation again.', frappe.PermissionError)
    maximum = get_datetime(auth.get('absolute_expires_on')) if auth.get('absolute_expires_on') else now_datetime() + timedelta(minutes=session_limits()[1])
    if maximum <= now_datetime():
        frappe.cache().delete_value('joining:session:' + digest(session))
        frappe.throw('Your session expired. Verify your invitation again.', frappe.PermissionError)
    doc = frappe.get_doc(APP, auth['name'], for_update=True)
    if doc.generation != auth['generation'] or doc.revoked or doc.status in TERMINAL or get_datetime(doc.expires_on) <= now_datetime():
        frappe.throw('This invitation is no longer available.', frappe.PermissionError)
    if edit and doc.status not in EDITABLE:
        frappe.throw('Your submission is locked while HR reviews it.')
    auth['absolute_expires_on'] = str(maximum)
    remaining = min(session_limits()[0]*60, int((maximum-now_datetime()).total_seconds()), int((get_datetime(doc.expires_on)-now_datetime()).total_seconds()))
    frappe.cache().set_value('joining:session:' + digest(session), auth, expires_in_sec=max(1,remaining))
    return doc


def session_limits():
    config=settings()
    idle=max(5,min(240,int(config.get('candidate_idle_minutes') or 60)))
    maximum=max(idle,min(1440,int(config.get('candidate_max_minutes') or 480)))
    return idle,maximum


@frappe.whitelist(allow_guest=True, methods=['POST'])
def invitation_status(token):
    enabled()
    limited('invitation-status:' + str(getattr(frappe.local,'request_ip','local')),60,60)
    row=frappe.db.get_value(APP,{'token_hash':digest(token)},['revoked','status','expires_on'],as_dict=True)
    if not row or row.revoked or row.status in TERMINAL:
        return {'available':False,'message':'This invitation is no longer available. Ask HR for a new invitation and use the latest email.'}
    if not row.expires_on or get_datetime(row.expires_on)<=now_datetime():
        return {'available':False,'message':'This joining invitation has expired. Ask HR to resend it. Previously saved details remain with HR.'}
    return {'available':True}


@frappe.whitelist(allow_guest=True, methods=['POST'])
def keep_alive(session):
    session_doc(session)
    return {'active':True}


def view(doc, candidate=False):
    from sr_hrms.services.gender_options import joining_choices
    data = dict(name=doc.name, candidate_name=doc.candidate_name, email=doc.email,
        status=doc.status, category=doc.category, joining_date=doc.joining_date,
        department=doc.department, designation=doc.designation, reviewer=doc.reviewer,
        revision=doc.revision, expires_on=doc.expires_on, revoked=doc.revoked,
        employee=doc.employee, feedback=doc.feedback,
        details=parse(doc.details, {}), documents=[i for i in parse(doc.documents, []) if i.get('code') != 'physical_photos'],
        genders=joining_choices(), required_fields=required_candidate_fields(doc),
        upload_limit_mb=settings().upload_limit_mb or 10)
    if doc.get('workflow_snapshot'):
        data['agreements'] = workflows.read(doc).get('agreements', [])
        data['assigned_checklist'] = doc.template
        for row in data['agreements']:
            if row.get('signed'):
                row['receipt'] = workflows.signed_copy(row)
    for item in data['documents']:
        # Never expose storage URLs, internal scan paths or other applicants' IDs.
        for version in item.get('versions', []):
            version.pop('file_url', None)
    if not candidate:
        data.update(delivery_status=invitation_delivery(doc), internal_notes=doc.internal_notes,
            events=frappe.get_all('Joining Review Event', filters={'application': doc.name},
                fields=['action', 'actor', 'reason', 'application_status', 'creation'], order_by='creation desc', limit=100))
    return data


def scanning_required():
    return bool(settings().get('require_virus_scan'))


def scanner_ready():
    """An installed binary alone does not mean its signatures are usable."""
    scanner = shutil.which('clamscan')
    if not scanner:
        return False
    try:
        with tempfile.NamedTemporaryFile() as probe:
            probe.write(b'Joining scanner readiness check\n')
            probe.flush()
            result = subprocess.run([scanner, '--no-summary', probe.name],
                capture_output=True, timeout=60)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@frappe.whitelist()
def scanner_status():
    """Report whether optional scanning is required and available."""
    require_hr()
    if not scanning_required():
        return {'ready': True, 'required': False, 'scanning_enabled': False}
    cache = frappe.cache()
    key = 'joining:scanner-health:v2'
    result = cache.get_value(key, expires=True)
    if result is None:
        result = {'ready': scanner_ready(), 'required': True, 'scanning_enabled': True}
        cache.set_value(key, result, expires_in_sec=60)
    return result


def invitation_delivery(doc):
    queue=doc.get('invitation_email_queue')
    if queue:
        state=frappe.db.get_value('Email Queue',queue,'status')
        return {'Not Sent':'Queued','Error':'Failed'}.get(state,state) if state else 'Queue missing'
    if doc.delivery_status=='Not Sent':return 'Not Sent'
    # Old records have no stored queue ID. Match the invitation MIME subject,
    # not OTP/review messages which share the same application reference.
    from email import message_from_string
    from email.header import decode_header,make_header
    rows=frappe.get_all('Email Queue',filters={'reference_doctype':APP,'reference_name':doc.name},fields=['status','message'],order_by='creation desc',limit_page_length=20)
    for row in rows:
        subject=str(make_header(decode_header(message_from_string(row.message or '').get('Subject',''))))
        if subject.startswith('Welcome to ') and subject.endswith(' | Complete your joining details'):
            return {'Not Sent':'Queued','Error':'Failed'}.get(row.status,row.status)
    return 'Queue missing' if doc.delivery_status == 'Queued' else doc.delivery_status



@frappe.whitelist()
def overview(start=0,page_length=25,search=None,status=None):
    require_hr()
    config=settings()
    start=max(0,int(start or 0));page_length=max(1,min(100,int(page_length or 25)))
    from sr_hrms.services.record_lifecycle import visible_filters
    filters = visible_filters(APP, {'company': company()})
    counts=frappe.get_list(APP,filters=filters,fields=['status','count(name) as total'],group_by='status',limit_page_length=0)
    stats={'total':sum(x.total for x in counts),'review':sum(x.total for x in counts if x.status in ('Submitted','Resubmitted','Under Review')),'approved':sum(x.total for x in counts if x.status=='Approved'),'converted':sum(x.total for x in counts if x.status=='Converted')}
    if status:filters['status']=status
    args={}
    if search:
        term='%'+str(search).strip()[:140]+'%'
        args['or_filters']={'candidate_name':['like',term],'email':['like',term],'name':['like',term]}
    total=frappe.get_list(APP,filters=filters,fields=['count(name) as total'],**args)[0].total
    rows=frappe.get_list(APP,filters=filters,fields=['name','candidate_name','email','status','category','joining_date','reviewer','delivery_status','revoked','expires_on','employee','invitation_email_queue'],order_by='modified desc,name desc',limit_start=start,limit_page_length=page_length,**args)
    for row in rows:row.delivery_status=invitation_delivery(row)
    templates = frappe.get_all('Joining Checklist Template', fields=['name', 'title'], filters={'enabled': 1})
    return dict(rows=rows,total=total,start=start,page_length=page_length,stats=stats, templates=templates, admin=(is_admin() or 'HR HRO' in frappe.get_roles()), manage=True, enabled=config.enabled,
        scanner_ready=None, email_ready=bool(frappe.db.exists('Email Account', {'enable_outgoing':1, 'default_outgoing':1})), fields=FIELDS,
        company=company(), settings={k:config.get(k) for k in
            ('invitation_days','upload_limit_mb','reminder_days','policy_reviewed')})


@frappe.whitelist()
def get_application(name):
    return view(application(name))


@frappe.whitelist(methods=['POST'])
def create_invitation(values):
    require_hr()
    # Preparing a draft is safe even while invitation delivery is disabled.
    values = parse(values)
    email = validate_email_address(str(values.get('email', '')).strip().lower(), throw=True)
    if not email or not values.get('candidate_name') or not values.get('joining_date'):
        frappe.throw('Candidate name, email and joining date are required.')
    if not company():
        frappe.throw('Configure the HRMS company first.')
    # Lock company to serialize duplicate invitations for the same contact.
    frappe.get_doc('Company', company(), for_update=True)
    if frappe.db.exists(APP, {'email': email, 'status': ['not in', list(TERMINAL)]}):
        frappe.throw('An open joining application already exists for this email.')
    selected, snapshot = workflows.prepare(company(), dict(values, email=email))
    template = frappe.get_doc('Joining Checklist Template', selected)
    if not template.enabled:
        frappe.throw('Choose an enabled checklist template.')
    reviewer = values.get('reviewer') or frappe.session.user
    if not frappe.db.get_value('User', reviewer, 'enabled') or not (is_admin(reviewer) or set(frappe.get_roles(reviewer)) & {'HR HRO', 'HR Manager HRO'}):
        frappe.throw('Assign an enabled HR reviewer.')
    category = values.get('category', 'Fresher')
    if category not in ('Fresher', 'Experienced'):
        frappe.throw('Choose Fresher or Experienced.')
    from sr_hrms.services.joining_schema import configured_required
    items = checklist_snapshot(parse(template.requirements, []), category)
    doc = frappe.get_doc(dict(doctype=APP, company=company(), candidate_name=values['candidate_name'],
        email=email, category=category, joining_date=getdate(values['joining_date']),
        department=values.get('department'), designation=values.get('designation'), reviewer=reviewer,
        template=template.name, status='Draft', details='{}', documents=json.dumps(items),
        required_fields_snapshot=json.dumps(configured_required(template.get('required_candidate_fields'))),
        generation=0, delivery_status='Not Sent'))
    if snapshot:
        doc.workflow_snapshot = snapshot
    save(doc, 'Invitation created')
    return view(doc)


@frappe.whitelist(methods=['POST'])
def send_invitation(name, revision):
    enabled()
    if not frappe.flags.in_test and not frappe.db.exists('Email Account', {'enable_outgoing':1, 'default_outgoing':1}):
        frappe.throw('Configure a default outgoing Email Account before sending invitations.')
    doc = application(name, revision)
    if doc.status in TERMINAL:
        frappe.throw('This application is closed.')
    token = secrets.token_urlsafe(32)
    doc.token_hash = digest(token)
    doc.generation = int(doc.generation or 0) + 1
    doc.revoked = 0
    doc.expires_on = add_days(now_datetime(), settings().invitation_days or 7)
    # Fragment is not transmitted in HTTP GET/referrer or access logs.
    # A configured public base URL is authoritative. Frappe get_url can append
    # the bench's internal webserver_port when generating background emails.
    from sr_hrms.services.public_links import public_url
    url = public_url('/join') + '#' + token
    from sr_hrms.services.joining_email import invitation
    from sr_hrms.services.company_branding import display_name
    queued = frappe.sendmail(recipients=[doc.email], subject='Welcome to ' + display_name(doc.company) + ' | Complete your joining details',
        message=invitation(doc, url),
        reference_doctype=APP, reference_name=doc.name, now=False)
    queue_name=getattr(queued,'name',None)
    if not isinstance(queue_name,str) or not frappe.db.exists('Email Queue', {
        'name': queue_name, 'reference_doctype': APP, 'reference_name': doc.name,
    }):
        frappe.throw('Invitation was not queued. Email sending may be disabled. Check the outgoing email setup and try again.')
    doc.invitation_email_queue=queue_name
    doc.delivery_status = 'Queued'
    save(doc,'Invitation queued')
    return view(doc)


@frappe.whitelist(allow_guest=True, methods=['POST'])
def request_code(token):
    enabled()
    limited('otp-ip:' + str(getattr(frappe.local, 'request_ip', 'local')), 15, 600)
    limited('otp-token:' + digest(token), 3, 600)
    name = frappe.db.get_value(APP, {'token_hash': digest(token), 'revoked': 0}, 'name')
    if name:
        doc = frappe.get_doc(APP, name, for_update=True)
        if doc.expires_on and get_datetime(doc.expires_on) > now_datetime() and doc.status not in TERMINAL:
            code = str(secrets.randbelow(1000000)).zfill(6)
            from sr_hrms.services.joining_email import verification
            queued=frappe.sendmail(recipients=[doc.email], subject='Your joining verification code',
                message=verification(code), now=False,
                reference_doctype=APP, reference_name=doc.name)
            queue_name=getattr(queued,'name',None)
            if not isinstance(queue_name,str) or not frappe.db.exists('Email Queue',{'name':queue_name,'reference_doctype':APP,'reference_name':doc.name}):
                frappe.throw('Verification email could not be queued. Please contact HR or try again shortly.')
            # A queue failure must not invalidate a previously delivered code.
            frappe.cache().set_value('joining:otp:' + digest(token),
                dict(hash=digest(code), name=name, generation=doc.generation), expires_in_sec=600)
    return {'message': 'If your invitation is valid, a verification code will arrive at your invited email.'}


@frappe.whitelist(allow_guest=True, methods=['POST'])
def verify_code(token, code):
    enabled()
    limited('verify:' + digest(token), 5, 600)
    key = 'joining:otp:' + digest(token)
    auth = frappe.cache().get_value(key, expires=True)
    if not auth or not hmac.compare_digest(auth['hash'], digest(code)):
        frappe.throw('Invalid or expired verification code.', frappe.PermissionError)
    doc = frappe.get_doc(APP, auth['name'], for_update=True)
    if doc.revoked or doc.generation != auth['generation'] or doc.status in TERMINAL or get_datetime(doc.expires_on) <= now_datetime():
        frappe.throw('Invitation expired or revoked.', frappe.PermissionError)
    # Recheck under the application lock to prevent consuming one OTP twice.
    current = frappe.cache().get_value(key, expires=True)
    if not current or not hmac.compare_digest(current['hash'], digest(code)):
        frappe.throw('Verification code already used.', frappe.PermissionError)
    frappe.cache().delete_value(key)
    session = secrets.token_urlsafe(32)
    frappe.cache().set_value('joining:session:' + digest(session),
        dict(name=doc.name, generation=doc.generation, absolute_expires_on=str(now_datetime()+timedelta(minutes=session_limits()[1]))), expires_in_sec=session_limits()[0]*60)
    save(doc, 'Candidate verified access', candidate=True)
    return dict(session=session, application=view(doc, True))


@frappe.whitelist(allow_guest=True, methods=['POST'])
def candidate_view(session, token=None):
    doc = session_doc(session)
    if token is not None and not hmac.compare_digest(digest(token), doc.token_hash or ''):
        frappe.throw('Verify this invitation to continue.', frappe.PermissionError)
    return view(doc, True)


def candidate_field_error(field, message):
    """Expose a stable field path alongside the normal Frappe validation message."""
    frappe.local.response['joining_field_errors'] = {field: message}
    frappe.throw(message)


def clean_details(values, draft=False):
    values = parse(values, {})
    if not isinstance(values, dict) or set(values) - set(FIELDS):
        frappe.throw('Unexpected candidate fields.')
    from sr_hrms.services.joining_employee import TABLES
    data = {k:str(v or '').strip() for k,v in values.items() if k not in TABLES}
    for key,(_,allowed) in TABLES.items():
        if key not in values: continue
        rows=values[key]
        if not isinstance(rows,list) or len(rows)>20:
            frappe.throw('Enter up to 20 structured records for '+FIELDS[key]+'.')
        data[key]=[]
        for row_index, row in enumerate(rows):
            if not isinstance(row,dict) or set(row)-set(allowed): frappe.throw('Unexpected history fields.')
            cleaned={k:str(v or '').strip() for k,v in row.items()}
            for field, value in cleaned.items():
                if len(value)>500: candidate_field_error(f'{key}.{row_index}.{field}', 'History answers must be under 500 characters.')
            if not any(cleaned.values()): continue
            required=('qualification','institution') if key=='education_rows' else ('employer','designation','from_date','to_date')
            if not draft:
                for field in required:
                    if not cleaned.get(field): candidate_field_error(f'{key}.{row_index}.{field}', 'Complete required fields in '+FIELDS[key]+'.')
            if key=='education_rows':
                for year in ('from_year','to_year'):
                    if cleaned.get(year) and (not re.fullmatch(r'\d{4}',cleaned[year]) or not 1900<=int(cleaned[year])<=getdate(today()).year+10): candidate_field_error(f'{key}.{row_index}.{year}', 'Enter a valid education year.')
                if cleaned.get('from_year') and cleaned.get('to_year') and cleaned['from_year']>cleaned['to_year']: candidate_field_error(f'{key}.{row_index}.to_year', 'Education start year must precede end year.')
            elif cleaned.get('from_date') and cleaned.get('to_date') and getdate(cleaned['from_date'])>getdate(cleaned['to_date']): candidate_field_error(f'{key}.{row_index}.to_date', 'Employment start date must precede end date.')
            data[key].append(cleaned)
    for key, value in data.items():
        if isinstance(value, str) and len(value) > 4000:
            candidate_field_error(key, 'Each answer must be under 4,000 characters.')
    if data.get('date_of_birth') and getdate(data['date_of_birth']) >= getdate(today()):
        candidate_field_error('date_of_birth', 'Date of birth must be in the past.')
    from sr_hrms.services.gender_options import joining_choices
    if data.get('gender') and data['gender'] not in joining_choices():
        candidate_field_error('gender', 'Select a supported gender option.')
    for key in ('pin_code', 'permanent_pin_code'):
        if data.get(key) and not re.fullmatch(r'\d{6}', data[key]):
            candidate_field_error(key, FIELDS[key] + ' must contain six digits.')
    for key,pattern in (('pan_number',r'[A-Z]{5}[0-9]{4}[A-Z]'),('aadhaar_number',r'[2-9][0-9]{11}'),('uan',r'[0-9]{12}'),('pf_member_id',r'[A-Z0-9/-]{5,30}'),('esic_ip_number',r'[0-9]{10,17}')):
        if data.get(key):
            data[key]=re.sub(r'\s+','',data[key]).upper()
            if not re.fullmatch(pattern,data[key]): candidate_field_error(key, 'Enter a valid '+FIELDS[key]+'.')
    for key,choices in (('marital_status',('Single','Married','Divorced','Widowed','Prefer not to say')),('blood_group',('A+','A-','B+','B-','AB+','AB-','O+','O-','Unknown'))):
        if data.get(key) and data[key] not in choices: candidate_field_error(key, 'Choose a valid '+FIELDS[key]+'.')
    for field in ('mobile_no','alternate_mobile_no','emergency_phone','relative_phone'):
        if data.get(field) and not re.fullmatch(r'[+()\d\s-]{7,20}', data[field]):
            candidate_field_error(field, 'Enter a valid ' + FIELDS[field] + '.')
    if data.get('ifsc_code') and not re.fullmatch(r'[A-Z]{4}0[A-Z0-9]{6}', data['ifsc_code'].upper()):
        candidate_field_error('ifsc_code', 'Enter a valid IFSC.')
    if data.get('relative_aadhaar') and not re.fullmatch(r'\d{12}', data['relative_aadhaar']):
        candidate_field_error('relative_aadhaar', 'Blood relative Aadhaar ID must contain 12 digits.')
    if data.get('bank_account_number') and not re.fullmatch(r'\d{6,20}', data['bank_account_number']):
        candidate_field_error('bank_account_number', 'Account number must contain 6–20 digits.')
    return data


@frappe.whitelist(allow_guest=True, methods=['POST'])
def candidate_save(session, revision, details):
    doc = session_doc(session, edit=True)
    updated = clean_details(details, draft=True)
    previous = parse(doc.details, {})
    if updated == previous:
        return view(doc, True)
    if int(revision) != doc.revision:
        frappe.throw('Your application changed. Reload before saving.')
    if updated != previous:
        items = parse(doc.documents, [])
        for item in items:
            if item['code'] in ('bank','relative') and item['status'] == 'Verified':
                item.update(status='Under Review', verified_by=None, verified_on=None)
        doc.documents = json.dumps(items)
    doc.details = json.dumps(updated)
    save(doc, 'Candidate saved details', candidate=True)
    return view(doc, True)


def scan_content(content, filename):
    extension = Path(filename).suffix.lower()
    if extension not in ('.pdf','.jpg','.jpeg','.png'):
        frappe.throw('Upload a PDF, JPEG or PNG file.')
    if extension == '.pdf':
        if not content.startswith(b'%PDF-'):
            frappe.throw('This file is not a valid PDF.')
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted or len(reader.pages) > 100:
                frappe.throw('Use an unencrypted PDF with at most 100 pages.')
        except frappe.ValidationError:
            raise
        except Exception:
            frappe.throw('Unable to read this PDF.')
    else:
        from PIL import Image
        try:
            image = Image.open(io.BytesIO(content))
            if image.format not in ('JPEG', 'PNG'):
                raise ValueError()
            image.verify()
        except Exception:
            frappe.throw('This image is invalid.')
    if not scanning_required():
        return
    scanner = shutil.which('clamscan')
    if not scanner:
        frappe.throw('Document scanner is unavailable. HR must configure it before uploads.')
    with tempfile.NamedTemporaryFile(suffix=extension) as handle:
        handle.write(content)
        handle.flush()
        try:
            result = subprocess.run([scanner, '--no-summary', handle.name], capture_output=True, timeout=60)
        except subprocess.TimeoutExpired:
            frappe.throw('Document scanner timed out. Please retry later.')
        if result.returncode != 0:
            frappe.throw('File could not pass the security scan. Contact HR if this persists.')


@frappe.whitelist(allow_guest=True, methods=['POST'])
def upload(session, revision, code, filename, content):
    doc = session_doc(session, True)
    if int(revision) != doc.revision:
        frappe.throw('Refresh this application before uploading.')
    return store_upload(doc, code, filename, content, candidate=True)


@frappe.whitelist(methods=['POST'])
def hr_upload(name, revision, code, filename, content):
    doc = application(name, revision)
    if doc.status not in ('Under Review','Approved','Converted'):
        frappe.throw('Start review before collecting documents.')
    item = next((i for i in parse(doc.documents, []) if i['code'] == code), None)
    if doc.status in ('Approved','Converted') and (not item or (item['stage'] != 'Joining' and not item.get('correction_pending'))):
        frappe.throw('Only deferred joining documents may be collected after approval.')
    return store_upload(doc, code, filename, content, candidate=False)


def store_upload(doc, code, filename, content, candidate):
    items = parse(doc.documents, [])
    item = next((i for i in items if i['code'] == code), None)
    if not item or code == 'physical_photos' or item['status'] in ('Verified','Waived','Not Applicable'):
        frappe.throw('This checklist item cannot be uploaded.')
    if candidate and doc.status=='Changes Requested' and item['status']!='Rejected':
        frappe.throw('HR has not requested a replacement for this document.')
    limit = min(int(settings().upload_limit_mb or 10), 20) * 1024 * 1024
    if len(content) > limit * 1.4:
        frappe.throw('File exceeds the configured upload limit.')
    try:
        raw = base64.b64decode(content, validate=True)
    except Exception:
        frappe.throw('Invalid file encoding.')
    if not raw or len(raw) > limit:
        frappe.throw('File is empty or too large.')
    if sum(len(i.get('versions', [])) for i in items) >= 80:
        frappe.throw('Application upload limit reached. Contact HR.')
    if sum(v.get('bytes', 0) for i in items for v in i.get('versions', [])) + len(raw) > 100 * 1024 * 1024:
        frappe.throw('This application has reached its 100 MB document quota. Contact HR.')
    scan_content(raw, filename)
    from sr_hrms.services.joining_files import create_private
    upload_token=WRITE.set(True)
    try:
        file = create_private(raw, filename, APP, doc.name, field='documents', label=item.get('label') or code)
    finally:
        WRITE.reset(upload_token)
    item.setdefault('versions', []).append(dict(file=file.name, filename=Path(filename).name[:100],
        uploaded_on=str(now_datetime()), scan='Clean', bytes=len(raw)))
    item.update(status='Uploaded', verified_by=None, verified_on=None, reason='',correction_open=False)
    doc.documents = json.dumps(items)
    save(doc, ('Candidate' if candidate else 'HR') + ' uploaded ' + code, candidate=candidate)
    return view(doc, candidate)


@frappe.whitelist(allow_guest=True, methods=['POST'])
def candidate_exception(session, revision, code, reason):
    doc = session_doc(session, True)
    if int(revision) != doc.revision or not str(reason).strip():
        frappe.throw('Refresh and provide a reason.')
    items = parse(doc.documents, [])
    item = next((i for i in items if i['code'] == code), None)
    if not item or item['status'] in ('Verified','Not Applicable','Waived'):
        frappe.throw('This item cannot be changed.')
    if item.get('required') and not item.get('waivable'):
        candidate_field_error('document.' + code, item['label'] + ': this mandatory document cannot be replaced by an explanation.')
    item.update(candidate_reason=str(reason)[:2000])
    doc.documents = json.dumps(items)
    save(doc, 'Candidate requested exception: ' + code, candidate=True)
    return view(doc, True)


@frappe.whitelist(allow_guest=True, methods=['POST'])
def submit(session, revision):
    doc = session_doc(session)
    if doc.status in ('Submitted','Resubmitted'):
        return view(doc,True)
    if doc.status not in EDITABLE:
        frappe.throw('Your submission is locked while HR reviews it.')
    if int(revision) != doc.revision:
        frappe.throw('Refresh before submitting.')
    details = clean_details(parse(doc.details, {}))
    field_errors = {k: 'Enter ' + FIELDS[k] + '.' for k in required_candidate_fields(doc) if not details.get(k)}
    from sr_hrms.services.joining_evidence import errors
    field_errors.update(errors(doc.name, parse(doc.documents, []), details, 'submit', doc.category))
    if field_errors:
        frappe.local.response['joining_field_errors'] = field_errors
        frappe.throw('Complete these items before submitting: ' + '; '.join(field_errors.values()))
    if doc.get("workflow_snapshot"):
        workflows.require_signed(doc)
    doc.status = 'Resubmitted' if doc.status == 'Changes Requested' else 'Submitted'
    save(doc, 'Candidate submitted', candidate=True)
    notify_reviewer(doc)
    return view(doc, True)


def notify_reviewer(doc):
    # Notification failure must not roll back a completed candidate submission.
    frappe.db.savepoint('joining_notification')
    try:
        from sr_hrms.services.people_notifications import send_once
        send_once(f'joining-review:{doc.name}:{doc.revision}', doc.reviewer,
            'Joining application ready for review',
            'An assigned joining application awaits review in the HRMS Joining workspace.',
            doc, send_email=False)
        return True
    except Exception:
        frappe.db.rollback(save_point='joining_notification')
        save(doc, 'Reviewer notification failed', 'Application remains in the review queue. Check the in-app notification service.')
        return False


@frappe.whitelist(allow_guest=True, methods=['POST'])
def download(name, code, version=-1, session=None):
    doc = session_doc(session) if session else application(name)
    if doc.name != name:
        frappe.throw('Access denied.', frappe.PermissionError)
    item = next((i for i in parse(doc.documents, []) if i['code'] == code), None)
    if not item or not item.get('versions'):
        frappe.throw('Document not found.')
    try:
        index = int(str(version))
    except (TypeError, ValueError):
        frappe.throw('Choose a valid document version.')
    if index < -1 or index >= len(item['versions']):
        frappe.throw('Document version not found.')
    file = frappe.get_doc('File', item['versions'][index]['file'])
    if file.attached_to_doctype != APP or file.attached_to_name != doc.name or not file.is_private:
        frappe.throw('Document access denied.', frappe.PermissionError)
    frappe.local.response.filename = 'joining-document' + Path(file.file_name).suffix
    frappe.local.response.filecontent = file.get_content()
    frappe.local.response.type = 'download'


@frappe.whitelist(methods=['POST'])
def review(name, revision, action, code=None, reason='', value=None):
    doc = application(name, revision)
    reason = str(reason or '').strip()
    if action == 'revoke':
        doc.revoked = 1
        doc.generation += 1
    elif action == 'assign':
        require_hr()
        if not frappe.db.get_value('User', value, 'enabled') or not (is_admin(value) or set(frappe.get_roles(value)) & {'HR HRO','HR Manager HRO'}):
            frappe.throw('Choose an enabled HR reviewer.')
        doc.reviewer = value
    else:
        if doc.status in TERMINAL and not (doc.status == 'Converted' and action in ('photos','verify','reject_item','waive','not_applicable')):
            frappe.throw('This application is closed.')
        if action == 'start':
            if doc.status not in ('Submitted','Resubmitted'):
                frappe.throw('Candidate must submit first.')
            doc.status = 'Under Review'
        elif action in ('verify','reject_item','waive','not_applicable','photos'):
            early_exception = doc.status in EDITABLE and action in ('waive','not_applicable')
            if doc.status not in ('Under Review','Approved','Converted') and not early_exception:
                frappe.throw('Start review first.')
            items = parse(doc.documents, [])
            item = next((i for i in items if i['code'] == code), None)
            if not item:
                frappe.throw('Unknown requirement.')
            if doc.status in ('Approved','Converted') and item['stage'] != 'Joining' and not item.get('correction_pending'):
                frappe.throw('Only deferred joining items can change after approval.')
            if action in ('waive','not_applicable'):
                require_hr()
                if early_exception and not item.get('candidate_reason'):
                    frappe.throw('The candidate must request an exception before HR can decide it on a draft.')
                if not reason or (item['required'] and not item.get('waivable')):
                    frappe.throw('This requirement cannot be waived, or a reason is missing.')
            if action == 'reject_item' and not reason:
                frappe.throw('Explain what the candidate must correct.')
            if action == 'photos':
                if code != 'physical_photos' or str(value) not in ('0', '1', '2', '3', '4'):
                    frappe.throw('Enter a received count between 0 and 4.')
                item['received_count'] = int(value)
                item['status'] = 'Verified' if int(value) == 4 else 'Missing'
            else:
                if action == 'verify':
                    data = parse(doc.details, {})
                    from sr_hrms.services.joining_evidence import enforce
                    enforce(doc.name, [dict(item, status='Uploaded' if item.get('versions') else 'Missing')], data, 'verify', doc.category)
                item['status'] = {'verify':'Verified','reject_item':'Rejected','waive':'Waived','not_applicable':'Not Applicable'}[action]
                if action=='verify': item.update(correction_pending=False,correction_open=False)
            item.update(reason=reason, verified_by=frappe.session.user, verified_on=str(now_datetime()))
            doc.documents = json.dumps(items)
        elif action == 'corrections':
            if doc.status != 'Under Review' or not reason:
                frappe.throw('Start review and explain the corrections needed.')
            doc.status, doc.feedback = 'Changes Requested', reason
        elif action == 'approve':
            if doc.get("workflow_snapshot"):
                workflows.require_signed(doc)
            if doc.status != 'Under Review':
                frappe.throw('Start review before approval.')
            details = clean_details(parse(doc.details, {}))
            missing = {key:'Enter ' + FIELDS[key] + '.' for key in required_candidate_fields(doc) if not details.get(key)}
            if missing:
                frappe.local.response['joining_field_errors'] = missing
                frappe.throw('Complete required candidate details: ' + '; '.join(missing.values()))
            from sr_hrms.services.joining_evidence import enforce
            enforce(doc.name, parse(doc.documents, []), details, 'approve', doc.category)
            doc.status = 'Approved'
        elif action == 'withdraw_approval':
            require_hr()
            if doc.status != 'Approved' or not reason:
                frappe.throw('Approval and a withdrawal reason are required.')
            doc.status = 'Under Review'
        elif action in ('reject','withdraw'):
            if not reason:
                frappe.throw('A reason is required.')
            doc.status = 'Rejected' if action == 'reject' else 'Withdrawn'
            doc.feedback, doc.revoked = reason, 1
        else:
            frappe.throw('Unknown action.')
    save(doc, action, reason)
    if action in ('corrections','approve','reject'):
        notify_candidate(doc)
    return view(doc)


def notify_candidate(doc):
    if not frappe.db.exists('Email Account', {'enable_outgoing':1, 'default_outgoing':1}):
        save(doc, 'Candidate notification unavailable', 'Configure outgoing email. Review decision was saved.')
        return
    frappe.db.savepoint('joining_candidate_mail')
    try:
        frappe.sendmail(recipients=[doc.email], subject='Your joining application has an update',
            message='HR has updated your joining application. Open your original invitation to review the update, or contact HR if the link has expired.', now=False)
    except Exception:
        frappe.db.rollback(save_point='joining_candidate_mail')
        save(doc, 'Candidate notification failed', 'Review decision was saved. Check Email Queue.')


@frappe.whitelist(methods=['POST'])
def conversion_preview(name, existing_employee=None):
    doc = application(name)
    require_hr()
    data = parse(doc.details, {})
    contacts = {field:doc.email.strip().lower() for field in
        ('personal_email', 'company_email', 'custom_sr_login_email', 'user_id')}
    matches = frappe.get_all('Employee', or_filters=dict(contacts, employee_name=doc.candidate_name),
        filters={'company':doc.company}, fields=['name','employee_name','personal_email','status'], limit=20)
    result=dict(details=data,matches=matches,note='Approved details fill blank Employee fields. Review differences before replacing existing values. New employees remain Pending Onboarding.')
    if existing_employee:
        from sr_hrms.services import employee_repository as employees
        from sr_hrms.services.joining_employee import comparison
        employee=employees.get_doc(existing_employee)
        if employee.company!=doc.company: frappe.throw('Employee is outside this company.',frappe.PermissionError)
        result.update(conflicts=comparison(employee,dict(clean_details(data),personal_email=doc.email)),employee_modified=str(employee.modified))
    return result


@frappe.whitelist(methods=['POST'])
def convert(name, revision, employee_code=None, existing_employee=None, overwrite_fields=None, employee_modified=None):
    require_hr()
    doc = application(name)
    if doc.status == 'Converted':
        return view(doc)
    if int(revision) != doc.revision or doc.status != 'Approved':
        frappe.throw('Refresh and approve the current application before conversion.')
    frappe.get_doc('Company', doc.company, for_update=True)
    if doc.get("workflow_snapshot"):
        workflows.require_signed(doc)
    data = clean_details(parse(doc.details, {}))
    missing = {key:'Enter ' + FIELDS[key] + '.' for key in required_candidate_fields(doc) if not data.get(key)}
    if missing:
        frappe.local.response['joining_field_errors'] = missing
        frappe.throw('Complete required candidate details: ' + '; '.join(missing.values()))
    from sr_hrms.services.joining_evidence import enforce
    enforce(doc.name, parse(doc.documents, []), data, 'convert', doc.category)
    if existing_employee:
        employee = frappe.get_doc('Employee', existing_employee, for_update=True)
        if employee.company != doc.company or employee.status == 'Left':
            frappe.throw('Choose an eligible employee from this company.')
        if frappe.db.exists(APP, {'employee':employee.name, 'status':'Converted'}):
            frappe.throw('This employee is already linked to a joining application.')
        from sr_hrms.services.employee_repository import EmployeeView
        from sr_hrms.services.joining_employee import apply
        apply(EmployeeView(employee),dict(data,personal_email=doc.email),overwrite_fields,employee_modified)
    else:
        if not employee_code or not str(employee_code).strip():
            frappe.throw('Enter a unique employee code.')
        existing_contacts = frappe.get_all('Employee', filters={'company':doc.company},
            or_filters={field:doc.email.strip().lower() for field in
                ('personal_email', 'company_email', 'custom_sr_login_email', 'user_id')},
            pluck='name', limit_page_length=1)
        if existing_contacts:
            frappe.throw('An employee uses this email. Review and link the existing employee.')
        from sr_hrms.services import employee_gateway
        values = dict(doctype='Employee HRO', employee_code=str(employee_code).strip(), company=doc.company,
            status='Pending Onboarding', first_name=data['first_name'], last_name=data.get('last_name'),
            date_of_birth=data['date_of_birth'], gender=data.get('gender'), personal_email=doc.email,
            mobile_no=data['mobile_no'], department=doc.department, designation=doc.designation,
            current_company_joining_date=doc.joining_date, original_joining_date=doc.joining_date,
            login_email='', bank_account_number=data.get('bank_account_number'), ifsc=data.get('ifsc_code'),
            account_holder_name=data.get('bank_holder'),
            bank_name=data.get('bank_name'),
            emergency_contacts=[dict(contact_name=data['emergency_name'], relationship=data.get('emergency_relationship'),
                mobile_number=data.get('emergency_phone'), is_primary=1)] if data.get('emergency_name') else [])
        employee = employee_gateway.get_doc(values)
        from sr_hrms.services.joining_employee import values as personal_values
        employee.update(personal_values(data))
        # Preserve structured address only when its native required fields are supplied.
        if data.get('city') and data.get('state') and not employee.get('addresses'):
            employee.append('addresses', dict(address_type='Current', is_primary=1, address_line_1=data['address'],
                city=data['city'], state=data['state'], country='India', pin_code=data.get('pin_code')))
        verified_files = []
        for item in parse(doc.documents, []):
            if item['status'] == 'Verified' and item.get('versions'):
                file = frappe.get_doc('File', item['versions'][-1]['file'])
                from sr_hrms.services.joining_files import require_private
                require_private(file, APP, doc.name, item.get('label') or item['code'])
                verified_files.append((file, item.get('label') or item['code']))
        token = CONVERTING.set(True)
        try:
            employee.insert(ignore_permissions=True)
            from sr_hrms.services.joining_files import copy_private
            for file, label in verified_files:
                copied = copy_private(file, doc.name, employee.name, label)
                employee.append('employee_documents', dict(document_type='Other',
                    document_file=copied.file_url, verification_status='Verified'))
            if verified_files:
                employee.save(ignore_permissions=True)
        finally:
            CONVERTING.reset(token)
    doc.employee, doc.status, doc.revoked = employee.name, 'Converted', 1
    doc.generation += 1
    save(doc, 'Linked existing employee' if existing_employee else 'Created employee without login')
    return view(doc)


def bootstrap():
    token = WRITE.set(True)
    try:
        if not frappe.db.exists('Joining Checklist Template', 'Standard Joining'):
            frappe.get_doc(dict(doctype='Joining Checklist Template', name='Standard Joining', title='Standard Joining',
                enabled=1, requirements=json.dumps(starter_requirements()))).insert(ignore_permissions=True)
    finally:
        WRITE.reset(token)
    from sr_hrms.setup.joining_document_upgrade import execute, use_doctor_templates
    execute()
    use_doctor_templates()
    from sr_hrms.setup.bharat_joining_templates import install
    install()


def validate_settings(doc, method=None):
    from sr_hrms.single_company import require_hr_settings
    require_hr_settings()
    if not 1 <= int(doc.invitation_days or 0) <= 90 or not 1 <= int(doc.upload_limit_mb or 0) <= 20:
        frappe.throw('Invitation validity must be 1â€“90 days; upload limit 1â€“20 MB.')
    if doc.enabled and not doc.policy_reviewed:
        frappe.throw('Review collection, relative data and retention policy before enabling invitations.')


def employee_activation_guard(doc, method=None):
    if not frappe.db.exists('DocType', APP):
        return  # Other sites on a shared bench may not have migrated yet.
    if doc.get('custom_sr_status') not in ('Active','On Leave'):
        return
    old = doc.get_doc_before_save() if callable(getattr(doc, 'get_doc_before_save', None)) else None
    if old and old.get('custom_sr_status') in ('Active','On Leave'):
        return
    name = frappe.db.get_value(APP, {'employee':doc.name, 'status':'Converted'}, 'name')
    if not name:
        return
    application = frappe.get_doc(APP, name)
    from sr_hrms.services.joining_evidence import enforce
    enforce(name, parse(application.documents, []), parse(application.details, {}), 'activate', application.category)


def validate_template(doc, method=None):
    if not WRITE.get():
        require_hr()
    from sr_hrms.services.joining_schema import configured_required
    try:
        configured_required(doc.get('required_candidate_fields'))
    except (ValueError, TypeError) as exc:
        frappe.throw(str(exc))
    rows = parse(doc.requirements, [])
    codes = set()
    for row in rows:
        if not re.fullmatch(r'[a-z][a-z0-9_]{1,40}', row.get('code','')) or row['code'] in codes:
            frappe.throw('Each requirement needs a unique stable code.')
        if row.get('applies') not in ('All','Experienced','Doctor','BAMS','BHMS') or row.get('stage') not in ('Approval','Joining') or not row.get('label'):
            frappe.throw('Each requirement needs a label, applicability and due stage.')
        if row.get('required') not in (0,1) or row.get('waivable') not in (0,1):
            frappe.throw('Required and Allow waiver must be enabled or disabled.')
        codes.add(row['code'])
    if not rows:
        frappe.throw('Add at least one requirement.')


def reminders():
    if not frappe.db.exists('DocType', APP) or not settings().enabled:
        return
    days = int(settings().reminder_days or 0)
    if days <= 0:
        return
    for row in frappe.get_all(APP, filters={'status':['in',['Submitted','Resubmitted','Under Review']]}, pluck='name'):
        doc = frappe.get_doc(APP, row, for_update=True)
        if doc.revoked or doc.status not in ('Submitted','Resubmitted','Under Review'):
            continue
        if doc.last_reminded and get_datetime(doc.last_reminded) > add_days(now_datetime(), -days):
            continue
        if notify_reviewer(doc):
            doc.last_reminded = now_datetime()
            save(doc, 'Review reminder queued')


@frappe.whitelist(allow_guest=True, methods=['POST'])
def sign_agreement(session, revision, digest, typed_name, consent):
    doc = session_doc(session, edit=True)
    if int(revision) != doc.revision:
        frappe.throw('Refresh the application before signing.')
    title = workflows.accept(doc, digest, typed_name, consent)
    save(doc, 'Document signed', reason=title + ' / ' + digest, candidate=True)
    return view(doc, True)

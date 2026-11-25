"""Employee equipment custody; accounting remains in ERPNext Asset."""
import base64
import hashlib
import json
from contextvars import ContextVar
from html import escape
from io import BytesIO

import frappe
from frappe.utils import cint, today, now, getdate, date_diff
from sr_hrms.single_company import company, is_admin

ASSET = 'HR Asset Record'
SETTINGS = 'HR Asset Settings'
WRITE = ContextVar('asset_custody_write', default=False)
DEFAULTS = dict(acknowledgement_required=1, email_notifications=1, backdate_days=30,
    categories=[dict(category='Laptop', accessories='Charger\nBag'),
                dict(category='Phone', accessories='Charger'),
                dict(category='ID card', accessories='Lanyard'),
                dict(category='Other', accessories='')])
CONDITIONS = ('New', 'Good', 'Fair', 'Damaged')


def hr(user=None):
    return is_admin(user) or 'HR HRO' in frappe.get_roles(user)


def require_hr():
    if not company() or frappe.session.user == 'Guest' or not hr():
        frappe.throw('HR access required.', frappe.PermissionError)


def guard(doc, method=None):
    from sr_hrms.services.record_lifecycle import deleting
    if method == 'on_trash' and deleting(doc): return
    if not WRITE.get():
        frappe.throw('Use the Assets workspace.', frappe.PermissionError)


def permitted(doc, user=None, permission_type=None):
    return bool(company() and doc.company == company() and hr(user))


def query(user=None):
    return 'company=' + frappe.db.escape(company()) if company() and hr(user) else '1=0'


def save(doc):
    flag = WRITE.set(True)
    try:
        try:
            doc.save(ignore_permissions=True)
        except frappe.UniqueValidationError:
            frappe.throw('An asset with this tag, serial number or ERPNext reference already exists. Refresh the register.')
    finally:
        WRITE.reset(flag)


def text(value, label, required=False, limit=2000):
    value = str(value or '').strip()
    if (required and not value) or len(value) > limit:
        frappe.throw(f'{label} is required and must be at most {limit} characters.')
    return value


def details(doc):
    return json.loads(doc.details or '{}')


def settings():
    name = frappe.db.get_value(SETTINGS, {'company': company()}, 'name')
    if not name:
        return dict(DEFAULTS, revision=0)
    d = frappe.get_doc(SETTINGS, name)
    return dict(json.loads(d.details), revision=d.revision)


@frappe.whitelist(methods=['POST'])
def save_settings(values, revision):
    require_hr()
    values = frappe.parse_json(values)
    # Serialize first-time creation and concurrent settings updates too.
    frappe.db.sql('select name from tabCompany where name=%s for update', company())
    name = frappe.db.get_value(SETTINGS, {'company': company()}, 'name')
    doc = frappe.get_doc(SETTINGS, name) if name else frappe.new_doc(SETTINGS)
    if cint(revision) != cint(doc.revision):
        frappe.throw('Settings changed. Refresh and try again.')
    categories = []
    for row in values.get('categories', []):
        label = text(row.get('category'), 'Category', True, 80)
        accessories = lines(row.get('accessories'))
        if label.casefold() in [r['category'].casefold() for r in categories]:
            frappe.throw('Category names must be unique.')
        categories.append(dict(category=label, accessories='\n'.join(accessories)))
    if not categories or len(categories) > 50:
        frappe.throw('Add between 1 and 50 categories.')
    used = set(frappe.get_all(ASSET, filters={'company': company()}, pluck='category'))
    removed = used - {row['category'] for row in categories}
    if removed:
        frappe.throw('Categories used by existing assets cannot be removed or renamed: ' + ', '.join(sorted(removed)))
    days = cint(values.get('backdate_days'))
    if not 0 <= days <= 365:
        frappe.throw('Backdating must be between 0 and 365 days.')
    doc.company = company()
    doc.revision = cint(doc.revision) + 1
    doc.details = json.dumps(dict(categories=categories, backdate_days=days,
        acknowledgement_required=cint(bool(cint(values.get('acknowledgement_required')))),
        email_notifications=cint(bool(cint(values.get('email_notifications'))))))
    save(doc)
    return settings()


def lines(value):
    rows = [x.strip() for x in str(value or '').splitlines() if x.strip()]
    if len(rows) > 30 or any(len(x) > 120 for x in rows) or len(set(rows)) != len(rows):
        frappe.throw('Accessories must be unique, up to 30 lines of 120 characters.')
    return rows


def check_date(value, label, earliest=None):
    if not value:
        frappe.throw(f'{label} is required.')
    day = getdate(value)
    if day > getdate(today()) or date_diff(today(), day) > settings()['backdate_days']:
        frappe.throw(f'{label} must be today or within the allowed backdating window.')
    if earliest and day < getdate(earliest):
        frappe.throw(f'{label} cannot be before {earliest}.')
    return str(day)


def employee_access(doc, lock=False):
    if not doc.employee:
        return False
    employee = frappe.get_doc('Employee', doc.employee, for_update=lock)
    return bool(employee.company == doc.company and employee.user_id == frappe.session.user
        and frappe.db.get_value('User', frappe.session.user, 'enabled'))


def return_exceptions(d, employee=None):
    return [dict(index=i, employee=row['employee'], employee_name=row.get('employee_name'),
                 missing=row['returned'].get('missing', []), condition=row['returned'].get('condition'))
        for i, row in enumerate(d.get('assignments', []))
        if (not employee or row.get('employee') == employee) and row.get('returned')
        and (row['returned'].get('missing') or row['returned'].get('condition') == 'Damaged')
        and not row['returned'].get('resolution')]


def load(name, revision=None):
    if not company() or frappe.session.user == 'Guest':
        frappe.throw('Access denied.', frappe.PermissionError)
    doc = frappe.get_doc(ASSET, name, for_update=revision is not None)
    if doc.company != company():
        frappe.throw('Access denied.', frappe.PermissionError)
    d = details(doc)
    if not hr() and not employee_access(doc, lock=revision is not None):
        frappe.throw('Access denied.', frappe.PermissionError)
    if revision is not None and cint(revision) != cint(doc.revision):
        frappe.throw('This asset changed. Refresh before continuing.')
    return doc


def view(doc):
    d = details(doc)
    if hr():
        d['return_exceptions'] = return_exceptions(d)
    if hr() and d.get('current', {}).get('email_queue'):
        d['current']['delivery'] = frappe.db.get_value('Email Queue', d['current']['email_queue'], 'status') or 'Queue missing'
    if not hr():
        # Employees see only the current handover, never previous holders or invoices.
        d = {k: d.get(k) for k in ('model', 'accessories', 'photo', 'current')}
        if d.get('current'):
            d['current'] = {k:v for k,v in d['current'].items() if k not in ('email_queue','delivery')}
    return dict(name=doc.name, tag=doc.tag, title=doc.title, category=doc.category,
        serial_number=doc.serial_number, condition=doc.condition, status=doc.status,
        location=doc.location, employee=doc.employee, revision=doc.revision,
        employee_name=frappe.db.get_value('Employee', doc.employee, 'employee_name') if doc.employee else None,
        has_issue=bool(d.get('current', {}).get('issue') or (hr() and return_exceptions(d))),
        overdue=bool(d.get('current', {}).get('expected_return') and d['current']['expected_return'] < today()),
        details=d)


def persist(doc, d, action, note=''):
    d.setdefault('history', []).append(dict(action=action, note=note,
        actor=frappe.session.user, at=now()))
    doc.revision = cint(doc.revision) + 1
    doc.details = json.dumps(d)
    save(doc)
    return view(doc)


@frappe.whitelist()
def get(name):
    return view(load(name))


@frappe.whitelist()
def overview():
    if not company() or frappe.session.user == 'Guest':
        frappe.throw('Access denied.', frappe.PermissionError)
    from sr_hrms.services.record_lifecycle import visible_filters
    filters = visible_filters(ASSET, {'company': company()})
    if not hr():
        employees = frappe.get_all('Employee', filters={'company':company(),'user_id':frappe.session.user}, pluck='name')
        filters['employee'] = ['in', employees or ['__none__']]
    docs = frappe.get_all(ASSET, filters=filters, pluck='name', order_by='modified desc')
    rows = []
    for name in docs:
        doc = frappe.get_doc(ASSET, name)
        if hr() or employee_access(doc):
            v = view(doc)
            v['acknowledgement'] = v['details'].get('current', {}).get('acknowledgement', '')
            v['expected_return'] = v['details'].get('current', {}).get('expected_return', '')
            v.pop('details')
            rows.append(v)
    return dict(is_hr=hr(), assets=rows, settings=settings() if hr() else None,
        employees=frappe.get_all('Employee', filters={'company':company(),'status':'Active'},
            fields=['name','employee_name'], order_by='employee_name') if hr() else [])


@frappe.whitelist(methods=['POST'])
def save_asset(values, name=None, revision=None):
    require_hr()
    # Same lock as settings edits: a category cannot disappear during registration.
    frappe.db.sql('select name from tabCompany where name=%s for update', company())
    values = frappe.parse_json(values)
    if name and revision is None:
        frappe.throw('Refresh the asset before saving.')
    doc = load(name, revision) if name else frappe.new_doc(ASSET)
    if name and doc.status != 'Available':
        frappe.throw('Only available assets can be edited.')
    d = details(doc)
    doc.company = company()
    doc.tag = text(values.get('tag'), 'Asset tag', True, 80).upper()
    doc.tag_key = hashlib.sha256(f'{company()}:{doc.tag}'.encode()).hexdigest()
    doc.title = text(values.get('title'), 'Asset name', True, 140)
    doc.category = text(values.get('category'), 'Category', True, 80)
    if doc.category not in [r['category'] for r in settings()['categories']]:
        frappe.throw('Choose a configured asset category.')
    doc.serial_number = text(values.get('serial_number'), 'Serial number', limit=120)
    doc.serial_key = hashlib.sha256(f'{company()}:{doc.serial_number.casefold()}'.encode()).hexdigest() if doc.serial_number else None
    doc.condition = values.get('condition') or 'Good'
    if doc.condition not in CONDITIONS or doc.condition == 'Damaged':
        frappe.throw('Available equipment must be New, Good or Fair. Use maintenance for damage.')
    doc.location = text(values.get('location'), 'Storage location', True, 140)
    for key in ('model','department','invoice_reference','notes'):
        d[key] = text(values.get(key), key.replace('_',' ').title())
    for key in ('purchase_date','warranty_until'):
        d[key] = str(getdate(values[key])) if values.get(key) else ''
    if d['purchase_date'] and d['purchase_date'] > today():
        frappe.throw('Purchase date cannot be in the future.')
    if d['warranty_until'] and d['purchase_date'] and d['warranty_until'] < d['purchase_date']:
        frappe.throw('Warranty cannot end before purchase.')
    linked = text(values.get('erpnext_asset'), 'ERPNext asset', limit=140)
    if linked:
        native = frappe.get_doc('Asset', linked)
        if native.company != company() or native.docstatus != 1 or native.status in ('Sold','Scrapped'):
            frappe.throw('Link a submitted, usable ERPNext asset from this company.')
    doc.erpnext_asset = linked or None
    for field, label in [('tag_key','Asset tag'),('serial_key','Serial number'),('erpnext_asset','ERPNext reference')]:
        if doc.get(field) and frappe.db.exists(ASSET, {field:doc.get(field), 'name':['!=',name or '']}):
            frappe.throw(f'{label} is already registered. Open the existing asset instead.')
    d['erpnext_asset'] = linked
    d['accessories'] = lines(values.get('accessories'))
    if values.get('photo') != d.get('photo'):
        d['photo'] = photo(values.get('photo'))
    doc.status = 'Available'
    return persist(doc, d, 'Asset updated' if name else 'Asset registered')


def photo(value):
    if not value:
        return ''
    from PIL import Image
    try:
        if len(value) > 700000 or not value.startswith(('data:image/png;base64,','data:image/jpeg;base64,')):
            raise ValueError()
        raw = base64.b64decode(value.split(',',1)[1], validate=True)
        im = Image.open(BytesIO(raw))
        if im.width * im.height > 4000000:
            raise ValueError()
        im.load(); im.thumbnail((1200,900))
        out = BytesIO(); im.convert('RGB').save(out, 'JPEG', quality=85)
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode()
    except Exception:
        frappe.throw('Choose a valid PNG/JPEG photo below 500 KB and 4 megapixels.')


def notify(doc, d):
    cur = d['current']
    if cur.get('recipient') != frappe.db.get_value('Employee', doc.employee, 'user_id'):
        cur['delivery'] = 'Linked login changed; original recipient will not be emailed.'
        return
    if not cur.get('recipient'):
        cur['delivery'] = 'No linked login'
        return
    if not settings()['email_notifications']:
        cur['delivery'] = 'Email disabled; visible in My Assets'
        return
    frappe.db.savepoint('asset_email')
    try:
        if not frappe.db.exists('Email Account', {'enable_outgoing':1,'default_outgoing':1}):
            raise ValueError('Outgoing email is not configured')
        from sr_hrms.services.public_links import public_url as get_url
        queue = frappe.sendmail(recipients=[cur['recipient']], subject=f'Asset handover: {doc.title}',
            message=f'<p>Dear {escape(cur["employee_name"])},</p><p>{escape(doc.title)} ({escape(doc.tag)}) has been assigned to you.</p><p>Please sign in to review the condition and accessories, then acknowledge receipt or report a mismatch.</p><p><a href="{escape(get_url("/app/asset-management"), quote=True)}">Review my assets</a></p>',
            reference_doctype=ASSET, reference_name=doc.name, now=False)
        cur['delivery'] = 'Queued'
        cur['email_queue'] = queue.name if queue and isinstance(queue.name,str) else None
    except Exception:
        frappe.db.rollback(save_point='asset_email')
        cur['delivery'] = 'Email unavailable; visible in My Assets. HR can retry.'


@frappe.whitelist(methods=['POST'])
def act(name, revision, action, values=None):
    if revision is None:
        frappe.throw('Refresh the asset before continuing.')
    # Serialize custody changes with final exit-clearance checks.
    frappe.db.sql('select name from tabCompany where name=%s for update', company())
    v = frappe.parse_json(values) or {}
    doc = load(name, revision)
    d = details(doc)
    current = d.get('current', {})
    if action not in ('acknowledge','mismatch','report_issue'):
        require_hr()
    note = text(v.get('note'), 'Notes')
    if action == 'assign':
        if doc.status != 'Available':
            frappe.throw('Only available assets can be assigned.')
        employee = frappe.get_doc('Employee', v.get('employee'))
        from sr_hrms.services.clearance import prevent_assignment
        prevent_assignment(employee.name)
        if employee.company != company() or employee.status != 'Active' or employee.get('custom_sr_status') in ('Pending','Pending Onboarding','Inactive'):
            frappe.throw('Choose an active employee from this company.')
        recipient = employee.user_id
        config = settings()
        if config['acknowledgement_required'] and (not recipient or not frappe.db.get_value('User',recipient,'enabled')):
            frappe.throw('Employee needs an enabled linked login for acknowledgement.')
        handover = check_date(v.get('handover_date'), 'Handover date', employee.date_of_joining)
        if d.get('last_return_date') and handover < d['last_return_date']:
            frappe.throw('Handover cannot precede the previous return.')
        expected = str(getdate(v['expected_return'])) if v.get('expected_return') else ''
        if expected and expected < handover:
            frappe.throw('Expected return cannot precede handover.')
        d['current'] = dict(employee=employee.name, employee_name=employee.employee_name,
            recipient=recipient if recipient and frappe.db.get_value('User',recipient,'enabled') else None,
            handover_date=handover, expected_return=expected, condition=doc.condition,
            accessories=d.get('accessories',[]), note=note,
            acknowledgement='Pending' if config['acknowledgement_required'] else 'Not required')
        doc.employee = employee.name
        doc.status = 'Assigned'
        notify(doc,d)
    elif action in ('acknowledge','mismatch','report_issue'):
        if doc.status != 'Assigned' or not employee_access(doc, lock=True):
            frappe.throw('Only the assigned employee can respond.', frappe.PermissionError)
        if action in ('acknowledge','mismatch') and current.get('acknowledgement') != 'Pending':
            frappe.throw('This handover has already been reviewed.')
        if action == 'acknowledge':
            if not cint(v.get('consent')):
                frappe.throw('Confirm that you received the listed asset and accessories.')
            current['acknowledgement'] = 'Acknowledged'
            current['acknowledged_at'] = now()
            current['acknowledged_by'] = frappe.session.user
        else:
            note = text(note, 'Issue details', True)
            if current.get('issue'):
                frappe.throw('An issue is already open. HR must resolve it first.')
            current['issue'] = dict(note=note, at=now(), actor=frappe.session.user)
            if action == 'mismatch':
                current['acknowledgement'] = 'Mismatch reported'
    elif action == 'resolve':
        if not current.get('issue'):
            frappe.throw('There is no open issue.')
        note = text(note, 'Resolution', True)
        current.setdefault('resolved_issues', []).append(dict(current.pop('issue'), resolution=note, resolved_by=frappe.session.user, resolved_at=now()))
        if current['acknowledgement'] == 'Mismatch reported':
            current['acknowledgement'] = 'Pending'
    elif action == 'return':
        if doc.status not in ('Assigned','Lost') or not current:
            frappe.throw('This asset has no active handover.')
        returned = check_date(v.get('return_date'), 'Return date', current['handover_date'])
        condition = v.get('condition')
        if condition not in CONDITIONS:
            frappe.throw('Choose the return condition.')
        missing = lines(v.get('missing_accessories'))
        if any(x not in current.get('accessories',[]) for x in missing):
            frappe.throw('Missing accessories must come from the handover checklist.')
        if (missing or condition == 'Damaged') and not note:
            frappe.throw('Describe damage or missing accessories.')
        doc.location = text(v.get('location'), 'Return location', True, 140)
        current['returned'] = dict(date=returned, condition=condition, missing=missing, note=note, by=frappe.session.user)
        d.setdefault('assignments', []).append(current)
        d['last_return_date'] = returned
        d.pop('current', None)
        doc.employee = None
        doc.condition = condition
        doc.status = 'Maintenance' if missing or condition == 'Damaged' else 'Available'
    elif action == 'resolve_return':
        pending = {row['index']: row for row in return_exceptions(d)}
        index = cint(v.get('return_index'))
        if v.get('return_index') is None or index not in pending:
            frappe.throw('This return exception is no longer pending. Refresh the asset.')
        outcome = v.get('outcome')
        if outcome not in ('Recovered / repaired', 'Waived by HR'):
            frappe.throw('Choose how the return exception was resolved.')
        note = text(note, 'Resolution evidence', True)
        d['assignments'][index]['returned']['resolution'] = dict(outcome=outcome,
            note=note, by=frappe.session.user, at=now())
    elif action == 'maintenance':
        if doc.status != 'Available':
            frappe.throw('Receive the asset before starting maintenance.')
        note = text(note, 'Maintenance reason', True)
        doc.status = 'Maintenance'
    elif action == 'repair_complete':
        if doc.status != 'Maintenance':
            frappe.throw('Only assets in maintenance can be released.')
        note = text(note, 'Repair and accessory verification', True)
        if v.get('condition') not in ('New','Good','Fair'):
            frappe.throw('Choose a usable condition.')
        doc.condition = v['condition']; doc.status = 'Available'
    elif action == 'lost':
        if doc.status not in ('Assigned','Available'):
            frappe.throw('This asset cannot be marked lost.')
        note = text(note, 'Loss details', True)
        doc.status = 'Lost'
    elif action == 'retire':
        if doc.employee or doc.status not in ('Available','Maintenance','Lost'):
            frappe.throw('Receive assigned assets before retiring them.')
        note = text(note, 'Retirement reason', True)
        doc.status = 'Retired'
    elif action == 'recover':
        if doc.status != 'Lost' or doc.employee:
            frappe.throw('Use Receive return for lost assets held by an employee.')
        note = text(note, 'Recovery details', True)
        doc.status = 'Maintenance'
    elif action == 'resend':
        queue_status = frappe.db.get_value('Email Queue',current['email_queue'],'status') if current.get('email_queue') else None
        if doc.status != 'Assigned' or queue_status in ('Not Sent','Sending','Sent') or (current.get('delivery') == 'Queued' and not current.get('email_queue')):
            frappe.throw('Only failed or disabled delivery can be retried.')
        notify(doc,d)
    else:
        frappe.throw('Unknown asset action.')
    return persist(doc,d,action.replace('_',' ').title(),note)


@frappe.whitelist()
def employee_clearance(employee):
    require_hr()
    if frappe.db.get_value('Employee', employee, 'company') != company():
        frappe.throw('Access denied.', frappe.PermissionError)
    outstanding = []
    for row in frappe.get_all(ASSET, filters={'company':company()}, fields=['name','tag','title','status','employee','details']):
        exceptions = return_exceptions(json.loads(row.details or '{}'), employee)
        if row.employee == employee or exceptions:
            outstanding.append(dict(name=row.name, tag=row.tag, title=row.title,
                status=row.status, in_custody=row.employee == employee, return_exceptions=exceptions))
    return dict(clear=not outstanding, outstanding=outstanding)

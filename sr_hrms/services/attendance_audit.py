"""Company-controlled attendance history. Recording is independent of visibility."""
import json
import re
from contextvars import ContextVar
import frappe
from frappe.utils import now_datetime, getdate
from sr_hrms.single_company import company as current_company, is_admin, effective_roles

_writing = ContextVar('attendance_audit_write', default=False)
FIELDS = ('status', 'attendance_status', 'processing_status', 'in_time', 'out_time',
          'manual_in_time', 'manual_out_time', 'manual_break_minutes', 'working_hours', 'shift_type', 'work_schedule',
          'late_entry', 'early_exit', 'overtime_minutes', 'remarks', 'docstatus',
          'custom_sr_pending_status', 'first_checkin', 'last_checkout')


def can_view(company=None, user=None):
    user = user or frappe.session.user
    company = company or current_company()
    if not company or company != current_company() or user == 'Guest': return False
    if is_admin(user): return True
    if not frappe.db.get_value('User', user, 'enabled'): return False
    if not effective_roles(user) & {'HR HRO', 'HR Manager HRO', 'HR User HRO'}: return False
    if not frappe.db.table_exists('Attendance Audit Viewer'): return False
    return bool(frappe.db.exists('Attendance Audit Viewer', {'parent':company,
        'parenttype':'Company', 'parentfield':'custom_sr_attendance_audit_viewers', 'user':user}))


def validate_company(doc, method=None):
    old = doc.get_doc_before_save()
    users = [r.user for r in doc.get('custom_sr_attendance_audit_viewers') or []]
    before = [r.user for r in old.get('custom_sr_attendance_audit_viewers') or []] if old else []
    if users == before: return
    if not is_admin(): frappe.throw('Only an Admin can change attendance history access.', frappe.PermissionError)
    if len(users) != len(set(users)): frappe.throw('Select each attendance history viewer only once.')
    for user in users:
        if not frappe.db.get_value('User', user, 'enabled') or not effective_roles(user) & {'HR HRO','HR Manager HRO','HR User HRO'}:
            frappe.throw('Attendance history access can be granted only to an enabled HR user.')


def protect(doc, method=None):
    if not _writing.get(): frappe.throw('Attendance audit entries are read-only.', frappe.PermissionError)


def record(doc, method=None):
    if not doc.company or not frappe.db.table_exists('Attendance Audit Entry'): return
    after = {f: doc.get(f) for f in FIELDS}
    # Normalise dates and decimal values identically for change comparison.
    after = json.loads(json.dumps(after, default=str))
    old = doc.get_doc_before_save()
    previous = frappe.db.get_value('Attendance Audit Entry', {'attendance':doc.name},
        'after_values', order_by='creation desc')
    before = json.loads(previous) if previous else (
        json.loads(json.dumps({f:old.get(f) for f in FIELDS},default=str)) if old else {})
    if before == after: return
    request = getattr(frappe.local, 'request', None)
    path = getattr(request, 'path', '')
    source = ('HR attendance marking' if 'manual_attendance.review_changes' in path
              else 'Application request' if request else 'Background / server process')
    action = 'Cancelled' if doc.docstatus == 2 else 'Updated' if before else 'Created'
    token = _writing.set(True)
    try:
        frappe.get_doc(dict(doctype='Attendance Audit Entry', company=doc.company,
            attendance=doc.name, employee=doc.employee, attendance_date=doc.attendance_date,
            actor=frappe.session.user, changed_at=now_datetime(), action=action, source=source,
            reason=doc.get('remarks'), before_values=json.dumps(before,default=str),
            after_values=json.dumps(after,default=str))).insert(ignore_permissions=True)
    finally: _writing.reset(token)


def permission(doc, user=None, ptype=None, **kwargs):
    return ptype in (None,'read','select','report') and can_view(doc.company, user)


def query(user=None):
    if not can_view(user=user): return '1=0'
    return '`tabAttendance Audit Entry`.`company` = ' + frappe.db.escape(current_company())


def history_permission(doc, user=None, ptype=None, **kwargs):
    reference = doc.get('ref_doctype') or doc.get('reference_doctype')
    if reference == 'Attendance' and not can_view(user=user): return False
    return None


def version_query(user=None):
    return '' if can_view(user=user) else "`tabVersion`.`ref_doctype` != 'Attendance'"


def comment_query(user=None):
    return '' if can_view(user=user) else "COALESCE(`tabComment`.`reference_doctype`, '') != 'Attendance'"


@frappe.whitelist()
def access():
    return dict(allowed=can_view(), admin=is_admin(), company=current_company())


@frappe.whitelist()
def history(from_date, to_date=None, employee=None, start=0, batch=None):
    company = current_company()
    if not can_view(company): frappe.throw('Your Admin has not granted attendance history access.', frappe.PermissionError)
    end = getdate(to_date or from_date); begin = getdate(from_date)
    if end < begin: frappe.throw('End date must be on or after start date.')
    filters = {'company':company, 'attendance_date':['between',[begin,end]]}
    if employee:
        if frappe.db.get_value('Employee',employee,'company') != company: frappe.throw('Employee is outside your company.',frappe.PermissionError)
        filters['employee'] = employee
    if batch:
        if not re.fullmatch(r'[A-Za-z0-9]{12}', str(batch)):
            frappe.throw('Enter the 12-character attendance batch ID.')
        filters['reason'] = ['like', '%[Batch ' + batch + ']']
    rows = frappe.get_all('Attendance Audit Entry', filters=filters,
        fields=['name','attendance','employee','attendance_date','actor','changed_at','action','source','reason','before_values','after_values'],
        order_by='creation desc, name desc', limit_start=max(0,int(start)), limit_page_length=100)
    for row in rows:
        row.employee_name = frappe.db.get_value('Employee',row.employee,'employee_name')
        row.actor_name = frappe.db.get_value('User',row.actor,'full_name') or row.actor
    return dict(rows=rows, more=len(rows)==100)


AUTHOR_FIELDS = {'owner','modified_by','comment_by','comment_email','user','user_id','actor','actor_name'}


def _attendance_request(request):
    from urllib.parse import unquote
    data = frappe.form_dict
    if data.get('doctype') == 'Attendance' or data.get('dt') == 'Attendance': return True
    path = unquote(getattr(request,'path',''))
    return '/resource/Attendance' in path or '/document/Attendance' in path


def guard_read_request():
    """Prevent querying/filtering by concealed author columns and exporting them."""
    request = getattr(frappe.local,'request',None)
    if not request or can_view() or not _attendance_request(request): return
    method = str(frappe.form_dict.get('cmd') or request.path)
    if any(part in method for part in ('export', 'download_pdf', 'printview')):
        frappe.throw('Attendance history access is required for this export.',frappe.PermissionError)
    if any(part in method for part in ('savedocs','set_value')) or request.method in ('PUT','PATCH'): return
    import re
    for key in ('filters','or_filters','order_by','group_by'):
        value = str(frappe.form_dict.get(key) or '')
        if re.search(r'\b(owner|modified_by|comment_by|comment_email|actor)\b',value,re.I):
            frappe.throw('Attendance author fields require attendance history access.',frappe.PermissionError)
    for key in ('fields','fieldname'):
        value = frappe.form_dict.get(key) or []
        if isinstance(value, str):
            try: value = json.loads(value)
            except (ValueError, TypeError): value = [value]
        if not isinstance(value, (list, tuple)): value = [value]
        for field in value:
            field = str(field).strip()
            # Aggregate/functions can return an author under another column name
            # even without AS (e.g. max(owner)), bypassing response redaction.
            if re.search(r'\b(owner|modified_by|comment_by|comment_email|actor)\b',field,re.I) and field not in AUTHOR_FIELDS:
                frappe.throw('Attendance author expressions require attendance history access.',frappe.PermissionError)


def redact_response(request, response):
    """Hide native document/timeline authors too, not only the custom report button."""
    if can_view() or not response or not response.is_json: return
    data = response.get_json(silent=True)
    if data is None: return
    context = _attendance_request(request)
    def clean(value, sensitive=False):
        if isinstance(value,list): return [clean(item,sensitive) for item in value]
        if not isinstance(value,dict): return value
        sensitive = sensitive or value.get('doctype') == 'Attendance' or value.get('ref_doctype') == 'Attendance' or value.get('reference_doctype') == 'Attendance'
        result = {}
        keys = value.get('keys')
        # Frappe list/report responses may contain positional rows.
        hidden_columns = [i for i,key in enumerate(keys) if str(key).split('.')[-1] in AUTHOR_FIELDS] if sensitive and isinstance(keys,list) else []
        for key,item in value.items():
            if sensitive and key.split('.')[-1] in AUTHOR_FIELDS:
                result[key] = None
            elif sensitive and key in ('versions','comments','communications','user_info','assignments','assignment_logs','shared','views','_comments','_assign','_liked_by'):
                result[key] = {} if isinstance(item,dict) else []
            elif key == 'values' and hidden_columns and isinstance(item,list):
                result[key] = [[None if i in hidden_columns else cell for i,cell in enumerate(row)] for row in item]
            else: result[key] = clean(item,sensitive)
        return result
    response.set_data(frappe.as_json(clean(data,context)))


def preserve_owner(doc, method=None):
    # A redacted native form must not overwrite the stored creator on save.
    if not doc.is_new():
        doc.owner = frappe.db.get_value('Attendance',doc.name,'owner')


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def viewer_candidates(doctype, txt, searchfield, start, page_len, filters):
    if not is_admin(): frappe.throw('Only Admins can select attendance history viewers.',frappe.PermissionError)
    users = frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},
        fields=['name','full_name'],order_by='full_name asc')
    eligible = [[u.name,u.full_name or u.name] for u in users
        if not is_admin(u.name) and effective_roles(u.name) & {'HR HRO','HR Manager HRO','HR User HRO'}
        and txt.lower() in (u.name+' '+(u.full_name or '')).lower()]
    return eligible[int(start):int(start)+min(int(page_len),50)]

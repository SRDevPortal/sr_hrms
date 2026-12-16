"""Employee-owned HRMS access; shared User identities remain app-neutral."""
import frappe

FIELD = 'custom_sr_hrms_access'
ROLES = {'Employee': 'Employee HRO', 'HR': 'HR HRO', 'Admin': 'Admin HRO'}
BRIDGE_ROLES = set(ROLES.values()) | {'HR Manager HRO', 'HR User HRO', 'Accounts Manager HRO', 'Accounts User HRO'}

def enabled():
    return bool(frappe.conf.get('employee_owned_hrms_access'))

def system_admin(user=None):
    user = user or frappe.session.user
    return user == 'Administrator' or 'System Manager' in frappe.get_roles(user)

def before_request():
    if not enabled() or frappe.session.user in ('Administrator','Guest') or system_admin():
        return
    command = str(frappe.form_dict.get('cmd') or '')
    path = getattr(getattr(frappe.local,'request',None),'path','')
    method = path[len('/api/method/'):] if path.startswith('/api/method/') else command
    # Candidate authority is OTP/token scoped, independent of an ERP login.
    # A candidate already signed into another app must still be able to join.
    public_joining = {'invitation_status','request_code','verify_code','candidate_view',
        'candidate_save','upload','candidate_exception','submit','download','keep_alive'}
    if method in {'sr_hrms.services.joining.'+name for name in public_joining}:
        return
    if not (command.startswith('sr_hrms.') or path.startswith('/api/method/sr_hrms.')):
        return
    from sr_hrms.single_company import company
    rows=frappe.get_all('Employee',filters={'company':company(),'user_id':frappe.session.user},fields=['status','custom_sr_status'])
    if len(rows)!=1 or inactive(rows[0]):
        frappe.throw('Your HRMS access is inactive. Contact your HRMS administrator.',frappe.PermissionError)

def validate(doc, method=None):
    if not enabled():
        return
    from sr_hrms.single_company import company, is_admin
    from sr_hrms.services.employee_identity import linking
    if doc.company != company():
        frappe.throw('Employee is outside this HRMS company.', frappe.PermissionError)
    old = doc.get_doc_before_save()
    before = old.get(FIELD) if old else None
    value = doc.get(FIELD) or 'Employee'
    if value not in ROLES:
        frappe.throw('Choose Employee, HR or Admin for HRMS Access.')
    doc.set(FIELD, value)
    if doc.user_id and frappe.db.exists('Employee',{'user_id':doc.user_id,'name':['!=',doc.name or '']}):
        frappe.throw('This login already belongs to another employee. Each login must have one HRMS employee record.')
    changed = value != (before or 'Employee')
    if changed:
        if not is_admin() and not (linking(doc) and value == 'Employee'):
            frappe.throw('Only System Admin or HRMS Admin can change HRMS access.', frappe.PermissionError)
    if value != 'Employee' and (not doc.user_id or not frappe.db.get_value('User',doc.user_id,'enabled')):
        frappe.throw('Save the employee with an enabled login before assigning HR or Admin access. Enabling a shared login requires separate User account permissions.')
    # Prevent reassignment of an identity that owns app access.
    if old and old.user_id and old.user_id != doc.user_id and not linking(doc):
        frappe.throw('An employee login cannot be reassigned through the employee form.')
    if old and before == 'Admin' and (value != 'Admin' or inactive(doc)):
        frappe.get_doc('Company', doc.company, for_update=True)
        others = frappe.get_all('Employee', filters={'company': doc.company, FIELD: 'Admin', 'name': ['!=', doc.name]}, fields=['user_id','custom_sr_status','status'])
        if not any(r.user_id and not inactive(r) and frappe.db.get_value('User',r.user_id,'enabled') for r in others):
            frappe.throw('Appoint another active HRMS Admin before removing the last Admin access.')
    if old and before == 'Admin' and inactive(doc) and not inactive(old) and not is_admin():
        frappe.throw('Only System Admin or HRMS Admin can suspend an HRMS Admin.', frappe.PermissionError)
    if old and before == 'HR' and inactive(doc) != inactive(old) and not (system_admin() or is_admin()):
        frappe.throw('Only HRMS Admin can change an HR employee access status.', frappe.PermissionError)
    if old and before in ('HR','Admin') and (value == 'Employee' or inactive(doc)):
        pending = pending_approvals(doc.user_id)
        if pending:
            frappe.throw('Reassign pending approvals before removing HRMS access: ' + ', '.join(pending))

def pending_approvals(user):
    if not user: return []
    found=[]
    for dt, fields, states in [
        ('Joining Application',['reviewer'],['Submitted','Resubmitted','Under Review','Changes Requested']),
        ('Leave Application',['leave_approver'],['Open']),
        ('HR Employee Request',['approver','first_approver','hr_approver'],['Pending','Pending Finance','Pending TL','Pending HR','Pending Approval','Pending HR Approval','Submitted']),
    ]:
        if not frappe.db.exists('DocType',dt): continue
        meta=frappe.get_meta(dt)
        for field in fields:
            if meta.has_field(field) and frappe.db.exists(dt,{field:user,'status':['in',states]}):
                found.append(dt);break
    return found

def inactive(doc):
    return (doc.get('custom_sr_status') or doc.get('status')) in {'Suspended','Exited','Left','Inactive'}

def sync(doc, method=None):
    if not enabled() or not doc.user_id:
        return
    role = '' if inactive(doc) else ROLES[doc.get(FIELD) or 'Employee']
    sync_user(doc.user_id, role)
    old = doc.get_doc_before_save()
    from sr_hrms.services.employee_identity import linking
    if method == 'on_update' and (not old or old.user_id != doc.user_id) and not linking(doc):
        from html import escape
        doc.add_comment('Info', 'Employee login linked to {0} by {1}. Shared User settings unchanged.'.format(
            escape(doc.user_id), escape(frappe.session.user)))
    if old and old.get(FIELD) != doc.get(FIELD):
        doc.add_comment('Info', 'HRMS access changed from {0} to {1} by {2}. Other application roles unchanged.'.format(old.get(FIELD) or 'Employee',doc.get(FIELD),frappe.session.user))

def sync_user(user, role):
    # Deliberately avoid User.save: it provisions staff, changes shared profile
    # settings and may send account notifications. Only HRMS role rows change.
    frappe.db.sql('SELECT name FROM `tabUser` WHERE name=%s FOR UPDATE', user)
    existing = set(frappe.get_all('Has Role',filters={'parent':user,'parenttype':'User'},pluck='role'))
    expected = {role} if role else set()
    if existing & BRIDGE_ROLES != expected:
        frappe.db.delete('Has Role',{'parent':user,'parenttype':'User','role':['in',list(BRIDGE_ROLES)]})
        if role:
            frappe.get_doc(dict(doctype='Has Role',parent=user,parenttype='User',parentfield='roles',role=role)).db_insert()
    frappe.db.set_value('User', user, 'hro_role', role, update_modified=False)
    frappe.clear_cache(user=user)

def guard_user(doc):
    from sr_hrms.single_company import _employee_onboarding_user
    old = doc.get_doc_before_save()
    before = {r.role for r in old.roles} & BRIDGE_ROLES if old else set()
    after = {r.role for r in doc.roles} & BRIDGE_ROLES
    ignored=BRIDGE_ROLES | {'All','Guest','Desk User'}
    native_before=({r.role for r in old.roles} if old else set())-ignored
    native_after={r.role for r in doc.roles}-ignored
    if native_before != native_after and not system_admin():
        frappe.throw('Only System Admin can change roles belonging to other applications.',frappe.PermissionError)
    if _employee_onboarding_user.get() is doc and not old and after == {'Employee HRO'}:
        return
    # Profile/account writes use Frappe's existing User permissions. HRMS
    # membership is not a prerequisite for an authorized shared-User editor.
    if before != after or ((old.get('hro_role') if old else '') or '') != (doc.get('hro_role') or ''):
        frappe.throw('Manage HRMS access from the Employee record, not User Management.', frappe.PermissionError)


def linked_access_enabled():
    # Use the resolved Frappe tenant, never a request header or a client flag.
    return (getattr(frappe.local, 'site', None) == 'eternityerp.m.frappe.cloud'
            and not enabled())


def _linked_account(employee, modified, *, lock=False):
    """Resolve a login only through a visible employee on a User-owned site."""
    from sr_hrms.single_company import company, require_admin
    require_admin()
    if not linked_access_enabled() or not company() or not isinstance(employee, str) or not employee:
        frappe.throw('Linked account access is unavailable.', frappe.PermissionError)
    if lock:
        frappe.get_doc('Company', company(), for_update=True)
    doc = frappe.get_doc('Employee', employee, for_update=lock)
    doc.check_permission('read')
    if doc.company != company() or not doc.user_id or doc.user_id in ('Guest', 'Administrator'):
        frappe.throw('Choose a company employee with a linked login.', frappe.PermissionError)
    if str(doc.modified) != str(modified):
        frappe.throw('Employee changed. Reload before changing access.')
    user = frappe.get_doc('User', doc.user_id, for_update=lock)
    if not user.enabled or user.user_type != 'System User' or inactive(doc):
        frappe.throw('Use an active employee with an enabled system login.')
    if frappe.db.exists('Employee', {'user_id': user.name, 'name': ['!=', doc.name]}):
        frappe.throw('Resolve duplicate employee links before changing access.')
    current = user.get('hro_role') or ''
    roles = {row.role for row in user.roles} & BRIDGE_ROLES
    if (current and current not in ROLES.values()) or roles != ({current} if current else set()):
        frappe.throw('Ask System Manager to reconcile conflicting HRMS roles first.')
    return doc, user, current


@frappe.whitelist()
def linked_access(employee, modified):
    _, user, current = _linked_account(employee, modified)
    return {'role': current, 'login': user.name}


@frappe.whitelist(methods=['POST'])
def change_linked_access(employee, modified, login, previous, role):
    """Change only HRMS membership, never save or provision a shared User."""
    from html import escape
    doc, user, current = _linked_account(employee, modified, lock=True)
    if user.name != login or current != previous:
        frappe.throw('Login or HRMS role changed. Reload before changing access.')
    if role not in ROLES.values():
        frappe.throw('Choose Employee HRO, HR HRO or Admin HRO.')
    if user.name == frappe.session.user:
        frappe.throw('You cannot change your own HRMS access.', frappe.PermissionError)
    if current == role:
        return role
    if current in ('Admin HRO', 'HR HRO') and role == 'Employee HRO':
        pending = pending_approvals(user.name)
        if pending:
            frappe.throw('Reassign pending approvals first: ' + ', '.join(pending))
    sync_user(user.name, role)
    doc.add_comment('Info', 'HRMS access changed from {0} to {1} by {2}.'.format(
        current or 'Not enrolled', role, escape(frappe.session.user)))
    return role


@frappe.whitelist(methods=['POST'])
def set_access(employee, access, modified):
    if not enabled():
        frappe.throw('Employee-owned HRMS access is not enabled on this site.')
    from sr_hrms.single_company import is_admin, company
    if not system_admin() and not is_admin():
        frappe.throw('Only System Admin or HRMS Admin can change HRMS access.', frappe.PermissionError)
    frappe.get_doc('Company',company(),for_update=True)
    doc = frappe.get_doc('Employee', employee, for_update=True)
    if str(doc.modified) != str(modified):
        frappe.throw('Employee changed. Reload before changing access.')
    doc.set(FIELD,access)
    # Uses the same guard as ordinary save/import; no separate privilege path.
    doc.save(ignore_permissions=True)
    return {'employee':doc.name,'access':doc.get(FIELD),'modified':str(doc.modified)}

def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({'Employee':[dict(fieldname=FIELD,label='HRMS Access',fieldtype='Select',options='Employee\nHR\nAdmin',default='Employee',read_only=1,hidden=1,insert_after='employee_name',description='System Admin or HRMS Admin assigns Employee, HR or Admin access within HRMS only.') ]},update=True)
    if enabled():
        from frappe.permissions import update_permission_property
        from sr_hrms.setup.native_master_schema import _permission
        _permission('Employee',dict(role='System Manager',permlevel=0,read=1,select=1,create=1,write=1,
            delete=0,submit=0,cancel=0,amend=0,export=0,share=0,email=0,print=0,report=0,**{'import':0}))
        for role in ('Admin HRO','HR HRO'):
            for action in ('create','write','delete'):
                update_permission_property('User',role,0,action,0,validate=False)
        frappe.clear_cache(doctype='User')

def migrate():
    if not system_admin():
        frappe.throw('Only System Admin can activate this access model.',frappe.PermissionError)
    # Do not silently flatten historical payroll-only/custom role combinations.
    rows=frappe.get_all('Has Role',filters={'parenttype':'User','role':['in',list(BRIDGE_ROLES)]},fields=['parent','role'])
    memberships={}
    for row in rows: memberships.setdefault(row.parent,set()).add(row.role)
    unsupported=[user for user,roles in memberships.items() if not roles.intersection(ROLES.values())]
    if unsupported:
        frappe.throw('Review legacy HRMS access before migration: ' + ', '.join(unsupported))
    install()
    from sr_hrms.single_company import company
    report=[]
    for doc in frappe.get_all('Employee',filters={'company':company()},fields=['name','user_id',FIELD]):
        if not doc.get(FIELD) or not enabled():
            roles=set(frappe.get_roles(doc.user_id)) if doc.user_id else set()
            access=next((a for a in ('Admin','HR','Employee') if ROLES[a] in roles),'Employee')
            frappe.db.set_value('Employee',doc.name,FIELD,access,update_modified=False)
            report.append({'employee':doc.name,'access':access})
    from frappe.installer import update_site_config
    update_site_config('employee_owned_hrms_access',1)
    frappe.conf.employee_owned_hrms_access=1
    install()
    for name in frappe.get_all('Employee',filters={'company':company()},pluck='name'):
        sync(frappe.get_doc('Employee',name))
    linked=set(frappe.get_all('Employee',filters={'company':company(),'user_id':['is','set']},pluck='user_id'))
    accounts=set(frappe.get_all('Has Role',filters={'parenttype':'User','role':['in',list(BRIDGE_ROLES)]},pluck='parent'))
    for user in accounts-linked-{'Administrator','Guest'}:
        # Preserve existing staff access without inventing employment dates,
        # salary or department. HR completes this pending employee later.
        identity=frappe.get_doc('User',user)
        current=set(frappe.get_roles(user))
        level=next((a for a in ('Admin','HR','Employee') if ROLES[a] in current),'Employee')
        from frappe.model.naming import make_autoname
        doc=frappe.get_doc(dict(doctype='Employee',company=company(),first_name=identity.first_name,
            last_name=identity.last_name or '',employee_name=identity.full_name,
            employee_number=make_autoname('ACCESS-EMP-.#####'),user_id=user,
            custom_sr_login_email=user,custom_sr_status='Pending Onboarding',status='Inactive',create_user_permission=0,
            custom_sr_hrms_access=level)).insert(ignore_permissions=True)
        report.append({'linked_login':user,'employee':doc.name,'access':level,'status':'Pending Onboarding'})
    frappe.clear_cache()
    return report

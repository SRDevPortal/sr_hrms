"""Personal documents only; never expose the internal HR archive to employees."""
import json
import re
from pathlib import Path
from urllib.parse import urlencode
import frappe
from frappe.utils import cint
from sr_hrms.single_company import company


def is_hr():
    return frappe.session.user=='Administrator' or bool(set(frappe.get_roles()) & {'HR HRO','HR Manager HRO','Admin HRO'})


def authorize(employee):
    if frappe.session.user=='Guest': frappe.throw('Sign in to view documents.',frappe.PermissionError)
    emp=frappe.get_doc('Employee',employee)
    if emp.company!=company() or not (is_hr() or emp.user_id==frappe.session.user):
        frappe.throw('Employee document access denied.',frappe.PermissionError)
    emp.check_permission('read')
    return emp


def records(emp):
    rows=[];seen=set()
    for app in frappe.get_all('Joining Application',filters={'employee':emp.name,'company':emp.company,'status':'Converted'},fields=['name','documents']):
        for item in json.loads(app.documents or '[]'):
            for index,version in enumerate(item.get('versions',[])):
                file=frappe.db.get_value('File',version.get('file'),['name','file_url','is_private','attached_to_doctype','attached_to_name'],as_dict=True)
                if not file or not file.is_private or file.attached_to_doctype!='Joining Application' or file.attached_to_name!=app.name: continue
                seen.add(file.file_url)
                rows.append(dict(key=f'joining:{app.name}:{item["code"]}:{index}',label=item['label'],
                    filename=version.get('filename') or item['label'],status=item['status'] if index==len(item['versions'])-1 else 'Previous version',
                    uploaded_on=version.get('uploaded_on'),version=index+1,file=file.name,
                    application=app.name,code=item['code'],latest=index==len(item['versions'])-1,
                    correction_open=bool(item.get('correction_open')),correction_pending=bool(item.get('correction_pending')),reason=item.get('reason') or ''))
    for row in emp.get('custom_sr_employee_documents') or []:
        if row.document_file in seen: continue
        file=frappe.db.get_value('File',{'file_url':row.document_file,'attached_to_doctype':'Employee','attached_to_name':emp.name,'is_private':1},['name','file_name','creation'],as_dict=True)
        if file:
            seen.add(row.document_file)
            rows.append(dict(key='employee:'+row.name,label=row.document_type,filename=file.file_name,
                status=row.verification_status,uploaded_on=str(file.creation),version=1,file=file.name))
    return rows


@frappe.whitelist()
def overview(employee):
    emp=authorize(employee);rows=records(emp)
    for row in rows:
        row.pop('file',None)
        row['url']='/api/method/sr_hrms.services.profile_documents.download?'+urlencode(dict(employee=emp.name,key=row['key']))
    letters=[]
    for row in frappe.get_all('Employee Appointment Letter',filters={'employee':emp.name,'company':emp.company,'status':['in',['Awaiting Employee','Completed']]},fields=['name','status','details']):
        data=json.loads(row.details or '{}')
        if not is_hr() and data.get('recipient')!=frappe.session.user: continue
        letters.append(dict(label=data.get('template_snapshot',{}).get('letter_kind') or 'Appointment Letter',status=row.status,
            url='/api/method/sr_hrms.services.appointments.pdf?'+urlencode({'name':row.name})))
    for row in frappe.get_all('HR Clearance Case',filters={'employee':emp.name,'company':emp.company},fields=['name','details']):
        if (json.loads(row.details or '{}').get('relieving') or {}).get('status')=='Issued':
            letters.append(dict(label='Relieving Letter',status='Issued',url='/api/method/sr_hrms.services.exit_completion.letter?'+urlencode({'name':row.name,'pdf':1})))
    return dict(employee=emp.name,is_hr=is_hr(),documents=rows,letters=letters)


@frappe.whitelist()
def download(employee,key,preview=0):
    emp=authorize(employee)
    row=next((r for r in records(emp) if r['key']==key),None)
    if not row: frappe.throw('Document not available.',frappe.PermissionError)
    file=frappe.get_doc('File',row['file'])
    filename=re.sub(r'[\x00-\x1f\x7f/\\]+','_',Path(row['filename']).name)[:120]
    suffix=Path(filename).suffix.lower()
    types={'.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg'}
    frappe.local.response.update(type='download',filename=filename,filecontent=file.get_content(),
        content_type=types.get(suffix,'application/octet-stream'),
        display_content_as='inline' if cint(preview) and suffix in types else 'attachment')


def protect_file(doc,method=None):
    """Read permission on one's profile must not permit File API mutations."""
    if is_hr(): return
    previous=frappe.db.get_value('File',doc.name,['attached_to_doctype','attached_to_name'],as_dict=True) if not doc.is_new() else None
    for file in (doc,previous):
        if file and file.attached_to_doctype in ('Employee','Joining Application'):
            from sr_hrms.services.joining import WRITE
            if file.attached_to_doctype=='Joining Application' and WRITE.get(): continue
            frappe.throw('Employee documents are read-only. Ask HR for a correction.',frappe.PermissionError)


@frappe.whitelist(methods=['POST'])
def request_correction(employee,application,code,reason):
    emp=authorize(employee)
    if not is_hr(): frappe.throw('HR access required.',frappe.PermissionError)
    from sr_hrms.services import joining as j
    doc=j.application(application)
    if doc.employee!=emp.name or doc.status!='Converted': frappe.throw('Choose a linked joining document.')
    reason=str(reason or '').strip()
    if not reason: frappe.throw('Explain the required correction.')
    items=json.loads(doc.documents or '[]');item=next((i for i in items if i['code']==code),None)
    if not item: frappe.throw('Document not found.')
    item.update(status='Rejected',reason=reason[:2000],correction_open=True,correction_pending=True,
        verified_by=None,verified_on=None)
    doc.documents=json.dumps(items);j.save(doc,'HR requested document correction',reason)


@frappe.whitelist(methods=['POST'])
def upload_correction(employee,application,code,filename,content):
    emp=authorize(employee)
    if emp.user_id!=frappe.session.user: frappe.throw('Only the employee may submit this correction.',frappe.PermissionError)
    from sr_hrms.services import joining as j
    doc=frappe.get_doc('Joining Application',application,for_update=True)
    if doc.employee!=emp.name or doc.company!=emp.company or doc.status!='Converted':
        frappe.throw('Document access denied.',frappe.PermissionError)
    item=next((i for i in json.loads(doc.documents or '[]') if i['code']==code),None)
    if not item or not item.get('correction_open'): frappe.throw('HR must request this correction first.',frappe.PermissionError)
    j.store_upload(doc,code,filename,content,candidate=True)
    return overview(employee)

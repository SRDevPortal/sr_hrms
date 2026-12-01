"""Settlement and relieving documents linked to an authorized clearance case."""
import hashlib
import json
import re
from html import escape
from urllib.parse import urlencode, quote
import frappe
from frappe.utils import get_url, now, today, getdate, formatdate
from sr_hrms.services import clearance as c, assets, employee_gateway


def approval_email(doc, d, user, event):
    employee = frappe.db.get_value('Employee', doc.employee, 'employee_name')
    assigned = [t['department'] for t in d['tasks'] if t['approver'] == user]
    employee_recipient = user == c.employee_user(doc)
    button_label = 'View clearance status' if employee_recipient else 'Review &amp; Approve'
    # Use configured public hostname without the internal bench port.
    from sr_hrms.services.public_links import public_url
    origin = public_url()
    target = '/app/exit-clearance?' + urlencode({'case':doc.name})
    url = origin + '/login?redirect-to=' + quote(target, safe='')
    return ('<div style="font-family:Arial;max-width:620px;padding:28px;border:1px solid #e2e8f0">'
        '<p style="color:#64748b">EMPLOYEE EXIT &amp; CLEARANCE</p><h2>'+escape(event)+'</h2>'
        '<p><strong>'+escape(employee or doc.employee)+'</strong><br>Last working date: '+escape(str(doc.last_working_date))+'</p>'
        '<p>'+escape('Your responsibility: '+', '.join(assigned) if assigned else 'Please review the current exit status.')+'</p>'
        '<p><a style="display:inline-block;padding:12px 20px;background:#163e64;color:white;text-decoration:none" href="'+escape(url,quote=True)+'">'+button_label+'</a></p>'
        '<p>Sign in with your assigned account. Review the evidence and confirm your decision. Opening this link does not approve anything.</p></div>')


def summary(doc,d):
    cfg=d.get('settings_snapshot',{})
    user=frappe.session.user
    financial=assets.hr() or user==c.employee_user(doc) or any(t['kind']=='Finance' and t['approver']==user for t in d['tasks'])
    result=dict(letter_status=(d.get('relieving') or {}).get('status','Not issued'),
        can_manage=assets.hr() and user!=c.employee_user(doc),
        letter_after=cfg.get('letter_after','Payment'),formalities=d.get('formalities',{}))
    if result['can_manage']:
        result['letter_config']={k:cfg.get(k,'') for k in ('letter_wording','letter_signatory','letter_designation','letter_head')}
    if financial:
        sep=employee_gateway.get_doc('Employee Separation',doc.separation)
        result.update(status=sep.status,salary_slip=sep.salary_slip,
            salary_due=sep.salary_due,additions=sep.total_additions,deductions=sep.total_deductions,
            net_payable=sep.net_payable,currency=sep.currency,payment_reference=sep.payment_reference,
            items=[dict(category=i.category,description=i.description,amount=i.amount,notes=i.notes) for i in sep.settlement_items],
            prepared_by=d.get('settlement_prepared_by'),approver=cfg.get('settlement_approver'))
        result['notice'] = dict(enabled=bool(sep.get('custom_sr_notice_snapshot')),
            start=sep.get('custom_sr_notice_start'), waived_days=sep.get('custom_sr_notice_waived_days'),
            waiver_reason=sep.get('custom_sr_notice_waiver_reason'),
            amount=sep.get('custom_sr_notice_amount'), evidence=sep.get('custom_sr_notice_evidence'))
    return result


def issue_allowed(doc,sep,d):
    if doc.status!='Completed' or not c.asset_status(doc)['clear']:frappe.throw('Complete HR and asset clearance first.')
    if d.get('settings_snapshot',{}).get('letter_after','Payment')=='Payment' and sep.status!='Completed':
        frappe.throw('Confirm settlement payment before issuing the relieving letter.')
    if getdate(doc.last_working_date)>=getdate(today()):frappe.throw('Issue the letter after the last working day is complete.')


def letter_employee_details(doc):
    emp=frappe.get_doc('Employee',doc.employee)
    return dict(employee_name=emp.employee_name, employee_id=emp.name, employee_code=emp.employee_number or emp.name,
        designation=emp.designation or '', department=emp.department or '',
        joining_date=formatdate(emp.date_of_joining, 'dd MMM yyyy') if emp.date_of_joining else '',
        last_working_date=formatdate(doc.last_working_date, 'dd MMM yyyy'))


def letter_body(doc,d,wording=None):
    emp=frappe.get_doc('Employee',doc.employee)
    values=dict(employee_name=emp.employee_name,company=doc.company,joining_date=formatdate(emp.date_of_joining,'dd MMM yyyy') if emp.date_of_joining else '',
                last_working_date=formatdate(doc.last_working_date,'dd MMM yyyy'),designation=emp.designation or '',employee_id=emp.name,
                department=emp.department or '',department_clause=(' in the '+emp.department+' department') if emp.department else '')
    wording=wording if wording is not None else d.get('settings_snapshot',{}).get('letter_wording',c.DEFAULTS['letter_wording'])
    def replace(match):
        key=match.group(1).strip()
        if key not in values or (not values[key] and key!='department_clause'):frappe.throw('Complete letter field: '+key)
        return values[key]
    body=re.sub(r'{{(.*?)}}',replace,wording)
    if not body.strip() or '{{' in body or '}}' in body:frappe.throw('Complete the letter wording.')
    return body


@frappe.whitelist(methods=['POST'])
def act(name,revision,action,values=None):
    if revision is None:frappe.throw('Refresh the clearance before continuing.')
    assets.require_hr();c.lock();doc=c.load(name,revision);d=c.data(doc);v=frappe.parse_json(values) or {}
    if frappe.session.user==c.employee_user(doc):frappe.throw('You cannot manage your own final settlement.',frappe.PermissionError)
    sep=employee_gateway.get_doc('Employee Separation',doc.separation,for_update=True)
    cfg=d.get('settings_snapshot',{})
    note=assets.text(v.get('note'),'Remarks',True)
    if doc.status!='Completed':frappe.throw('Complete final HR clearance first.')
    if action=='save_letter':
        if (d.get('relieving') or {}).get('status')=='Issued':frappe.throw('Revoke the issued letter before changing its wording.')
        if cfg.get('four_authority') and frappe.session.user!=cfg.get('final_reviewer'):frappe.throw('Only the final HR reviewer can configure this letter.',frappe.PermissionError)
        for key in ('letter_wording','letter_signatory','letter_designation'):
            cfg[key]=assets.text(v.get(key),key,True,10000 if key=='letter_wording' else 150)
        from sr_hrms.services import letterheads
        letterheads.snapshot(v.get('letter_head'))
        cfg['letter_head']=v.get('letter_head') or ''
        letter_body(doc,d)
    elif action=='save_settlement':
        if sep.status!='Cleared':frappe.throw('Withdraw settlement approval before editing.')
        sep.salary_slip=v.get('salary_slip')
        rows=v.get('items') or []
        if not isinstance(rows,list) or len(rows)>100:frappe.throw('Use up to 100 settlement adjustments.')
        sep.set('settlement_items',[{k:r.get(k) for k in ('category','description','amount','notes')} for r in rows])
        if sep.get('custom_sr_notice_snapshot'):
            for key in ('notice_start', 'notice_waived_days', 'notice_waiver_reason'):
                if key in v:
                    sep.set('custom_sr_' + key, v[key])
        sep.save(ignore_permissions=True)
        d['settlement_prepared_by']=frappe.session.user
    elif action=='approve_settlement':
        if frappe.session.user!='Administrator' and frappe.session.user!=cfg.get('settlement_approver'):frappe.throw('Only the configured settlement approver or Administrator can approve.',frappe.PermissionError)
        if not d.get('settlement_prepared_by'):frappe.throw('Prepare the settlement before approving.')
        sep.approve_settlement()
    elif action=='withdraw_settlement':
        if (d.get('relieving') or {}).get('status')=='Issued':frappe.throw('Revoke the issued letter before withdrawing settlement.')
        sep.withdraw_approval()
    elif action=='confirm_payment':
        sep.complete_exit(v.get('payment_reference'),v.get('payment_date'))
    elif action=='issue_letter':
        if cfg.get('four_authority') and frappe.session.user!=cfg.get('final_reviewer'):frappe.throw('Only configured final HR may issue letters.',frappe.PermissionError)
        issue_allowed(doc,sep,d)
        if (d.get('relieving') or {}).get('status')=='Issued':frappe.throw('Letter already issued.')
        signatory=assets.text(v.get('signature'),'Typed signatory name',True,150)
        if not v.get('consent'):frappe.throw('Confirm that you reviewed and authorize this letter.')
        if not cfg.get('letter_signatory') or signatory!=cfg['letter_signatory']:frappe.throw('Type the configured authorized signatory name exactly.')
        body=letter_body(doc,d)
        from sr_hrms.services import letterheads
        branding=letterheads.snapshot(cfg.get('letter_head') or letterheads.default_name())
        if d.get('relieving'):d.setdefault('previous_letters',[]).append(d['relieving'])
        letter=dict(status='Issued',body=body,signatory=signatory,designation=cfg.get('letter_designation',''),
                    issued_by=frappe.session.user,issued_at=now(),consent=True,
                    employee_details=letter_employee_details(doc),company=doc.company,letterhead_snapshot=branding)
        letter['hash']=hashlib.sha256(json.dumps(letter,sort_keys=True).encode()).hexdigest()
        d['relieving']=letter
        c.notify(doc,d,[c.employee_user(doc)],'Relieving letter issued')
    elif action=='revoke_letter':
        if (d.get('relieving') or {}).get('status')!='Issued':frappe.throw('No issued letter to revoke.')
        d['relieving'].update(status='Revoked',revoked_by=frappe.session.user,revoked_at=now(),reason=note)
    else:frappe.throw('Unknown exit completion action.')
    return c.persist(doc,d,action.replace('_',' ').title(),note)


@frappe.whitelist()
def letter(name, pdf=0, without_letterhead=0):
    doc=c.load(name);d=c.data(doc)
    if not assets.hr() and frappe.session.user!=c.employee_user(doc):frappe.throw('Access denied.',frappe.PermissionError)
    record=d.get('relieving') or {}
    issued=record.get('status')=='Issued'
    if not issued and not assets.hr():frappe.throw('The relieving letter has not been issued.')
    body=record['body'] if issued else letter_body(doc,d)
    cfg=d.get('settings_snapshot',{})
    from sr_hrms.services import letterheads
    from frappe.utils import cint
    branding=record.get('letterhead_snapshot') if issued else letterheads.snapshot(cfg.get('letter_head') or letterheads.default_name())
    title='Experience & Relieving Letter' if issued else 'DRAFT - Experience & Relieving Letter'
    html=frappe.render_template('templates/relieving_letter.html',dict(
        title=title, issued=issued, company=record.get('company',doc.company), reference=doc.name,
        date=formatdate(record['issued_at'] if issued else today(),'dd MMM yyyy'),
        employee=record.get('employee_details',{}) if issued else letter_employee_details(doc),
        body=body, signatory=record.get('signatory') if issued else cfg.get('letter_signatory') or 'Signatory not configured',
        designation=record.get('designation','') if issued else cfg.get('letter_designation',''),
        authorized_at=record.get('issued_at',''), digest=record.get('hash','')))
    if branding:
        html=letterheads.decorate(html,branding,bool(cint(without_letterhead)))
        if cint(pdf):
            note='Reference: '+doc.name+(' | SHA-256: '+record['hash'] if issued else ' | Draft - not issued')
            frappe.local.response.update(type='pdf',filename='relieving-letter.pdf',filecontent=letterheads.pdf_bytes(html,branding,bool(cint(without_letterhead)),note))
            return
        from urllib.parse import urlencode
        url='/api/method/sr_hrms.services.exit_completion.letter?'+urlencode(dict(name=name,pdf=1))
        html=html.replace('onclick="window.print()"','onclick="window.open(\''+escape(url,quote=True)+'\',\'_blank\')"')
        html=html.replace('</div>\n<main',' <a target="_blank" href="'+escape(url+'&without_letterhead=1',quote=True)+'">Without letterhead PDF</a></div>\n<main',1)
    frappe.local.response.update(type='download',filename='relieving-letter.html',filecontent=html,content_type='text/html; charset=utf-8',display_content_as='inline')

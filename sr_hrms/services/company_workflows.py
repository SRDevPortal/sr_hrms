"""Opt-in workflows for the configured company. No cross-site process cache."""
import hashlib
import json

import frappe
from frappe.utils import now_datetime

from sr_hrms.single_company import company

SETTINGS = 'Company Workflow Settings'


def settings_for(owner):
    if not owner or owner != company() or not frappe.db.exists('DocType', SETTINGS):
        return None
    if not frappe.db.exists(SETTINGS, {'name': owner, 'company': owner, 'enabled': 1}):
        return None
    return frappe.get_doc(SETTINGS, owner)


def route(rows, department, designation):
    matches = [r for r in rows if (not r.department or r.department == department)
               and (not r.designation or r.designation == designation)]
    if matches:
        return max(matches, key=lambda r: (bool(r.designation), bool(r.department))).checklist


def checksum(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def prepare(owner, values):
    config = settings_for(owner)
    selected = values.get('template')
    snapshot = {}
    if config and config.routing:
        department, designation = values.get('department'), values.get('designation')
        if any(r.designation for r in config.routes) and not designation:
            frappe.throw('Choose a designation to determine the joining checklist.')
        if any(r.department for r in config.routes) and not department:
            frappe.throw('Choose a department to determine the joining checklist.')
        if department and frappe.db.get_value('Department', department, 'company') != owner:
            frappe.throw('Invalid department for this company.')
        selected = route(config.routes, department, designation) or selected
        snapshot.update(template=selected, department=department, designation=designation)
    if config and config.signing:
        snapshot['agreements'] = []
        for row in config.agreements:
            payload = {key: row.get(key) for key in ('title', 'version_label', 'body', 'consent')}
            payload.update(company=owner, email=values['email'], candidate=values['candidate_name'])
            snapshot['agreements'].append(dict(text=payload, digest=checksum(payload)))
    return selected, json.dumps(snapshot) if snapshot else None


def read(doc):
    if not doc.get('workflow_snapshot'):
        return {}
    if not company() or doc.company != company():
        frappe.throw('Invalid application company.', frappe.PermissionError)
    snapshot = json.loads(doc.workflow_snapshot)
    if 'template' in snapshot and any((doc.get(k) or '') != (snapshot[k] or '')
                                      for k in ('template', 'department', 'designation')):
        frappe.throw('The assigned checklist changed. Prepare a new invitation.')
    for item in snapshot.get('agreements', []):
        text = item['text']
        if (text['company'] != doc.company or text['email'] != doc.email or
                text['candidate'] != doc.candidate_name or checksum(text) != item['digest']):
            frappe.throw('Joining document changed. Prepare a new invitation.')
        if item.get('signed') and item['signed']['application'] != doc.name:
            frappe.throw('Invalid signing record.')
    return snapshot


def require_signed(doc):
    if any(not row.get('signed') for row in read(doc).get('agreements', [])):
        frappe.throw('Sign all joining documents before continuing.')


def accept(doc, digest, typed_name, consent):
    snapshot = read(doc)
    item = next((r for r in snapshot.get('agreements', []) if r['digest'] == digest), None)
    if not item or item.get('signed'):
        frappe.throw('Refresh the document before signing.')
    config = settings_for(doc.company)
    if not config or not config.signing:
        frappe.throw('Signing is paused. Contact HR.')
    if consent not in (1, '1') or not isinstance(typed_name, str) or not typed_name.strip() or (
            typed_name.strip().casefold() != doc.candidate_name.strip().casefold()):
        frappe.throw('Type your invited name and confirm the acceptance statement.')
    item['signed'] = dict(application=doc.name, name=typed_name.strip(), at=str(now_datetime()),
                          generation=doc.generation, method='Verified invitation and typed consent')
    doc.workflow_snapshot = json.dumps(snapshot)
    return item['text']['title']


@frappe.whitelist()
def editor_options(owner=None):
    from sr_hrms.single_company import is_admin
    from sr_hrms.services.joining_schema import FIELDS, REQUIRED

    if not company() or (owner and owner != company()):
        return {}
    config = settings_for(company())
    if not config:
        return {}
    result = {}
    if config.esi_editor and frappe.has_permission('Payroll Rule', 'write'):
        result['esi'] = True
    if is_admin() and config.field_editor:
        result.update(fields=FIELDS, required=REQUIRED)
    return result


def permission(doc, user=None, permission_type=None):
    from sr_hrms.single_company import is_admin
    return bool(is_admin(user) and company() and doc.company == company())


def query(user=None):
    from sr_hrms.single_company import is_admin
    if not company() or not is_admin(user):
        return '1=0'
    return '\x60tabCompany Workflow Settings\x60.company=' + frappe.db.escape(company())


def signed_copy(row):
    """Human-readable receipt, generated from the saved snapshot, without scripts or remote assets."""
    from html import escape

    text, signed = row['text'], row['signed']
    def show(value):
        return escape(str(value), quote=True)

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{show(text['title'])}</title>
<style>body{{max-width:46rem;margin:3rem auto;padding:0 1rem;font:16px/1.55 sans-serif;color:#17354b;overflow-wrap:anywhere}}
article{{white-space:pre-wrap}}footer{{border-top:2px solid #187565;margin-top:2rem;break-inside:avoid}}small{{display:block}}</style></head>
<body><header>{show(text['company'])} · Version {show(text['version_label'])}
<h1>{show(text['title'])}</h1>{show(text['candidate'])} · {show(text['email'])}</header>
<hr><article>{show(text['body'])}</article><footer><p>{show(text['consent'])}</p>
<strong>Signed by {show(signed['name'])}</strong> · {show(signed['at'])}
<small>{show(signed['method'])} · Application {show(signed['application'])}</small>
<small>Document SHA-256 · {show(row['digest'])}</small></footer></body></html>"""

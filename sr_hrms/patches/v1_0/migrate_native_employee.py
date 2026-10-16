"""Migrate employee identities and private profiles into standard HRMS Employee.

Requires a backup and stopped workers. Existing native IDs are reused. No
employee is matched by display name, and no new login/password is invented.
"""
import frappe
from sr_hrms.patches.legacy_reader import get_legacy_doc


def execute():
    from sr_hrms.services.native_employee import install_rehearsal_fields, get_contract
    from sr_hrms.services.employee_repository import set_fields
    from sr_hrms.setup.native_master_schema import _permission
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    if not frappe.db.exists('DocType','Employee HRO'):
        return
    records=frappe.get_all('Employee HRO',fields=['name','company','employee_code','user_id'])
    from sr_hrms.setup.employee_identity_mapping import plan_employee_mapping, remap_legacy_links
    identity_map, errors = plan_employee_mapping(records,
        frappe.get_all('Employee', fields=['name','employee_number','user_id','company']),
        frappe.conf.sr_hrms_company)
    for row in records:
        if row.company != frappe.conf.sr_hrms_company:
            errors.append('Employee belongs to an unmapped company: ' + row.name)
    if errors:
        frappe.throw('Employee mapping failed: ' + '\n'.join(errors))
    existing_names = {target for target in identity_map.values() if frappe.db.exists('Employee', target)}
    children = {}
    for old,new in (('Employee Education HRO','Employee Education'),
                    ('Employee Previous Experience HRO','Employee External Work History'),
                    ('Employee Company History HRO','SR Employee Company History')):
        if not frappe.db.exists('DocType',old):
            continue
        children[old] = (new, frappe.get_all(old, fields=['name','parent']))
        for child in children[old][1]:
            if not frappe.db.exists('Employee HRO',child.parent):
                frappe.throw('Orphan employee child requires reconciliation: ' + old + ' ' + child.name)
            if frappe.db.exists('DocType',new) and frappe.db.exists(new,child.name):
                frappe.throw('Native employee child identity collision: ' + child.name)
    install_rehearsal_fields()
    sources,contract=get_contract()
    for field in sources['Employee HRO']['fields']:
        if field['fieldname']=='gender':
            for label in filter(None,field['options'].splitlines()):
                if not frappe.db.exists('Gender',label):
                    frappe.get_doc(dict(doctype='Gender',gender=label)).insert(ignore_permissions=True)
    if not frappe.db.exists('Custom DocPerm',{'parent':'Employee'}):
        for row in frappe.get_all('DocPerm',filters={'parent':'Employee'},fields=['*']):_permission('Employee',row)
    for table in ('DocPerm','Custom DocPerm'):
        for row in frappe.get_all(table,filters={'parent':'Employee HRO'},fields=['*']):_permission('Employee',row)
    frappe.clear_cache(doctype='Employee')
    before=frappe.db.count('Employee')
    previous=frappe.conf.get('sr_native_employee_backend')
    frappe.conf.sr_native_employee_backend=True
    try:
        pending={row.name:get_legacy_doc('Employee HRO',row.name) for row in records}
        _write_mapping_audit(pending, identity_map, existing_names, contract)
        # Historical data must not run onboarding, change passwords, send mail,
        # or reject an employee under today's activation rules.
        if pending:
            while pending:
                progressed=False
                for name,source in list(pending.items()):
                    if any(source.get(key) in pending for key in ('reports_to','manager')):continue
                    values={key:source.get(key) for key in contract['mapping']}
                    for key,mapping in contract['mapping'].items():
                        if mapping.get('sensitive'):
                            values[key]=source.get_password(key,raise_exception=False)
                    values={k:[dict(r) for r in v] if isinstance(v,list) else v for k,v in values.items()}
                    target = identity_map[name]
                    for key, mapping in contract['mapping'].items():
                        field = frappe.get_meta('Employee').get_field(mapping['target'])
                        if field and field.fieldtype == 'Link' and field.options in ('Employee', 'Employee HRO'):
                            values[key] = identity_map.get(values.get(key), values.get(key))
                    doc=frappe.new_doc('Employee');set_fields(doc,values);doc.employee=target
                    doc.name = target
                    from sr_hrms.services.native_employee_controller import STATUSES
                    doc.status = STATUSES.get(source.status, source.status)
                    doc.gender = source.get('gender') or None
                    doc.relieving_date = source.get('last_working_date')
                    for key in ('creation','modified','owner','modified_by','docstatus','idx'):
                        doc.set(key,source.get(key))
                    if target in existing_names:
                        native = frappe.get_doc('Employee', target)
                        updates = {}
                        # Keep populated native profile/accounting fields and its history.
                        # Only fill absent scalar fields; append source child identities below.
                        for field in doc.meta.fields:
                            key = field.fieldname
                            if field.fieldtype in ('Table', 'Table MultiSelect', 'Password',
                                                   'Section Break', 'Column Break', 'Tab Break', 'HTML', 'Button'):
                                continue
                            adopt_custom = key.startswith('custom_sr_') and not native.get('custom_sr_status')
                            if (adopt_custom or native.get(key) in (None, '')) and doc.get(key) not in (None, ''):
                                updates[key] = doc.get(key)
                        if updates:
                            frappe.db.set_value('Employee', target, updates, update_modified=False)
                    else:
                        doc.db_insert()
                    for child in doc.get_all_children():
                        # Historical company rows can themselves reference managers.
                        for field in child.meta.fields:
                            if field.fieldtype == 'Link' and field.options in ('Employee', 'Employee HRO'):
                                child.set(field.fieldname, identity_map.get(child.get(field.fieldname), child.get(field.fieldname)))
                        child.parent = target
                        child.parenttype = 'Employee'
                        if frappe.db.exists(child.doctype,child.name):
                            existing = frappe.db.get_value(child.doctype,child.name,['parent','parenttype'],as_dict=True)
                            if existing.parent != name or existing.parenttype != 'Employee HRO':
                                frappe.throw('Employee child belongs to another document: ' + child.name)
                            child.idx = (frappe.db.get_value(child.doctype,
                                {'parent':target,'parenttype':'Employee','parentfield':child.parentfield},
                                'max(idx)') or 0) + 1
                            frappe.db.set_value(child.doctype,child.name,
                                {'parent':target,'parenttype':'Employee','parentfield':child.parentfield,'idx':child.idx},update_modified=False)
                        else:
                            # Append after native rows, preserving their order and content.
                            child.idx = (frappe.db.get_value(child.doctype,
                                {'parent':target,'parenttype':'Employee','parentfield':child.parentfield},
                                'max(idx)') or 0) + 1
                            child.db_insert()
                    from frappe.utils.password import set_encrypted_password
                    for key,mapping in contract['mapping'].items():
                        if mapping.get('sensitive') and values.get(key):
                            from frappe.utils.password import get_decrypted_password
                            current = get_decrypted_password('Employee',target,mapping['target'],raise_exception=False)
                            if not current:
                                set_encrypted_password('Employee',target,values[key],mapping['target'])
                    del pending[name];progressed=True
                if not progressed:frappe.throw('Reporting hierarchy contains a cycle; no identities were guessed.')
        if frappe.db.count('Employee') != before+len(records)-len(existing_names):frappe.throw('Employee count mismatch.')
        remap_legacy_links(identity_map)
        _retarget('Employee HRO','Employee')
        for old,(new,rows) in children.items():
            # set_fields maps and copies the child rows with each employee.
            # Verify every identity and owner before retiring the old schema.
            for row in rows:
                if not frappe.db.exists(new, {'name':row.name, 'parent':identity_map[row.parent], 'parenttype':'Employee'}):
                    frappe.throw('Employee child identity was not preserved: ' + old + ' ' + row.name)
            _retarget(old,new)
            frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
        frappe.db.delete('Property Setter',{'doc_type':'Employee HRO'})
        frappe.delete_doc('DocType','Employee HRO',force=True,ignore_permissions=True)
        from sr_hrms.setup.native_employee_links import execute as fix_fetches
        fix_fetches()
        from frappe.installer import update_site_config
        frappe.db.after_commit.add(lambda:update_site_config('sr_native_employee_backend',True))
        frappe.clear_cache()
    except Exception:
        frappe.conf.sr_native_employee_backend=previous
        raise


def _write_mapping_audit(sources, mapping, existing_names, contract):
    """Keep a private, immutable source snapshot before merging populated profiles.

    Password values are excluded. The original encrypted credentials remain in
    the database backup; existing native credentials are never overwritten.
    """
    import json
    import os
    import hashlib
    from pathlib import Path
    payload = {'mapping': mapping, 'reused': sorted(existing_names), 'profiles': {}}
    for name, source in sources.items():
        payload['profiles'][name] = {key: value for key, value in source.items()
                                    if not contract['mapping'].get(key, {}).get('sensitive')
                                    and 'password' not in key.lower()}
    content = json.dumps(payload, default=str, sort_keys=True, indent=2)
    digest = hashlib.sha256(content.encode()).hexdigest()[:16]
    directory = Path(frappe.get_site_path('private', 'backups'))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ('sr-employee-mapping-' + digest + '.json')
    if not path.exists():
        descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(content)

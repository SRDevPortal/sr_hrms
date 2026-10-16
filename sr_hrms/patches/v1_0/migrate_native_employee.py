"""Migrate employee identities and private profiles into standard HRMS Employee.

Requires a backup and stopped workers. IDs and User links are retained. No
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
    for row in records:
        if row.company != frappe.conf.sr_hrms_company:
            frappe.throw('Employee belongs to an unmapped company: ' + row.name)
        for field,value in (('name',row.name),('employee_number',row.employee_code),('user_id',row.user_id)):
            if value and frappe.db.exists('Employee',{field:value}):
                frappe.throw('Review native Employee identity collision: ' + row.name + ' / ' + field)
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
                    doc=frappe.new_doc('Employee');set_fields(doc,values);doc.employee=name
                    doc.name = name
                    from sr_hrms.services.native_employee_controller import STATUSES
                    doc.status = STATUSES.get(source.status, source.status)
                    doc.gender = source.get('gender') or None
                    doc.relieving_date = source.get('last_working_date')
                    for key in ('creation','modified','owner','modified_by','docstatus','idx'):
                        doc.set(key,source.get(key))
                    doc.db_insert()
                    for child in doc.get_all_children():
                        child.parent = name
                        child.parenttype = 'Employee'
                        if frappe.db.exists(child.doctype,child.name):
                            existing = frappe.db.get_value(child.doctype,child.name,['parent','parenttype'],as_dict=True)
                            if existing.parent != name or existing.parenttype != 'Employee HRO':
                                frappe.throw('Employee child belongs to another document: ' + child.name)
                            frappe.db.set_value(child.doctype,child.name,
                                {'parenttype':'Employee','parentfield':child.parentfield},update_modified=False)
                        else:
                            child.db_insert()
                    from frappe.utils.password import set_encrypted_password
                    for key,mapping in contract['mapping'].items():
                        if mapping.get('sensitive') and values.get(key):
                            set_encrypted_password('Employee',name,values[key],mapping['target'])
                    del pending[name];progressed=True
                if not progressed:frappe.throw('Reporting hierarchy contains a cycle; no identities were guessed.')
        if frappe.db.count('Employee') != before+len(records):frappe.throw('Employee count mismatch.')
        _retarget('Employee HRO','Employee')
        for old,(new,rows) in children.items():
            # set_fields maps and copies the child rows with each employee.
            # Verify every identity and owner before retiring the old schema.
            for row in rows:
                if not frappe.db.exists(new, {'name':row.name, 'parent':row.parent, 'parenttype':'Employee'}):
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

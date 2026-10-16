"""Retire the final transaction schemas after a checked native-storage cutover.

Supporting exceptions preserve distinct concepts: punch-time corrections,
holiday work (cash OR compensatory leave), and aggregate annual tax declarations.
None is installed under an HRO name after this migration.
"""
import frappe
from frappe.utils import flt

SUPPORT = {'Attendance Regularization HRO':'Attendance Regularization',
           'Comp Off Request HRO':'Holiday Work Request',
           'Payroll Tax Declaration HRO':'Payroll Tax Declaration'}


def native_docstatus(doc):
    """Historical cancellations become native cancelled records, not drafts."""
    from sr_hrms.services.native_transactions import state
    return 2 if doc.get('status') in ('Cancelled', 'Reversed') else state(doc)


def execute():
    from sr_hrms.services.native_transactions import CONFIG, canonical
    from sr_hrms.setup.native_transaction_schema import install
    from sr_hrms.setup.native_master_schema import contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    sources = {}
    for new,spec in CONFIG.items():
        old = spec['old']
        if not frappe.db.exists('DocType',old):continue
        rows = frappe.get_all(old,fields=['*'])
        for row in rows:
            if frappe.db.exists(new,row.name):frappe.throw('Resolve native document identity collision: '+new+' '+row.name)
            if row.get('employee') and not frappe.db.exists('Employee',row.employee):
                frappe.throw('Unmapped employee: '+old+' '+row.name)
        sources[new] = rows
    for old,new in SUPPORT.items():
        if frappe.db.exists('DocType',old) and frappe.db.exists('DocType',new):
            frappe.throw('Resolve supporting schema collision: '+new)
    # Supporting targets must exist before native custom Link fields validate.
    for old,new in SUPPORT.items():
        if not frappe.db.exists('DocType',old):continue
        count = frappe.db.count(old)
        _rename_support(old,new)
        _retarget(old,new)
        if frappe.db.count(new)!=count:frappe.throw('Supporting document count changed: '+new)
    # Install all native field definitions before moving dependency-linked rows.
    install()
    before = {dt:frappe.db.count(dt) for dt in sources}
    for new,rows in sources.items():
        spec = CONFIG[new]
        for row in rows:
            values = dict(row)
            for old_field,new_field in spec['field_mapping'].items():
                values[new_field] = values.pop(old_field,None)
            values.update(doctype=new,custom_sr_managed=1)
            doc = frappe.get_doc(values)
            canonical(doc)
            doc.docstatus = native_docstatus(doc)
            doc.db_insert()
        # Existing native child rows were migrated independently, preserving IDs.
        for field in contract(new)['fields']:
            if field['fieldtype']=='Table':
                frappe.db.set_value(field['options'], {'parenttype':spec['old']}, 'parenttype',new,update_modified=False)
                for row in rows:
                    frappe.db.set_value(field['options'], {'parenttype':new,'parent':row.name},
                        'docstatus',frappe.db.get_value(new,row.name,'docstatus'),update_modified=False)
                if new == 'Payroll Entry':
                    frappe.db.set_value(field['options'],{'parenttype':new,'parentfield':'employee_details'},
                                        'parentfield','employees',update_modified=False)
    # Native leave records already on this local site need the custom UI's
    # balance snapshot, not another allocation or another ledger credit.
    for row in frappe.get_all('Leave Allocation',filters={'custom_sr_managed':0},fields=['*']):
        if not frappe.db.get_value('Employee',row.employee,'custom_sr_status'):
            continue  # Unrelated ERPNext leave allocations retain their own workflow.
        used = -flt(frappe.db.sql('SELECT SUM(leaves) FROM `tabLeave Ledger Entry` WHERE employee=%s AND leave_type=%s AND leaves<0 AND docstatus=1 AND from_date>=%s AND to_date<=%s',
            (row.employee,row.leave_type,row.from_date,row.to_date))[0][0])
        period = frappe.db.get_value('Leave Period',{'company':row.company,'from_date':['<=',row.from_date],'to_date':['>=',row.to_date]},'name')
        frappe.db.set_value('Leave Allocation',row.name,dict(custom_sr_managed=1,status='Active',
            leave_period=period,allocated_leaves=row.new_leaves_allocated,
            carried_forward_leaves=row.unused_leaves,total_allocated_leaves=row.total_leaves_allocated,
            used_leaves=used,balance_leaves=flt(row.total_leaves_allocated)-used),update_modified=False)
    for row in frappe.get_all('Leave Policy Assignment',filters={'custom_sr_managed':0},fields=['*']):
        if not frappe.db.get_value('Employee',row.employee,'custom_sr_status'):
            continue
        frappe.db.set_value('Leave Policy Assignment',row.name,dict(custom_sr_managed=1,status='Active',
            company=frappe.db.get_value('Employee',row.employee,'company'),from_date=row.effective_from,to_date=row.effective_to),update_modified=False)
    for old,new in SUPPORT.items():
        if not frappe.db.exists('DocType',old):continue
        count = frappe.db.count(old)
        _rename_support(old,new)
        _retarget(old,new)
        if frappe.db.count(new)!=count:frappe.throw('Supporting document count changed: '+new)
    for new,rows in sources.items():
        old=CONFIG[new]['old']
        if frappe.db.count(new)!=before[new]+len(rows):frappe.throw('Native transaction count changed: '+new)
        _retarget(old,new)
    for new in sources:
        old=CONFIG[new]['old']
        frappe.db.delete('Property Setter',{'doc_type':old})
        frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
    remaining = frappe.get_all('DocType',filters={'module':'SR HRMS','name':['like','% HRO']},pluck='name')
    if remaining:frappe.throw('Unmigrated schemas remain: '+', '.join(remaining))
    frappe.clear_cache()


def _rename_support(old, new):
    developer, in_patch = frappe.conf.developer_mode, frappe.flags.in_patch
    frappe.conf.developer_mode, frappe.flags.in_patch = 0, True
    try:
        frappe.rename_doc('DocType',old,new,force=True,show_alert=False,rebuild_search=False)
        frappe.clear_cache()
    finally:
        frappe.conf.developer_mode, frappe.flags.in_patch = developer, in_patch

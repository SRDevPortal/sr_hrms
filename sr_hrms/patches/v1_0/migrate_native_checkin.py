"""Copy immutable historical punches to native Employee Checkin.

Importing history does not replay new-punch rules (today's active status or a
closed attendance period). Every source identity, timestamp and User reference
is preserved; normal new writes use both native and application validation.
"""
import frappe
from frappe.utils import get_datetime


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    old,new='Employee Checkin HRO','Employee Checkin'
    if not frappe.db.exists('DocType',old):return
    rows=frappe.get_all(old,fields=['*'],order_by='time asc')
    for row in rows:
        if not frappe.db.exists('Employee',row.employee):frappe.throw('Unmapped punch employee: '+row.name)
        if row.log_type not in {'IN','OUT'} or not row.time:frappe.throw('Invalid historical punch: '+row.name)
        if frappe.db.exists(new,row.name) or frappe.db.exists(new,{'employee':row.employee,'time':row.time,'log_type':row.log_type}):
            frappe.throw('Review existing native punch before merging: '+row.name)
        if row.company != frappe.conf.sr_hrms_company:frappe.throw('Unmapped punch company.')
    install()
    before=frappe.db.count(new)
    fields=[f['fieldname'] for f in contract(new)['fields'] if f['fieldtype'] not in {'Section Break','Column Break'}]
    for row in rows:
        values={key:row.get(key) for key in fields}
        values['imported_record_id']=values.get('imported_record_id') or None
        doc=frappe.get_doc(dict(values,doctype=new,name=row.name))
        doc.time=get_datetime(row.time)
        for key in ('creation','modified','owner','modified_by','docstatus','idx'):doc.set(key,row.get(key))
        doc.db_insert()
    if frappe.db.count(new)!=before+len(rows):frappe.throw('Punch count changed during migration.')
    _retarget(old,new)
    frappe.db.delete('Property Setter',{'doc_type':old})
    frappe.delete_doc('DocType',old,force=True,ignore_permissions=True)
    frappe.clear_cache()

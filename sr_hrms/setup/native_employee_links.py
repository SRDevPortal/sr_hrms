"""Retarget dependent fetch expressions to native Employee field names."""
import frappe
from sr_hrms.services.employee_repository import fieldname
from frappe.custom.doctype.property_setter.property_setter import make_property_setter


def execute():
    if not frappe.conf.get('sr_native_employee_backend'):return
    for dt in frappe.get_all('DocType',pluck='name'):
        meta=frappe.get_meta(dt)
        links={f.fieldname for f in meta.fields if f.fieldtype=='Link' and f.options=='Employee'}
        if not links:continue
        for field in meta.fields:
            value=field.fetch_from or ''
            if value.count('.')!=1:continue
            link,key=value.split('.')
            if link in links and fieldname(key)!=key:
                make_property_setter(dt,field.fieldname,'fetch_from',link+'.'+fieldname(key),'Small Text')
    frappe.clear_cache()

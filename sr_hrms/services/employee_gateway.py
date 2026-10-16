"""Compatibility entry points for established service payloads during cutover.

Only the retired Employee identifier is translated. Native framework functions
are unchanged; every other DocType follows its original code path.
"""
import frappe
from sr_hrms.services import employee_repository as employees

LEGACY_EMPLOYEE = 'Employee HRO'


def enabled():
    return True  # Employee HRO storage has been retired; never fall back to it.


def storage_doctype():
    return 'Employee' if enabled() else LEGACY_EMPLOYEE


def _type(doctype):
    return 'SR Employee Company History' if enabled() and doctype=='Employee Company History HRO' else doctype


def _references(values):
    if not enabled() or not isinstance(values, dict):
        return values
    return {key: ('Employee' if key in {'reference_doctype', 'ref_doctype', 'attached_to_doctype',
                  'share_doctype', 'allow'} and value == LEGACY_EMPLOYEE else value)
            for key, value in values.items()}


def get_doc(*args,**kwargs):
    if args and isinstance(args[0], dict):
        from sr_hrms.services.native_transactions import CONFIG
        if args[0].get('doctype') in CONFIG:
            value = dict(args[0]); value.setdefault('custom_sr_managed', 1)
            args = (value, *args[1:])
    if enabled() and args and isinstance(args[0],dict):
        value=dict(args[0])
        reference={"Version":"ref_doctype","File":"attached_to_doctype","DocShare":"share_doctype","User Permission":"allow"}.get(value.get("doctype"))
        if not reference and 'reference_doctype' in value:
            reference = 'reference_doctype'
        if reference and value.get(reference)==LEGACY_EMPLOYEE:
            value[reference]="Employee"
            args=(value,*args[1:])
    if enabled() and args and isinstance(args[0],dict) and args[0].get('doctype')==LEGACY_EMPLOYEE:
        return employees.get_doc(args[0])
    if enabled() and args and args[0]==LEGACY_EMPLOYEE:
        return employees.get_doc(*args[1:],**kwargs)
    return frappe.get_doc(*args,**kwargs)


def get_all(doctype,*args,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:
        if args:raise ValueError('Employee list parameters must be named')
        return employees.get_all(**kwargs)
    if 'filters' in kwargs: kwargs['filters'] = _references(kwargs['filters'])
    return frappe.get_all(_type(doctype),*args,**kwargs)


def get_list(doctype,*args,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:
        if args:raise ValueError('Employee list parameters must be named')
        return employees.get_list(**kwargs)
    if 'filters' in kwargs: kwargs['filters'] = _references(kwargs['filters'])
    return frappe.get_list(_type(doctype),*args,**kwargs)


def get_value(doctype,*args,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:
        if 'filters' in kwargs:kwargs['name']=kwargs.pop('filters')
        if 'fieldname' in kwargs:kwargs['field']=kwargs.pop('fieldname')
        return employees.get_value(*args,**kwargs)
    if args: args = (_references(args[0]), *args[1:])
    if 'filters' in kwargs: kwargs['filters'] = _references(kwargs['filters'])
    return frappe.db.get_value(_type(doctype),*args,**kwargs)


def exists(doctype,*args,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:return employees.exists(*args,**kwargs)
    if args: args = (_references(args[0]), *args[1:])
    if 'filters' in kwargs: kwargs['filters'] = _references(kwargs['filters'])
    return frappe.db.exists(_type(doctype),*args,**kwargs)


def count(doctype,*args,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:return employees.count(*args,**kwargs)
    return frappe.db.count(_type(doctype),*args,**kwargs)


def has_permission(doctype,*args,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:
        doctype='Employee'
        if isinstance(kwargs.get('doc'),employees.EmployeeView):kwargs['doc']=kwargs['doc'].native
    return frappe.has_permission(doctype,*args,**kwargs)


def get_meta(doctype,*args,**kwargs):
    return frappe.get_meta('Employee' if enabled() and doctype==LEGACY_EMPLOYEE else doctype,*args,**kwargs)


def set_value(doctype,name,field,value=None,**kwargs):
    if enabled() and doctype==LEGACY_EMPLOYEE:
        doctype="Employee"
        name=employees.filters(name)
        field={employees.fieldname(k):v for k,v in field.items()} if isinstance(field,dict) else employees.fieldname(field)
    return frappe.db.set_value(doctype,name,field,value,**kwargs)

"""Translate the existing employee API vocabulary to standard Employee storage.

This is an explicit repository, not a framework monkey patch. Callers keep their
payload contract; all queries and document writes target the native table.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

import frappe


@lru_cache(maxsize=1)
def contract():
    return json.loads((Path(__file__).parents[1] / 'setup/contracts/employee_mapping.json').read_text())


def fieldname(key):
    return contract()['mapping'].get(key, {}).get('target', key)


def filters(values):
    if not values or isinstance(values, str):
        return values
    if isinstance(values, dict):
        return {fieldname(k):v for k,v in values.items()}
    result = []
    for item in values:
        item = list(item)
        if len(item) == 4:
            if item[0] in ('Employee','Employee HRO'):
                item[0] = 'Employee'
                item[1] = fieldname(item[1])
        elif len(item) in (2,3):
            item[0] = fieldname(item[0])
        else:
            raise ValueError('Unsupported employee filter')
        result.append(item)
    return result


def select_field(expression):
    # Only simple fields/aliases are accepted by the legacy employee callers.
    # Arbitrary SQL is not rewritten because substitutions could change literals.
    if expression == '*': return '*'
    match = re.fullmatch(r'([A-Za-z_][A-Za-z_0-9]*)(?:\s+as\s+([A-Za-z_][A-Za-z_0-9]*))?', expression, re.I)
    if not match:
        raise ValueError('Use an explicit native query for this employee expression: ' + expression)
    source, alias = match.groups()
    return fieldname(source) + (' as ' + (alias or source) if alias or fieldname(source)!=source else '')


def order_by(value):
    if not value: return value
    parts=[]
    for item in value.split(','):
        match=re.fullmatch(r'\s*([A-Za-z_][A-Za-z_0-9]*)(?:\s+(asc|desc))?\s*',item,re.I)
        if not match:raise ValueError('Unsupported employee ordering')
        parts.append(fieldname(match[1]) + (' '+match[2] if match[2] else ''))
    return ', '.join(parts)


def _query(method, **kwargs):
    for key in ('filters','or_filters'):
        if key in kwargs:kwargs[key]=filters(kwargs[key])
    requested=kwargs.get('fields')
    if isinstance(requested,str):requested=[requested]
    if requested:kwargs['fields']=[select_field(x) for x in requested]
    if kwargs.get('pluck'):kwargs['pluck']=fieldname(kwargs['pluck'])
    for key in ('order_by','group_by'):
        if kwargs.get(key):kwargs[key]=order_by(kwargs[key])
    rows=method('Employee',**kwargs)
    if requested and '*' in requested and not kwargs.get('as_list'):
        return [project(row) for row in rows]
    return rows


def get_all(**kwargs):
    return _query(frappe.get_all,**kwargs)


def get_list(**kwargs):
    return _query(frappe.get_list,**kwargs)


def get_value(name=None, field='name', **kwargs):
    requested=[field] if isinstance(field,str) else field
    translated=[select_field(x) for x in requested]
    value=frappe.db.get_value('Employee',filters(name),translated[0] if isinstance(field,str) else translated,**kwargs)
    return value


def exists(name=None, **kwargs):
    return frappe.db.exists('Employee',filters(name),**kwargs)


def count(where=None, **kwargs):
    where=kwargs.pop('filters',where)
    return frappe.db.count('Employee',filters(where),**kwargs)


def project(values):
    result=frappe._dict(values)
    for source, mapping in contract()['mapping'].items():
        if mapping['target'] in values:
            result[source]=values[mapping['target']]
    return result


def set_fields(doc, values):
    for key,value in values.items():
        if key=='doctype':continue
        child_map=contract().get('child_mappings',{}).get(key)
        if child_map and value:
            value=[{child_map.get(k,k):v for k,v in row.items() if k!='doctype'} for row in value]
        if isinstance(value,list):
            value=[{k:v for k,v in row.items() if k not in {'doctype','parent','parenttype','parentfield'}} if isinstance(row,dict) else row for row in value]
        doc.set(fieldname(key),value)


def get_doc(name=None, **values):
    if isinstance(name,dict) and 'doctype' not in name:
        doc=frappe.get_doc('Employee', filters(name), **values)
    elif isinstance(name,dict):
        doc=frappe.new_doc('Employee')
        set_fields(doc,name)
    elif name:
        doc=frappe.get_doc('Employee',name,**values)
    else:
        doc=frappe.new_doc('Employee')
        set_fields(doc,values)
    return EmployeeView(doc)


class EmployeeView:
    """Legacy property names over one native Document; never a second record."""
    def __init__(self,doc):object.__setattr__(self,'native',doc)

    def __getattr__(self,key):
        if key in contract()['mapping']:return self.get(key)
        return getattr(self.native,key)

    def __setattr__(self,key,value):self.set(key,value)

    def get(self,key,default=None):
        value=self.native.get(fieldname(key),default)
        mapping=contract().get('child_mappings',{}).get(key)
        if mapping:
            return [frappe._dict({source:row.get(target) for source,target in mapping.items()}) for row in value or []]
        return value

    def set(self,key,value):
        set_fields(self.native,{key:value});return self

    def update(self,values):
        set_fields(self.native,values);return self

    def as_dict(self,**kwargs):return project(self.native.as_dict(**kwargs))

    def get_doc_before_save(self):
        old=self.native.get_doc_before_save()
        return EmployeeView(old) if old else None

    def get_password(self,key,**kwargs):return self.native.get_password(fieldname(key),**kwargs)

    def db_set(self,key,value=None,**kwargs):
        if isinstance(key,dict):key={fieldname(k):v for k,v in key.items()}
        else:key=fieldname(key)
        self.native.db_set(key,value,**kwargs);return self

    def append(self,key,value):
        child_map=contract().get('child_mappings',{}).get(key,{})
        return self.native.append(fieldname(key),{child_map.get(k,k):v for k,v in value.items() if k!='doctype'})

    def save(self,**kwargs):self.native.save(**kwargs);return self

    def insert(self,**kwargs):self.native.insert(**kwargs);return self

    def reload(self):self.native.reload();return self

"""Custom form layouts and scoped permissions for standard employment masters."""
import json
from pathlib import Path

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter as _make_property_setter


def make_property_setter(doctype, fieldname, property, value, property_type, **kwargs):
    """Avoid rewriting unchanged metadata during repeated migration checks."""
    existing = frappe.db.get_value('Property Setter', {'doc_type':doctype,
        'field_name':fieldname,'property':property}, ['value','property_type'],as_dict=True)
    if existing and str(existing.value or '') == str(value if value is not None else '') and existing.property_type == property_type:
        return
    return _make_property_setter(doctype,fieldname,property,value,property_type,**kwargs)

MASTERS = ("Department", "Designation", "Employment Type", "Employee Grade", "Shift Type", "Branch", "Holiday List", "Leave Period")
EXTRA_NATIVE_TYPES = ("Employee Checkin", "Leave Type", "Salary Component", "Shift Assignment", "Leave Policy Detail", "Leave Policy", "Salary Detail", "Payroll Employee Detail")
LABELS = {"Department": "department_name", "Designation": "designation_name",
          "Employment Type": "employee_type_name", "Employee Grade": "grade_name", "Shift Type": "shift_name", "Branch": "branch", "Holiday List": "holiday_list_name", "Leave Period": "period_name"}


def contract(doctype):
    spec = json.loads((Path(__file__).parent / "contracts" / (frappe.scrub(doctype) + ".json")).read_text())
    for field in spec.get("fields", []):
        if field.get("label"):
            field["label"] = field["label"].replace(" HRO", "")
    return spec


def install(doctypes=None):
    create_custom_fields({"Holiday": [{"fieldname":"holiday_type", "fieldtype":"Select",
        "label":"Holiday Type", "options":"Public\nCompany\nOptional\nSpecial\nNH\nDH", "default":"Public", "in_list_view":1}]}, update=True)
    for dt in (doctypes if doctypes is not None else MASTERS + EXTRA_NATIVE_TYPES):
        spec = contract(dt)
        meta = frappe.get_meta(dt)
        allowed = {"fieldname", "fieldtype", "options", "label", "default", "description",
                   "hidden", "read_only", "permlevel", "in_list_view", "in_standard_filter", "fetch_from",
                   "precision", "depends_on", "read_only_depends_on", "mandatory_depends_on"}
        additions = [{k: v for k, v in f.items() if k in allowed}
                     for f in spec["fields"] if not meta.has_field(f["fieldname"])]
        create_custom_fields({dt: additions}, update=True)
        meta = frappe.get_meta(dt)
        for field in meta.fields:
            outside_layout = field.fieldname not in spec["field_order"]
            derived_required = outside_layout and field.reqd and not field.default
            make_property_setter(dt, field.fieldname, "hidden", int(outside_layout and not derived_required), "Check")
            if derived_required:
                # Canonical values are filled by the adapter before validation;
                # preserve server mandatory checks without duplicate form inputs.
                make_property_setter(dt, field.fieldname, 'depends_on', 'eval:false', 'Data')
        for field in spec["fields"]:
            for prop, kind in (("label", "Data"), ("hidden", "Check"), ("read_only", "Check"), ("in_list_view", "Check")):
                make_property_setter(dt, field["fieldname"], prop,
                                     field.get(prop, 0 if kind == "Check" else ""), kind)
            for prop in ('depends_on', 'read_only_depends_on', 'mandatory_depends_on', 'precision'):
                if prop in field:
                    make_property_setter(dt, field['fieldname'], prop, field[prop], 'Data')
        order = spec["field_order"] + [f.fieldname for f in meta.fields if f.fieldname not in spec["field_order"]]
        make_property_setter(dt, None, "field_order", json.dumps(order), "Data", for_doctype=True)
        for prop in ("title_field", "search_fields"):
            if prop in spec:
                make_property_setter(dt, None, prop, spec[prop], "Data", for_doctype=True)
        if 'show_title_field_in_link' in spec:
            make_property_setter(dt, None, 'show_title_field_in_link',
                                 spec['show_title_field_in_link'], 'Check', for_doctype=True)
        if not frappe.db.exists("Custom DocPerm", {"parent": dt}):
            for row in frappe.get_all("DocPerm", filters={"parent": dt}, fields=["*"]):
                _permission(dt, row)
        for row in spec["permissions"]:
            _permission(dt, row)
        # Preserve existing site grants; add submit/cancel only on submittable
        # transaction types in their own migration, never to these masters.
        frappe.clear_cache(doctype=dt)
        if dt == 'Shift Assignment':
            reconcile_shift_assignment_permissions()
            create_custom_fields({dt:[dict(fieldname='custom_sr_managed', fieldtype='Check', hidden=1, read_only=1)]}, update=True)
            for field in ('from_date', 'to_date', 'start_date', 'end_date', 'shift_type', 'status', 'employee_name'):
                make_property_setter(dt, field, 'allow_on_submit', 1, 'Check')
        if dt in ('Leave Policy', 'Leave Policy Detail'):
            for field in spec['fields']:
                if field['fieldtype'] not in {'Section Break', 'Column Break'}:
                    make_property_setter(dt, field['fieldname'], 'allow_on_submit', 1, 'Check')
            if dt == 'Leave Policy':
                make_property_setter(dt, 'title', 'allow_on_submit', 1, 'Check')
                # Policies auto-submit on first save. Frappe's Update action
                # requires submit permission, even for allow_on_submit fields.
                # Reconcile existing installations as well as fresh installs.
                for row in spec['permissions']:
                    if row.get('write'):
                        frappe.db.set_value('Custom DocPerm', {
                            'parent': dt, 'role': row['role'],
                            'permlevel': row.get('permlevel', 0),
                        }, 'submit', 1)
                frappe.clear_cache(doctype=dt)


def _permission(dt, row):
    key = {"parent": dt, "role": row["role"], "permlevel": row.get("permlevel", 0)}
    if frappe.db.exists("Custom DocPerm", key):
        return
    allowed = {f.fieldname for f in frappe.get_meta("Custom DocPerm").fields}
    values = {k: v for k, v in row.items() if k in allowed}
    frappe.get_doc(dict(values, doctype="Custom DocPerm", parent=dt,
                        parenttype="DocType", parentfield="permissions")).insert(ignore_permissions=True)


def reconcile_shift_assignment_permissions():
    """Reconcile existing sites as native assignments submit on first save."""
    for row in contract('Shift Assignment')['permissions']:
        if not row.get('write'):
            continue
        _permission('Shift Assignment', row)
        frappe.db.set_value('Custom DocPerm', {
            'parent': 'Shift Assignment', 'role': row['role'],
            'permlevel': row.get('permlevel', 0),
        }, {'submit': 1, 'cancel': 1, 'amend': 1})
    frappe.clear_cache(doctype='Shift Assignment')

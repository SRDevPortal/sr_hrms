"""Keep the existing company profile layout on the standard Company model."""
import json
from pathlib import Path

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter


def contract():
    return json.loads((Path(__file__).parent / "contracts/company.json").read_text())


def install():
    source = contract()
    meta = frappe.get_meta("Company")
    additions = []
    allowed = {"fieldname", "fieldtype", "options", "label", "default", "description",
               "hidden", "read_only", "permlevel", "in_list_view"}
    for field in source["fields"]:
        if not meta.has_field(field["fieldname"]):
            additions.append({k: v for k, v in field.items() if k in allowed})
    create_custom_fields({"Company": additions}, update=True)
    meta = frappe.get_meta("Company")
    # Presentation changes only. Native accounting fields and validations remain.
    visible = set(source["field_order"])
    for field in meta.fields:
        make_property_setter("Company", field.fieldname, "hidden", int(field.fieldname not in visible), "Check")
    for field in source["fields"]:
        if field["fieldname"] == "off_day_work_benefit":
            make_property_setter("Company", field["fieldname"], "options", field["options"], "Text")
        for prop, kind in (("label", "Data"), ("hidden", "Check"), ("read_only", "Check"), ("permlevel", "Int")):
            make_property_setter("Company", field["fieldname"], prop,
                                 field.get(prop, 0 if kind in {"Check", "Int"} else ""), kind)
    order = source["field_order"] + [f.fieldname for f in meta.fields if f.fieldname not in visible]
    make_property_setter("Company", None, "field_order", json.dumps(order), "Data", for_doctype=True)
    make_property_setter("Company", None, "title_field", "company_name", "Data", for_doctype=True)
    # Frappe switches to Custom DocPerm as soon as any row exists. Seed all
    # upstream permissions first, then extend only the existing application roles.
    if not frappe.db.exists("Custom DocPerm", {"parent": "Company"}):
        permissions = frappe.get_all("DocPerm", filters={"parent": "Company"}, fields=["*"])
        for row in permissions:
            _permission(row)
    for row in source["permissions"]:
        _permission(row)
    frappe.clear_cache(doctype="Company")


def _permission(row):
    key = {"parent": "Company", "role": row["role"], "permlevel": row.get("permlevel", 0)}
    if frappe.db.exists("Custom DocPerm", key):
        return
    allowed = {f.fieldname for f in frappe.get_meta("Custom DocPerm").fields}
    values = {k: v for k, v in row.items() if k in allowed}
    frappe.get_doc(dict(values, doctype="Custom DocPerm", parent="Company",
                        parenttype="DocType", parentfield="permissions")).insert(ignore_permissions=True)

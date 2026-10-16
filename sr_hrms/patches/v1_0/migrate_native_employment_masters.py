"""Migrate four employment masters using native controllers, preserving record IDs."""
import frappe

from sr_hrms.setup.native_master_schema import MASTERS, LABELS, contract, install


def execute():
    sources = {}
    for target in ("Department", "Designation", "Employment Type", "Employee Grade"):
        old = target + " HRO"
        if not frappe.db.exists("DocType", old):
            continue
        rows = frappe.get_all(old, fields=["*"], order_by="lft" if target == "Department" else "creation")
        for row in rows:
            if frappe.db.exists(target, row.name):
                frappe.throw(f"Migration target already exists: {target} {row.name}. Review before merging.")
            label = LABELS[target]
            source_label = "employment_type_name" if target == "Employment Type" else label
            native_meta = frappe.get_meta(target)
            if native_meta.has_field(label):
                filters = {label: row[source_label]}
                if native_meta.has_field("company"):
                    filters["company"] = row.company
                if frappe.db.exists(target, filters):
                    frappe.throw(f"Review duplicate master label before migration: {target} {row[source_label]}")
            if row.company != frappe.conf.get("sr_hrms_company"):
                frappe.throw("Unmapped employment master company: " + old)
        sources[target] = rows
    install()
    for target, rows in sources.items():
        old = target + " HRO"
        for row in rows:
            values = {}
            for field in contract(target)["fields"]:
                key = field["fieldname"]
                if key in {"lft", "rgt", "old_parent"}:
                    continue  # Let standard NestedSet rebuild the hierarchy.
                source = "employment_type_name" if key == "employee_type_name" else key
                values[key] = row.get(source)
            doc = frappe.get_doc(dict(values, doctype=target))
            doc.insert(set_name=row.name, ignore_permissions=True)
            label = LABELS[target]
            if doc.get(label) != values[label]:
                frappe.throw(f"Native naming changed the migrated {target} label.")
            frappe.db.set_value(target, doc.name, {key: row[key] for key in
                ("creation", "modified", "owner", "modified_by")}, update_modified=False)
        _retarget(old, target)
        frappe.db.delete("Property Setter", {"doc_type": old})
        frappe.delete_doc("DocType", old, force=True, ignore_permissions=True)
    frappe.clear_cache()


def _retarget(old, target):
    # Record IDs are unchanged, so Link values and Dynamic Link document IDs
    # remain valid. Only their DocType discriminators and schema targets change.
    from frappe.model.rename_doc import get_link_fields
    # Earlier patches renamed/retired schemas in this same migration process.
    frappe.flags.link_fields = {}
    from frappe.model.dynamic_links import get_dynamic_link_map
    # Workspaces use Dynamic Link -> DocType; ordinary Link discovery does not
    # include these. Preserve their labels while updating the actual target.
    for field in get_dynamic_link_map().get("DocType", []):
        if not frappe.db.exists('DocType',field.parent):
            continue
        if not frappe.get_meta(field.parent).issingle:
            frappe.db.set_value(field.parent, {field.options: "DocType", field.fieldname: old},
                                field.fieldname, target, update_modified=False)
    for field in get_link_fields(old):
        if not frappe.db.exists('DocType',field.parent):
            continue  # Link discovery can retain a retired source during a patch batch.
        if field.issingle:
            values = [frappe.db.get_single_value(field.parent, field.fieldname)]
        else:
            values = frappe.get_all(field.parent, pluck=field.fieldname, distinct=True)
        for value in filter(None, values):
            if not frappe.db.exists(target, value):
                frappe.throw(f"Unmapped {old} reference: {field.parent}.{field.fieldname}")
    for field in get_dynamic_link_map().get(old, []):
        if not frappe.db.exists('DocType',field.parent):
            continue
        if frappe.get_meta(field.parent).issingle:
            if frappe.db.get_single_value(field.parent, field.options) == old:
                frappe.db.set_single_value(field.parent, field.options, target)
        else:
            frappe.db.set_value(field.parent, {field.options: old}, field.options, target, update_modified=False)
    for dt in ("DocField", "Custom Field"):
        frappe.db.set_value(dt, {"options": old, "fieldtype": ["in", ["Link", "Table", "Table MultiSelect"]]},
                            "options", target, update_modified=False)
    frappe.db.set_value("Property Setter", {"property": "options", "value": old}, "value", target, update_modified=False)
    for field in get_link_fields("DocType"):
        if not frappe.db.exists('DocType',field.parent):
            continue
        if field.parent in {"DocType", "DocField", "DocPerm", "Custom DocPerm", "Custom Field", "Property Setter"}:
            continue
        if not field.issingle:
            frappe.db.set_value(field.parent, {field.fieldname: old}, field.fieldname, target, update_modified=False)

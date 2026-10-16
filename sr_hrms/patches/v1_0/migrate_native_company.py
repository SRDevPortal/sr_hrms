"""Move the single legacy company profile and references to standard Company.

The target must be explicitly configured. Accounting identities are retained;
company display names do not rename accounting records. Run with workers stopped
and a database backup: schema additions can commit MariaDB DDL.
"""
import frappe
from sr_hrms.patches.legacy_reader import get_legacy_doc

OLD = "Company HRO"
NEW = "Company"


def execute():
    from sr_hrms.setup.native_company_schema import install, contract
    target = frappe.conf.get("sr_hrms_company")
    if not frappe.db.exists("DocType", OLD):
        install()
        return
    names = frappe.get_all(OLD, pluck="name")
    if len(names) != 1 or names[0] != frappe.conf.get("hro_company"):
        frappe.throw("Company migration requires exactly one explicitly configured legacy company.")
    if not target or not frappe.db.exists(NEW, target):
        frappe.throw("Configure sr_hrms_company with the existing standard Company before migrating.")
    target = frappe.db.get_value(NEW, {"name": target}, "name")
    old_name = names[0]
    old = get_legacy_doc(OLD, old_name)
    native = frappe.get_doc(NEW, target)
    if old.country != native.country or old.default_currency != native.default_currency:
        frappe.throw("Company country/currency mismatch: review the target accounting company first.")
    # All existing identities must resolve before changing metadata.
    from frappe.model.rename_doc import get_link_fields
    # Preflight cached links before the attendance DocTypes were renamed.
    frappe.flags.link_fields = {}
    fields = get_link_fields(OLD)
    for field in fields:
        if not field.issingle and frappe.db.exists(field.parent, {
            field.fieldname: ["not in", [old_name, ""]],
        }):
            frappe.throw(f"Unmapped legacy company reference: {field.parent}.{field.fieldname}")
    install()
    values = {}
    for field in contract()["fields"]:
        key = field["fieldname"]
        if field["fieldtype"] in {"Section Break", "Column Break", "Tab Break"}:
            continue
        if key in {"abbr", "country", "default_currency"}:
            continue  # Native accounting identity must never be silently overwritten.
        source = "phone" if key == "phone_no" else key
        values[key] = old.get(source)
    frappe.db.set_value(NEW, target, values, update_modified=False)
    _relink(fields, old_name, target)
    # Configure the existing workflows to use exactly the same native company ID.
    from frappe.installer import update_site_config
    frappe.db.after_commit.add(lambda: update_site_config("hro_company", target))
    frappe.conf.hro_company = target
    frappe.db.delete("Property Setter", {"doc_type": OLD})
    frappe.delete_doc("DocType", OLD, force=True, ignore_permissions=True)
    frappe.clear_cache()


def _relink(fields, old_name, target):
    from frappe.model.dynamic_links import get_dynamic_link_map
    # Remap document references together with their discriminator: Files,
    # Comments, Versions, User Permissions and custom Dynamic Link fields.
    for field in get_dynamic_link_map().get(OLD, []):
        meta = frappe.get_meta(field.parent)
        if meta.issingle:
            if frappe.db.get_single_value(field.parent, field.options) == OLD:
                value = frappe.db.get_single_value(field.parent, field.fieldname)
                if value != old_name:
                    frappe.throw("Unmapped dynamic company reference: " + field.parent)
                frappe.db.set_single_value(field.parent, {field.options: NEW, field.fieldname: target})
        else:
            for row in frappe.get_all(field.parent, filters={field.options: OLD},
                                      fields=["name", field.fieldname]):
                if row[field.fieldname] != old_name:
                    frappe.throw("Unmapped dynamic company reference: " + field.parent)
                frappe.db.set_value(field.parent, row.name,
                    {field.options: NEW, field.fieldname: target}, update_modified=False)
    for field in fields:
        if field.issingle:
            if frappe.db.get_single_value(field.parent, field.fieldname) == old_name:
                frappe.db.set_single_value(field.parent, field.fieldname, target)
        else:
            frappe.db.set_value(field.parent, {field.fieldname: old_name},
                                field.fieldname, target, update_modified=False)
    for dt, parent in (("DocField", "parent"), ("Custom Field", "dt")):
        frappe.db.set_value(dt, {"options": OLD, "fieldtype": ["in", ["Link", "Table", "Table MultiSelect"]]},
                            "options", NEW, update_modified=False)
    frappe.db.set_value("Property Setter", {"property": "options", "value": OLD}, "value", NEW, update_modified=False)
    # DocType references in workspaces, reports, print formats and search cards.
    from frappe.model.rename_doc import get_link_fields
    for field in get_link_fields("DocType"):
        if field.parent in {"DocType", "DocField", "DocPerm", "Custom DocPerm", "Custom Field", "Property Setter"}:
            continue
        if not field.issingle:
            frappe.db.set_value(field.parent, {field.fieldname: OLD}, field.fieldname, NEW, update_modified=False)

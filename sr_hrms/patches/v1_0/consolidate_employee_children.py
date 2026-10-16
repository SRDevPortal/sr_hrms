"""Use one supporting child schema for custom and standard Employee forms."""
import frappe

CHILDREN = ("Employee Address", "Employee Dependent", "Employee Document", "Employee Emergency Contact")


def execute():
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    for base in CHILDREN:
        old, new = base + " HRO", "SR " + base
        if not frappe.db.exists("DocType", old):
            continue
        frappe.reload_doc("sr_hrms", "doctype", frappe.scrub(new))
        source = frappe.get_meta(old)
        target = frappe.get_meta(new)
        if not source.istable or not target.istable:
            frappe.throw("Expected Employee child tables: " + base)
        for field in source.fields:
            candidate = target.get_field(field.fieldname)
            if not candidate or candidate.fieldtype != field.fieldtype or (candidate.options or "") != (field.options or ""):
                frappe.throw("Employee child schema mismatch: " + base + "." + field.fieldname)
        rows = frappe.get_all(old, fields=["*"])
        for row in rows:
            if frappe.db.exists(new, row.name):
                frappe.throw("Employee child ID already exists: " + row.name)
        before = frappe.db.count(new)
        for row in rows:
            values = dict(row, doctype=new)
            # Child rows have no independent workflow. Validate their field
            # content and links while retaining the owning Employee identity.
            doc = frappe.get_doc(values)
            doc._validate_mandatory()
            doc._validate_links()
            doc.db_insert()
        if frappe.db.count(new) != before + len(rows):
            frappe.throw("Employee child count mismatch: " + base)
        _retarget(old, new)
        frappe.db.delete("Property Setter", {"doc_type": old})
        frappe.delete_doc("DocType", old, force=True, ignore_permissions=True)
        frappe.clear_cache()

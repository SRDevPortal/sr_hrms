"""Consolidate employee children, including interrupted earlier migrations."""
import frappe

CHILDREN = ("Employee Address", "Employee Dependent", "Employee Document", "Employee Emergency Contact")
SYSTEM_COLUMNS = {"name", "creation", "modified", "modified_by", "owner", "docstatus", "idx",
                  "parent", "parentfield", "parenttype", "_user_tags", "_comments", "_assign", "_liked_by"}


def execute():
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    for base in CHILDREN:
        old, new = base + " HRO", "SR " + base
        registered = bool(frappe.db.exists("DocType", old))
        # Deleted DocType metadata does not imply its historical SQL rows were
        # copied. Recover them while the owning legacy Employee still exists.
        recover = (not registered and frappe.db.exists("DocType", "Employee HRO")
                   and frappe.db.table_exists(old))
        if not registered and not recover:
            continue
        source = frappe.get_meta(old, cached=False) if registered else None
        table = frappe.qb.DocType(old)
        rows = frappe.qb.from_(table).select(table.star).run(as_dict=True)
        source_columns = set(frappe.db.get_table_columns(old))
        # Snapshot source before any import. Never reload an existing target:
        # reload_doc deletes/reinserts metadata and can block other sessions.
        if not frappe.db.exists("DocType", new):
            frappe.reload_doc("sr_hrms", "doctype", frappe.scrub(new))
        target = frappe.get_meta(new, cached=False)
        if not target.istable or (source and not source.istable):
            frappe.throw("Expected Employee child tables: " + base)
        missing = source_columns - SYSTEM_COLUMNS - set(frappe.db.get_table_columns(new))
        if missing:
            frappe.throw("Unmapped employee child columns: " + old + " " + ", ".join(sorted(missing)))
        if source:
            for field in source.fields:
                if field.fieldname not in source_columns:
                    continue
                candidate = target.get_field(field.fieldname)
                if not candidate or candidate.fieldtype != field.fieldtype or (candidate.options or "") != (field.options or ""):
                    frappe.throw("Employee child schema mismatch: " + base + "." + field.fieldname)
        compare_fields = (source_columns - SYSTEM_COLUMNS) | {"parent", "parenttype", "parentfield", "idx"}
        missing_rows = []
        for row in rows:
            existing = frappe.db.get_value(new, row.name, "*", as_dict=True)
            if existing:
                assert_same_child(row, existing, compare_fields, new)
            else:
                if row.parenttype != "Employee HRO" or not frappe.db.exists("Employee HRO", row.parent):
                    frappe.throw("Orphan employee child requires reconciliation: " + old + " " + row.name)
                missing_rows.append(row)
        before = frappe.db.count(new)
        for row in missing_rows:
            # Historical rows retain IDs and values without today's onboarding
            # or mandatory-field rules rejecting otherwise valid old data.
            frappe.get_doc(dict(row, doctype=new)).db_insert()
        if frappe.db.count(new) != before + len(missing_rows):
            frappe.throw("Employee child row count mismatch: " + base)
        for row in rows:
            assert_same_child(row, frappe.db.get_value(new, row.name, "*", as_dict=True), compare_fields, new)
        _retarget(old, new)
        frappe.db.delete("Property Setter", {"doc_type": old})
        if registered:
            frappe.delete_doc("DocType", old, force=True, ignore_permissions=True)
        frappe.clear_cache()


def assert_same_child(source, target, fields, doctype):
    if not target or any(source.get(field) != target.get(field) for field in fields):
        frappe.throw("Conflicting employee child requires reconciliation: " + doctype + " " + source["name"])

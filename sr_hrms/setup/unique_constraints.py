"""Repair existing duplicate keys before installing the application's indexes.

Only the explicitly listed business keys are reconciled. No financial amounts
are combined and no document workflow hooks are replayed during migration.
Run with traffic/workers drained, under the deployment migration lock.
"""
import json
import os
from pathlib import Path
from uuid import uuid4

import frappe


# Dependency order matters: remapping a master can create duplicate child keys.
CONSTRAINTS = (
    ("Employee", ["company", "employee_number"], "uniq_employee_company_code"),
    ("Attendance Device", ["company", "device_identifier"], "uniq_attendance_device_company_identifier"),
    ("Salary Component", ["company", "component_name"], "uniq_salary_component_company_name"),
    ("Salary Structure", ["company", "structure_name"], "uniq_salary_structure_company_name"),
    ("Payroll Cycle", ["company", "period_name"], "uniq_payroll_period_company_name"),
    ("Leave Allocation", ["employee", "leave_type", "leave_period"], "uniq_leave_allocation_employee_type_period"),
    ("Attendance", ["employee", "attendance_date"], "uniq_attendance_employee_date"),
    ("Employee Checkin", ["company", "source", "imported_record_id"], "uniq_checkin_import"),
    ("Device Sync Log", ["attendance_device", "sync_reference"], "uniq_device_sync_reference"),
)

# Native records need not have the custom HRMS identity. Missing identity is
# not evidence that two employees, allocations or salary masters are the same.
OPTIONAL_IDENTITIES = {
    "Employee": "employee_number", "Employee Checkin": "imported_record_id",
    "Salary Component": "component_name", "Salary Structure": "structure_name",
    "Leave Allocation": "leave_period",
}


def quote(identifier):
    return "`" + identifier.replace("`", "``") + "`"


def duplicate_groups(doctype, fields):
    columns = ", ".join(quote(field) for field in fields)
    present = " AND ".join(f"{quote(field)} IS NOT NULL" for field in fields)
    # GROUP BY uses the index's DB collation, including case/trailing spaces.
    return frappe.db.sql(
        f"SELECT {columns} FROM {quote('tab' + doctype)} WHERE {present} "
        f"GROUP BY {columns} HAVING COUNT(*) > 1", as_dict=True)


def _rows(doctype, fields, group):
    where = " AND ".join(f"{quote(field)}=%s" for field in fields)
    return frappe.db.sql(
        f"SELECT * FROM {quote('tab' + doctype)} WHERE {where} "
        "ORDER BY CASE docstatus WHEN 1 THEN 0 WHEN 0 THEN 1 ELSE 2 END, "
        "modified DESC, creation DESC, name ASC FOR UPDATE",
        tuple(group[field] for field in fields), as_dict=True)


def _archive(payload):
    directory = Path(frappe.get_site_path("private", "backups"))
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ("sr-unique-repair-" + uuid4().hex + ".json")
    descriptor = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, default=str, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    return str(path)


def _references(doctype, old):
    """Snapshot real Link/Dynamic Link references, including singletons."""
    from frappe.model.rename_doc import get_link_fields
    from frappe.model.dynamic_links import get_dynamic_links
    specs = [(f.parent, f.fieldname, None) for f in get_link_fields(doctype)]
    # A migration may have populated references using SQL: the normal cached
    # distinct-doctype map can be stale, and does not handle singletons reliably.
    specs += [(f.parent, f.fieldname, f.options) for f in get_dynamic_links()]
    # These Frappe audit/attachment references are Data fields in some releases.
    specs += [("File", "attached_to_name", "attached_to_doctype"),
              ("Version", "docname", "ref_doctype"),
              ("HR Message", "reference_name", "reference_doctype")]
    refs = []
    for parent, field, discriminator in sorted(set(specs), key=str):
        if not frappe.db.exists("DocType", parent):
            continue
        meta = frappe.get_meta(parent)
        if meta.is_virtual or not meta.has_field(field):
            continue
        filters = {field: old}
        if discriminator:
            filters[discriminator] = doctype
        if meta.issingle:
            values = frappe.db.get_singles_dict(parent)
            if all(values.get(k) == v for k, v in filters.items()):
                refs.append(dict(doctype=parent, field=field, single=True, rows=[values]))
        elif frappe.db.table_exists(parent):
            rows = frappe.get_all(parent, filters=filters, fields=["*"], limit_page_length=0)
            if rows:
                refs.append(dict(doctype=parent, field=field, single=False, rows=rows))
    return refs


def reconcile(doctype, fields):
    repaired = 0
    for group in duplicate_groups(doctype, fields):
        rows = _rows(doctype, fields, group)
        winner = rows[0]
        for loser in rows[1:]:
            children = []
            for field in frappe.get_meta(doctype).get_table_fields():
                children.extend(dict(doctype=field.options, row=row) for row in frappe.get_all(
                    field.options, filters={"parent": loser.name, "parenttype": doctype},
                    fields=["*"], limit_page_length=0))
            refs = _references(doctype, loser.name)
            # Failure to persist this evidence must stop BEFORE any deletion.
            _archive(dict(version=1, operation="planned_duplicate_reconciliation",
                          doctype=doctype, key=dict(group), retained=dict(winner),
                          removed=dict(loser), children=children, references=refs,
                          rule="submitted, then draft, then cancelled; latest modified/creation; name"))
            for ref in refs:
                for row in ref["rows"]:
                    # Do not create a self-referential amendment/manager chain.
                    replacement = (None if ref["doctype"] == doctype and
                                   row.get("name") == winner.name and
                                   ref["field"] in ("amended_from", "reports_to")
                                   else winner.name)
                    if ref["single"]:
                        frappe.db.set_single_value(ref["doctype"], ref["field"], replacement)
                    else:
                        frappe.db.set_value(ref["doctype"], row.name, ref["field"],
                                            replacement, update_modified=False)
            for child in children:
                frappe.db.delete(child["doctype"], {"name": child["row"].name,
                                 "parent": loser.name, "parenttype": doctype})
            frappe.db.delete(doctype, {"name": loser.name})
            frappe.clear_document_cache(doctype, loser.name)
            frappe.clear_document_cache(doctype, winner.name)
            repaired += 1
    return repaired


def ensure_constraints():
    from sr_hrms.setup.deployment_migration import acquire_migration_lock
    acquire_migration_lock()
    available = [item for item in CONSTRAINTS if frappe.db.table_exists(item[0])]
    for doctype, field in OPTIONAL_IDENTITIES.items():
        if frappe.db.table_exists(doctype) and frappe.db.has_column(doctype, field):
            frappe.db.sql(f"UPDATE {quote('tab' + doctype)} SET {quote(field)}=NULL "
                          f"WHERE {quote(field)}=''")
    if any(duplicate_groups(dt, fields) for dt, fields, _ in available):
        # Master remapping may collide with an existing dependent unique key.
        # Drop only our keys and reinstall ALL of them after reconciliation.
        for dt, _, index in available:
            if frappe.db.sql(f"SHOW INDEX FROM {quote('tab' + dt)} WHERE Key_name=%s", index):
                frappe.db.sql_ddl(f"ALTER TABLE {quote('tab' + dt)} DROP INDEX {quote(index)}")
        try:
            for dt, fields, _ in available:
                reconcile(dt, fields)
            for dt, fields, _ in available:
                if duplicate_groups(dt, fields):
                    raise RuntimeError("Duplicate keys remain in " + dt)
        except Exception:
            frappe.db.rollback()
            raise
    for dt, fields, index in available:
        # Do not swallow integrity/DDL errors, even on repeat migration.
        _add_unique(dt, fields, index)
    verify_constraints()


def _add_unique(doctype, fields, index):
    # Scope existence checks to THIS database. Some supported Frappe releases'
    # add_unique query is not schema-qualified and can see another site's key
    # when a database account has access to multiple databases.
    rows = frappe.db.sql(f"SHOW INDEX FROM {quote('tab' + doctype)} WHERE Key_name=%s",
                         index, as_dict=True)
    if rows:
        columns = [r.Column_name for r in sorted(rows, key=lambda r: r.Seq_in_index)]
        if columns == fields and not any(r.Non_unique for r in rows):
            return
        frappe.db.sql_ddl(f"ALTER TABLE {quote('tab' + doctype)} DROP INDEX {quote(index)}")
    columns = ", ".join(quote(field) for field in fields)
    frappe.db.sql_ddl(f"ALTER TABLE {quote('tab' + doctype)} ADD UNIQUE {quote(index)} ({columns})")


def verify_constraints():
    checked = 0
    for dt, fields, index in CONSTRAINTS:
        if not frappe.db.table_exists(dt):
            continue
        rows = frappe.db.sql(f"SHOW INDEX FROM {quote('tab' + dt)} WHERE Key_name=%s",
                             index, as_dict=True)
        columns = [r.Column_name for r in sorted(rows, key=lambda r: r.Seq_in_index)]
        if columns != fields or any(r.Non_unique for r in rows):
            raise RuntimeError("Missing or incorrect HRMS unique index: " + index)
        if duplicate_groups(dt, fields):
            raise RuntimeError("Duplicate HRMS business keys remain in " + dt)
        checked += 1
    return checked

"""Fail-closed, offline Employee draft planner. Does not insert/submit records.

Callers must explicitly supply field mappings and record-ID mappings. Unmapped
populated fields block the draft unless explicitly archived. Decisions about
which joining date/status to use belong in a reviewed migration specification.
"""
from sr_hrms.setup.standard_hrms_audit import fields

METADATA = {"doctype", "name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"}


def plan_employee(source, target_schema, field_map, link_map, archive_fields=()):
    if source.get("doctype") != "Employee HRO" or target_schema.get("name") != "Employee":
        raise ValueError("This prototype supports Employee HRO -> Employee only")
    target_fields = fields(target_schema)
    draft = {"doctype": "Employee"}
    errors = []
    archived = []
    used_targets = set()
    for source_name, target_name in field_map.items():
        if target_name in used_targets:
            errors.append(f"Multiple source fields map to {target_name}")
        used_targets.add(target_name)
        if target_name not in target_fields:
            errors.append(f"Unknown target field: {target_name}")
            continue
        value = source.get(source_name)
        if value is None or value == "":
            continue
        field = target_fields[target_name]
        if field["fieldtype"] in {"Table", "Table MultiSelect", "Dynamic Link"}:
            errors.append(f"Dedicated child/dynamic-link migration required: {source_name}")
            continue
        if field["fieldtype"] == "Link":
            key = (field.get("options"), value)
            if key not in link_map:
                errors.append(f"Missing record mapping: {source_name}")
                continue
            value = link_map[key]
        if field["fieldtype"] == "Select" and value not in (field.get("options") or "").split("\n"):
            errors.append(f"Unsupported target option: {source_name}")
            continue
        draft[target_name] = value
    for name, value in source.items():
        if name in METADATA or name in field_map or value is None or value == "" or value == []:
            continue
        if name in archive_fields:
            archived.append(name)
        else:
            errors.append(f"Unmapped populated source field: {name}")
    for name, field in target_fields.items():
        if field.get("reqd") and (name not in draft or draft[name] is None or draft[name] == ""):
            errors.append(f"Required target value must be explicitly resolved: {name}")
    return {"source_id": source.get("name"), "ready_for_controller_validation": not errors,
            "draft": draft if not errors else None, "errors": errors,
            "archive_fields": archived, "writes_performed": 0,
            "controller_validation_performed": False}

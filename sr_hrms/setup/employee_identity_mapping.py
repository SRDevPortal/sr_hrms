"""Deterministic employee reuse shared by preflight and the migration patch."""
from collections import defaultdict


def normalized(value):
    return str(value or "").strip().casefold()


def plan_employee_mapping(legacy, native, company):
    indexes = {key: defaultdict(list) for key in ("name", "employee_number", "user_id")}
    for row in native:
        for key, index in indexes.items():
            if normalized(row.get(key)):
                index[normalized(row[key])].append(row)
    mapping, errors, claimed = {}, [], {}
    seen = {key: set() for key in ("employee_number", "user_id")}
    source_names = {normalized(row["name"]) for row in legacy}
    for row in legacy:
        name = row["name"]
        candidates = {}
        for key, value in (("name", name), ("employee_number", row.get("employee_code")),
                           ("user_id", row.get("user_id"))):
            value = normalized(value)
            if not value:
                continue
            if key in seen:
                if value in seen[key]:
                    errors.append(f"Employee {name}: duplicate legacy {key}")
                seen[key].add(value)
            for candidate in indexes[key].get(value, []):
                candidates[candidate["name"]] = candidate
        if len(candidates) > 1:
            errors.append(f"Employee {name}: identity keys match different native employees: " + ", ".join(sorted(candidates)))
            continue
        candidate = next(iter(candidates.values()), None)
        target = candidate["name"] if candidate else name
        if candidate:
            if normalized(candidate.get("company")) != normalized(company):
                errors.append(f"Employee {name}: matching Employee {target} belongs to another company")
            if (row.get("user_id") and candidate.get("user_id")
                    and normalized(row["user_id"]) != normalized(candidate["user_id"])):
                errors.append(f"Employee {name}: matching Employee {target} has a different login")
            if normalized(target) != normalized(name) and normalized(target) in source_names:
                errors.append(f"Employee {name}: target {target} is another legacy employee identity")
        if normalized(target) in claimed:
            errors.append(f"Employees {claimed[normalized(target)]} and {name} map to the same Employee {target}")
        claimed[normalized(target)] = name
        mapping[name] = target
    return mapping, errors


def remap_legacy_links(mapping):
    """Rewrite values before changing Link targets; native history keeps its IDs."""
    import frappe
    from frappe.model.rename_doc import get_link_fields
    from frappe.model.dynamic_links import get_dynamic_links

    frappe.flags.link_fields = {}
    old = "Employee HRO"
    # Frappe stores these document IDs as Data, so Dynamic Link discovery
    # cannot find them. Move both columns before the generic DocType retarget.
    for doctype, type_field, name_field in (
            ("File", "attached_to_doctype", "attached_to_name"),
            ("Version", "ref_doctype", "docname")):
        for source, target in mapping.items():
            frappe.db.set_value(doctype, {type_field: old, name_field: source},
                {type_field: "Employee", name_field: target}, update_modified=False)
    for field in get_link_fields(old):
        if not frappe.db.exists("DocType", field.parent):
            continue
        for source, target in mapping.items():
            if source == target:
                continue
            if field.issingle:
                if frappe.db.get_single_value(field.parent, field.fieldname) == source:
                    frappe.db.set_single_value(field.parent, field.fieldname, target)
            else:
                frappe.db.set_value(field.parent, {field.fieldname: source}, field.fieldname,
                                    target, update_modified=False)
    for field in get_dynamic_links():
        if not frappe.db.exists("DocType", field.parent):
            continue
        if frappe.get_meta(field.parent).issingle:
            if frappe.db.get_single_value(field.parent, field.options) == old:
                source = frappe.db.get_single_value(field.parent, field.fieldname)
                if source:
                    if source not in mapping:
                        frappe.throw("Unmapped dynamic Employee reference: " + field.parent)
                    frappe.db.set_single_value(field.parent,
                        {field.fieldname: mapping[source], field.options: "Employee"})
        else:
            for row in frappe.get_all(field.parent, filters={field.options: old},
                                      fields=["name", field.fieldname]):
                source = row[field.fieldname]
                if source and source not in mapping:
                    frappe.throw("Unmapped dynamic Employee reference: " + field.parent + " " + row.name)
                frappe.db.set_value(field.parent, row.name,
                    {field.fieldname: mapping.get(source, source), field.options: "Employee"}, update_modified=False)

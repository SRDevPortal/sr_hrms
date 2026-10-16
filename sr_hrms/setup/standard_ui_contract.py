"""Build a lossless schema contract for the existing Employee UI.

Planning only: no hooks, database writes, API overrides or UI redirects.
Native fields are reused only for explicitly compatible representations.
Sensitive Password fields remain Password fields, never plain Data fields.
"""
from copy import deepcopy

from sr_hrms.setup.standard_hrms_audit import fields, LAYOUT


RENAMES = {
    "work_location": "branch",
    "full_name": "employee_name",
    "current_company_joining_date": "date_of_joining",
    "mobile_no": "cell_number",
    "employee_code": "employee_number",
    "previous_experience": "external_work_history",
}
STANDARD_CHILDREN = {
    "education": ("Employee Education", {"institution": "school_univ", "specialization": "maj_opt_subj",
                                           "to_year": "year_of_passing", "score": "class_per"}),
    "previous_experience": ("Employee External Work History", {"employer": "company_name"}),
}
LINK_TARGETS = {
    "Branch": "Branch",
    "Company": "Company", "Employee HRO": "Employee",
    "Department": "Department", "Designation": "Designation",
    "Employment Type": "Employment Type", "Employee Grade": "Employee Grade",
    "Employee Transfer": "Employee Transfer",
}


def employee_contract(source, native, all_sources, all_targets):
    if source.get("name") != "Employee HRO" or native.get("name") != "Employee":
        raise ValueError("Employee schemas are required")
    target_fields = fields(native)
    mapping, custom_fields, children = {}, [], {}
    decisions = []
    child_mappings, child_extensions = {}, {}

    def custom_field(field):
        # Preserve field semantics and visual metadata, but do not copy old
        # fetch/depends expressions: they need a separate UI adapter review.
        allowed = {"fieldtype", "label", "options", "reqd", "read_only",
                   "permlevel", "precision", "length", "description"}
        spec = {k: deepcopy(v) for k, v in field.items() if k in allowed}
        spec["fieldname"] = "custom_sr_" + field["fieldname"]
        option = field.get("options")
        if field["fieldtype"] == "Link":
            if option in LINK_TARGETS:
                spec["options"] = LINK_TARGETS[option]
            elif option in all_sources:
                decisions.append({"field": field["fieldname"],
                    "blocker": "Supporting master needs explicit migration", "doctype": option})
        if field["fieldtype"] in {"Table", "Table MultiSelect"}:
            child = all_sources.get(option)
            if not child:
                raise ValueError("Missing child schema: " + str(option))
            child_name = option if option.startswith("SR ") else "SR " + option.removesuffix(" HRO")
            spec["options"] = child_name
            child_spec = deepcopy(child)
            child_spec["name"] = child_name
            child_spec["fields"] = []
            for f in child.get("fields", []):
                copied = deepcopy(f)
                if copied.get("fieldtype") == "Link":
                    old = copied.get("options")
                    copied["options"] = LINK_TARGETS.get(old, old)
                    if old in all_sources and old not in LINK_TARGETS:
                        decisions.append({"field": option + "." + f["fieldname"],
                            "blocker": "Child link needs explicit migration", "doctype": old})
                child_spec["fields"].append(copied)
            children[child_name] = child_spec
            decisions.append({"field": field["fieldname"],
                "blocker": "Review native child-table equivalence before installing supporting table"})
        return spec

    for name, field in fields(source).items():
        candidate = RENAMES.get(name, name)
        dest = target_fields.get(candidate)
        if name in STANDARD_CHILDREN and STANDARD_CHILDREN[name][0] in all_targets:
            child_name, renames = STANDARD_CHILDREN[name]
            if not dest or dest.get("fieldtype") != "Table" or dest.get("options") != child_name:
                raise ValueError("Standard Employee child table is incompatible: " + name)
            native_child = fields(all_targets[child_name])
            child_map, extensions = {}, []
            for key, child_field in fields(all_sources[field["options"]]).items():
                target = renames.get(key, key)
                existing = native_child.get(target)
                compatible = existing and (existing["fieldtype"] == child_field["fieldtype"] or
                    child_field["fieldtype"] == "Data" and existing["fieldtype"] in {"Small Text", "Text"})
                if compatible:
                    child_map[key] = target
                else:
                    spec = {k: deepcopy(v) for k, v in child_field.items()
                            if k in {"fieldtype", "label", "options", "description", "permlevel"}}
                    spec["fieldname"] = "custom_sr_" + key
                    spec["reqd"] = 0
                    extensions.append(spec)
                    child_map[key] = spec["fieldname"]
            child_mappings[name] = child_map
            child_extensions[child_name] = extensions
            mapping[name] = {"target": candidate, "storage": "standard"}
            continue
        compatible = bool(dest and field["fieldtype"] == dest["fieldtype"])
        if field["fieldtype"] in {"Select", "Link"}:
            expected = LINK_TARGETS.get(field.get("options"), field.get("options"))
            compatible = compatible and expected == dest.get("options")
        if field["fieldtype"] in {"Table", "Table MultiSelect", "Dynamic Link", "Password"}:
            compatible = False
        if candidate in {m["target"] for m in mapping.values()}:
            compatible = False
        if compatible:
            mapping[name] = {"target": candidate, "storage": "standard"}
        else:
            spec = custom_field(field)
            custom_fields.append(spec)
            mapping[name] = {"target": spec["fieldname"], "storage": "custom"}
        if field.get("fieldtype") == "Password":
            mapping[name]["sensitive"] = True
        if field.get("fetch_from") or field.get("depends_on"):
            decisions.append({"field": name, "blocker": "Review existing form expression in UI adapter"})

    decisions.extend([
        {"field": "status", "blocker": "Define native lifecycle for Pending Onboarding and On Leave; never silently activate"},
        {"field": "login_email", "blocker": "Rewire automatic login provisioning and prevent duplicate employee creation"},
        {"field": "gender", "blocker": "Map UI choices to installed Gender master values without inventing a value"},
        {"field": "company", "blocker": "Require explicit HRO-to-standard company ID mapping and single-company permissions"},
    ])
    required = [name for name, f in target_fields.items()
                if f.get("reqd") and name not in {m["target"] for m in mapping.values()}]
    return {"source": source["name"], "target": native["name"], "mapping": mapping,
            "custom_fields": custom_fields, "supporting_children": children,
            "child_mappings": child_mappings, "child_extensions": child_extensions,
            "mandatory_native_fields_to_resolve": required, "review_required": decisions,
            "ready_for_activation": False, "writes_performed": 0,
            "ui_layout": {"field_order": source.get("field_order", []),
                          "layout_fields": [f for f in source.get("fields", []) if f["fieldtype"] in LAYOUT]}}


def translate_values(values, contract, link_ids, source_schema):
    """Offline scalar projection. Reject unknown fields and unresolved links.

    Child rows and encrypted values deliberately require dedicated adapters;
    this function must never pretend they have been migrated.
    """
    result = {}
    source_fields = fields(source_schema)
    for name, value in values.items():
        if name not in contract["mapping"]:
            raise ValueError("Unmapped UI field: " + name)
        field = source_fields[name]
        if field["fieldtype"] in {"Password", "Table", "Table MultiSelect", "Dynamic Link"}:
            raise ValueError("Dedicated adapter required: " + name)
        if value not in (None, "") and field["fieldtype"] == "Link":
            key = (field["options"], value)
            if key not in link_ids:
                raise ValueError("Explicit link mapping required: " + name)
            value = link_ids[key]
        result[contract["mapping"][name]["target"]] = value
    return result

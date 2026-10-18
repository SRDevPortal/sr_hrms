"""Compile the existing Employee form for standard Employee storage.

Pure transformation: installation is deliberately separate from compilation.
Unsupported expressions fail closed instead of losing conditional validation.
"""
from copy import deepcopy
import re

from sr_hrms.setup.standard_hrms_audit import LAYOUT


def compile_layout(source, contract):
    mapping = {key: value["target"] for key, value in contract["mapping"].items()}
    source_fields = {field["fieldname"]: field for field in source["fields"]}
    order = source.get("field_order") or list(source_fields)
    if len(order) != len(set(order)) or set(order) != set(source_fields):
        raise ValueError("Employee layout must contain every source field exactly once")
    for name, field in source_fields.items():
        if field["fieldtype"] in LAYOUT:
            mapping[name] = "custom_sr_ui_" + name
        elif name not in mapping:
            raise ValueError("Missing storage mapping: " + name)
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("Duplicate target field in Employee layout")

    result = []
    custom = {f["fieldname"]: f for f in contract["custom_fields"]}
    for name in order:
        original = source_fields[name]
        field = deepcopy(original)
        if field.get("label"):
            field["label"] = field["label"].replace(" HRO", "")
        target = mapping[name]
        field["fieldname"] = target
        if target in custom:
            field["options"] = custom[target].get("options")
        elif name in contract.get("child_mappings", {}):
            from sr_hrms.setup.standard_ui_contract import STANDARD_CHILDREN
            field["options"] = STANDARD_CHILDREN[name][0]
        elif field["fieldtype"] == "Link":
            from sr_hrms.setup.standard_ui_contract import LINK_TARGETS
            field["options"] = LINK_TARGETS.get(field.get("options"), field.get("options"))
        if field["fieldtype"] in {"Link", "Table", "Table MultiSelect"} and str(field.get("options", "")).endswith(" HRO"):
            raise ValueError("Unresolved HRO reference: " + name)
        if field.get("fetch_from"):
            # Linked document fields need their own schema mapping, not a
            # substitution based on the current Employee document.
            raise ValueError("Explicit fetch mapping required: " + name)
        for key in ("depends_on", "mandatory_depends_on", "read_only_depends_on"):
            if field.get(key):
                field[key] = translate_condition(field[key], mapping)
        result.append(field)
    return {"doctype": "Employee", "fields": result,
            "field_order": [mapping[name] for name in order], "mapping": mapping}


def translate_condition(expression, mapping):
    if not expression.startswith("eval:"):
        if expression not in mapping:
            raise ValueError("Unknown dependency field: " + expression)
        return mapping[expression]
    # Only the existing declarative comparison syntax is supported. Do not
    # rewrite arbitrary JavaScript or strings containing doc.field text.
    match = re.fullmatch(r"eval:doc\.([A-Za-z_][A-Za-z_0-9]*)\s*(!==|===|!=|==)\s*('([^'\\]*)'|\"([^\"\\]*)\")", expression)
    if not match or match[1] not in mapping:
        raise ValueError("Unsupported form expression: " + expression)
    return "eval:doc." + mapping[match[1]] + " " + match[2] + " " + match[3]

"""Offline schema migration preflight. Reads JSON only; never writes to a site.

Matching names indicate candidates, NOT equivalent business behavior. Every
source field is reported, including fields that would otherwise be lost.
"""
import argparse
import json
from pathlib import Path

LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading"}


def schemas(root):
    result = {}
    for path in Path(root).rglob("doctype/*/*.json"):
        if path.stem != path.parent.name:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("doctype") == "DocType":
            result[doc["name"]] = doc
    return result


def fields(doc):
    return {f["fieldname"]: f for f in doc.get("fields", [])
            if f.get("fieldtype") not in LAYOUT}


def compare(source, target):
    source_fields, target_fields = fields(source), fields(target)
    mapping = []
    for name, field in source_fields.items():
        dest = target_fields.get(name)
        issues = []
        if not dest:
            issues.append("no_same_name_target_field")
        else:
            if field["fieldtype"] != dest["fieldtype"]:
                issues.append("field_type_differs")
            if field.get("options", "") != dest.get("options", ""):
                issues.append("options_or_link_target_differs")
            if field.get("fieldtype") in {"Link", "Dynamic Link", "Table", "Table MultiSelect"}:
                issues.append("record_id_mapping_required")
        mapping.append({"source": name, "source_type": field["fieldtype"],
                        "source_options": field.get("options"),
                        "target": name if dest else None,
                        "target_type": dest.get("fieldtype") if dest else None,
                        "target_options": dest.get("options") if dest else None,
                        "issues": issues,
                        "behavior_verified": False})
    return {"source": source["name"], "target_candidate": target["name"],
            "source_submittable": bool(source.get("is_submittable")),
            "target_submittable": bool(target.get("is_submittable")),
            "submission_lifecycle_differs": bool(source.get("is_submittable")) != bool(target.get("is_submittable")),
            "mandatory_target_fields_without_same_name_source": [
                name for name, field in target_fields.items()
                if field.get("reqd") and name not in source_fields],
            "fields": mapping}


def audit(source, targets):
    mapped, unresolved = [], []
    for name, doc in sorted(source.items()):
        candidate = name.removesuffix(" HRO")
        if candidate in targets:
            mapped.append(compare(doc, targets[candidate]))
        else:
            unresolved.append({"source": name, "child_table": bool(doc.get("istable")),
                               "reason": "No same-name standard candidate; manual feature mapping required"})
    return {"scope": "static schemas only; no data migrated or business equivalence asserted",
            "source_count": len(source), "candidate_count": len(mapped),
            "unresolved_count": len(unresolved), "candidates": mapped, "unresolved": unresolved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", action="append", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    targets = {}
    for root in args.target:
        targets.update(schemas(root))
    source = schemas(args.source)
    if not source or not targets:
        parser.error("Source and target schema sets must both be nonempty")
    report = audit(source, targets)
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("source_count", "candidate_count", "unresolved_count")}))


if __name__ == "__main__":
    main()

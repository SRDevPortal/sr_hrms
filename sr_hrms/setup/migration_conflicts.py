"""Read-only migration diagnostics for the server's Administrator CLI."""
from collections import defaultdict

import frappe


def normalized(value):
    return str(value or "").strip().casefold()


def employee_conflicts(legacy, native, target_company):
    """Describe identity overlaps without choosing a person or modifying records."""
    indexes = {key: defaultdict(list) for key in ("name", "employee_number", "user_id")}
    for row in native:
        for key in indexes:
            if normalized(row.get(key)):
                indexes[key][normalized(row.get(key))].append(row)
    result = []
    for source in legacy:
        matched = {}
        for field, value in (("name", source.get("name")),
                             ("employee_number", source.get("employee_code")),
                             ("user_id", source.get("user_id"))):
            if not normalized(value):
                continue
            for candidate in indexes[field].get(normalized(value), []):
                entry = matched.setdefault(candidate["name"], {"record": candidate, "matched_fields": []})
                entry["matched_fields"].append(field)
        if not matched:
            continue
        candidates = []
        for name, item in matched.items():
            candidate = item["record"]
            same_company = normalized(candidate.get("company")) == normalized(target_company)
            strong_match = same_company and {"employee_number", "user_id"}.issubset(item["matched_fields"])
            candidates.append({"native_employee": name, "company": candidate.get("company"),
                "employee_number": candidate.get("employee_number"), "matched_fields": item["matched_fields"],
                "same_target_company": same_company,
                "review_action": "compare_profiles_for_reuse" if strong_match else "review_identity_and_user_link"})
        result.append({"legacy_employee": source["name"], "employee_code": source.get("employee_code"),
            "multiple_native_candidates": len(candidates) > 1, "candidates": candidates})
    return result


def inspect():
    """Run with bench execute; deliberately not exposed as an HTTP endpoint."""
    if frappe.session.user != "Administrator":
        frappe.throw("Run migration diagnostics as the server Administrator.", frappe.PermissionError)
    from sr_hrms.setup.deployment_migration import _targets
    target_company = frappe.conf.get("sr_hrms_company")
    if not target_company:
        companies = frappe.get_all("Company", pluck="name")
        if len(companies) == 1:
            target_company = companies[0]
    legacy = (frappe.get_all("Employee HRO", fields=["name", "employee_code", "user_id"])
              if frappe.db.exists("DocType", "Employee HRO") else [])
    native = frappe.get_all("Employee", fields=["name", "employee_number", "user_id", "company"])
    identity = []
    for old, new in _targets().items():
        if old == "Employee HRO" or not frappe.db.exists("DocType", old) or not frappe.db.exists("DocType", new):
            continue
        native_names = {normalized(name) for name in frappe.get_all(new, pluck="name")}
        for name in frappe.get_all(old, pluck="name"):
            if normalized(name) in native_names:
                identity.append({"source_doctype": old, "target_doctype": new, "record": name})
    labels = []
    for old, new, old_field, new_field in (
            ("Salary Component HRO", "Salary Component", "component_name", "salary_component"),
            ("Leave Type HRO", "Leave Type", "leave_type_name", "leave_type_name")):
        if not frappe.db.exists("DocType", old):
            continue
        existing = defaultdict(list)
        for row in frappe.get_all(new, fields=["name", new_field]):
            existing[normalized(row.get(new_field))].append(row.name)
        for row in frappe.get_all(old, fields=["name", old_field]):
            if normalized(row.get(old_field)) in existing:
                labels.append({"source_doctype": old, "legacy_record": row.name,
                    "target_doctype": new, "native_records": existing[normalized(row.get(old_field))]})
    return {"read_only": True, "target_company": target_company,
        "legacy_employee_count": len(legacy), "native_employee_count": len(native),
        "employee_conflicts": employee_conflicts(legacy, native, target_company),
        "other_identity_conflicts": identity, "master_label_conflicts": labels,
        "next_step": "Review the listed records before choosing reuse or correcting an incorrect User link. No data was changed."}

"""Clean presentation text while retaining existing navigation and permission IDs."""

import re

import frappe


def clean_label(value):
    return re.sub(r"\bHRO\b\s*", "", value or "").strip()


def install():
    for row in frappe.get_all("Page", filters={"module": "SR HRMS"}, fields=["name", "title"]):
        if "HRO" in (row.title or ""):
            frappe.db.set_value("Page", row.name, "title", clean_label(row.title), update_modified=False)
    for name in frappe.get_all("Workspace", filters={"module": "SR HRMS"}, pluck="name"):
        doc = frappe.get_doc("Workspace", name)
        # Content includes shortcut/card labels; clean these together to preserve lookup keys.
        if "HRO" in (doc.content or ""):
            # Only text and display keys inside the layout, never embedded link destinations.
            import json
            content = json.loads(doc.content)
            for block in content:
                for key in ("text", "shortcut_name", "card_name"):
                    value = block.get("data", {}).get(key)
                    if isinstance(value, str):
                        block["data"][key] = clean_label(value)
            doc.db_set("content", json.dumps(content), update_modified=False)
        for table in ("links", "shortcuts", "number_cards", "quick_lists"):
            for child in doc.get(table) or []:
                label = child.get("label")
                if label and "HRO" in label:
                    child.db_set("label", clean_label(label), update_modified=False)
    frappe.clear_cache()

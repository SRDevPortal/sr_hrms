"""Validate the loaded release and repair discovery before Frappe schema sync.

Never bypass Link validation or create placeholder DocTypes. Native form
customizations must only run after Frappe has imported the real app schemas.
"""
import json
from pathlib import Path

import frappe


def schema_inventory():
    root = Path(frappe.get_app_path("sr_hrms")).resolve()
    manifest = root / "modules.txt"
    if not manifest.is_file():
        frappe.throw(f"HRMS release is incomplete: missing {manifest}")
    modules = [line.strip() for line in manifest.read_text(encoding="utf-8-sig").splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
    if "SR HRMS" not in modules:
        frappe.throw(f"HRMS release is incomplete: SR HRMS is missing from {manifest}")
    inventory = {}
    for module in modules:
        folder = root / frappe.scrub(module)
        if not (folder / "__init__.py").is_file():
            frappe.throw(f"HRMS release is incomplete: missing module package {folder}")
        for path in sorted((folder / "doctype").glob("*/*.json")):
            if path.stem != path.parent.name:
                continue
            spec = json.loads(path.read_text(encoding="utf-8-sig"))
            if spec.get("doctype") != "DocType" or spec.get("module") != module:
                frappe.throw(f"HRMS release has an invalid DocType schema: {path}")
            if not (path.parent / "__init__.py").is_file() or not path.with_suffix(".py").is_file():
                frappe.throw(f"HRMS release is incomplete: missing controller package for {path}")
            inventory[spec["name"]] = spec
    required = {"Attendance Policy", "Work Schedule", "HR Policy Settings", "Employee Payroll Profile"}
    missing = sorted(required - inventory.keys())
    if missing:
        frappe.throw(f"HRMS release is incomplete at {root}: missing schemas: " + ", ".join(missing))
    return root, modules, inventory


def prepare_schema_sync():
    """Refresh this app's in-process discovery, preserving other applications."""
    root, modules, inventory = schema_inventory()
    discovered = [frappe.scrub(module) for module in modules]
    # clear_cache does not necessarily reset local.app_modules. In particular,
    # a long-lived install process can retain a map built before app checkout.
    mapping = dict(getattr(frappe.local, "app_modules", None) or {})
    reverse = dict(getattr(frappe.local, "module_app", None) or {})
    for module in discovered:
        owner = reverse.get(module)
        if owner and owner != "sr_hrms":
            frappe.throw(f"HRMS module {module} is owned by {owner}; resolve the module collision before installing.")
        imported = Path(frappe.get_module("sr_hrms." + module).__file__).resolve().parent
        if imported != root / module:
            frappe.throw(f"HRMS module imports a different release: {imported}; expected {root / module}")
    mapping["sr_hrms"] = discovered
    reverse.update({module: "sr_hrms" for module in discovered})
    frappe.local.app_modules = mapping
    frappe.local.module_app = reverse
    frappe.cache.delete_value("app_modules")
    frappe.cache.delete_value("installed_app_modules")
    return {"app_path": str(root), "modules": discovered, "schema_count": len(inventory)}


def verify_schema_sync():
    """Fail before native master changes if schema import was skipped/partial."""
    root, _, inventory = schema_inventory()
    missing = [name for name in inventory if not frappe.db.exists("DocType", name)]
    missing_tables = [name for name, spec in inventory.items()
                      if name not in missing and not spec.get("issingle")
                      and not spec.get("is_virtual") and not frappe.db.table_exists(name)]
    if missing or missing_tables:
        frappe.throw(
            f"HRMS schema sync is incomplete for release {root}. "
            + ("Missing DocTypes: " + ", ".join(missing) + ". " if missing else "")
            + ("Missing tables: " + ", ".join(missing_tables) + ". " if missing_tables else "")
            + "Native HRMS form setup has not started. Verify the deployed app path and module discovery, "
            "then rerun site migration if sr_hrms is listed as installed, otherwise retry install-app sr_hrms. "
            "Do not create placeholder DocTypes or bypass validation."
        )
    return {"app_path": str(root), "verified_schemas": len(inventory)}

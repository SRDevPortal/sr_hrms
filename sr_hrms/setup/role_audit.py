"""Staging audit of the endpoints used by SR HRMS lists, forms and workspaces.

This is a server-side page-data audit, not a browser or visual acceptance test.
Run after seed_demo_data, as Administrator, on the isolated staging site.
"""

import json
from pathlib import Path

import frappe
from sr_hrms.services import employee_gateway
from frappe.desk.desktop import get_desktop_page, get_workspace_sidebar_items
from frappe.desk.form.load import getdoc, getdoctype

from sr_hrms.setup.attendance_simulation import _require_staging
from sr_hrms.sr_hrms.report.employee_leave_balance_hro.employee_leave_balance_hro import (
    execute as leave_balance,
)
from sr_hrms.sr_hrms.report.payroll_readiness_hro.payroll_readiness_hro import execute as payroll_readiness


DEMO_ROLES = {
    "Administrator": "Administrator",
    "HR Manager HRO (Acme)": "asha.manager@example.com",
    "HR User HRO (Acme)": "vivek.hr@example.com",
    "Employee HRO (Acme)": "rohan.employee@example.com",
    "HR Manager HRO (Nimbus)": "neha.manager@example.com",
    "Employee HRO (Nimbus)": "kavya.employee@example.com",
}


def run_role_audit():
    _require_staging()
    root = Path(frappe.get_app_path("sr_hrms", "hrms"))
    schemas = [json.loads(path.read_text()) for path in (root / "doctype").glob("*/*.json")]
    doctypes = sorted(schema["name"] for schema in schemas if not schema.get("istable"))
    workspace_names = {
        json.loads(path.read_text())["name"] for path in (root / "workspace").glob("*/*.json")
    }
    missing = [user for user in DEMO_ROLES.values() if not employee_gateway.exists("User", user)]
    if missing:
        frappe.throw("Seed demo data before running the role audit.")
    original_user = frappe.session.user
    roles = dict(DEMO_ROLES)
    temporary_users = []
    company = employee_gateway.get_value("User Permission", {"user": DEMO_ROLES["HR Manager HRO (Acme)"],
                                                     "allow": "Company"}, "for_value")
    for role in ("Accounts Manager HRO", "Accounts User HRO"):
        account = employee_gateway.get_doc({"doctype": "User", "email": f"role-audit-{frappe.generate_hash(length=12)}@example.invalid",
                                  "first_name": role, "user_type": "System User", "enabled": 1,
                                  "send_welcome_email": 0}).insert(ignore_permissions=True)
        account.add_roles(role)
        employee_gateway.get_doc({"doctype": "User Permission", "user": account.name, "allow": "Company",
                        "for_value": company, "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
        roles[role] = account.name
        temporary_users.append(account.name)
    report = {"browser_verified": False, "primary_doctypes": len(doctypes), "roles": {}, "errors": []}
    try:
        for role, user in roles.items():
            frappe.set_user(user)
            result = {"workspaces": {}, "pages": {}, "reports": {}}
            report["roles"][role] = result
            try:
                pages = get_workspace_sidebar_items()["pages"]
                for page in pages:
                    if page.name not in workspace_names:
                        continue
                    data = get_desktop_page(json.dumps({"name": page.name, "public": page.public}))
                    result["workspaces"][page.name] = {
                        "status": "loaded", "shortcut_count": len(data.get("shortcuts", {}).get("items", [])),
                    }
            except Exception as exc:
                report["errors"].append({"role": role, "page": "Workspace", "error": str(exc)})
            for doctype in doctypes:
                page = {"can_read": bool(employee_gateway.has_permission(doctype, "read")),
                        "can_create": bool(employee_gateway.has_permission(doctype, "create"))}
                result["pages"][doctype] = page
                if not page["can_read"]:
                    page["status"] = "restricted"
                    continue
                try:
                    frappe.local.response = frappe._dict(docs=[])
                    getdoctype(doctype)
                    page["metadata_loaded"] = True
                    rows = employee_gateway.get_list(doctype, fields=["name"], limit_page_length=3)
                    page["sampled_forms"] = len(rows)
                    for row in rows:
                        frappe.local.response = frappe._dict(docs=[])
                        getdoc(doctype, row.name)
                    page["status"] = "loaded" if rows else "empty_list"
                except Exception as exc:
                    page["status"] = "error"
                    page["error"] = str(exc)
                    report["errors"].append({"role": role, "page": doctype, "error": str(exc)})
            for name, execute in (("Employee Leave Balance HRO", leave_balance),
                                  ("Payroll Readiness HRO", payroll_readiness)):
                try:
                    columns, rows = execute({"as_on_date": frappe.utils.today(), "show": "All Employees"})
                    result["reports"][name] = {"status": "loaded", "rows": len(rows), "columns": len(columns)}
                    if role.startswith("Employee HRO"):
                        report["errors"].append({"role": role, "page": name, "error": "Employee HRO accessed HR HRO report"})
                except frappe.PermissionError:
                    result["reports"][name] = {"status": "restricted"}
                    expected_denial = role.startswith("Employee HRO") or (role.startswith("Accounts") and name == "Employee Leave Balance HRO")
                    if not expected_denial:
                        report["errors"].append({"role": role, "page": name, "error": "Unexpected report denial"})
    finally:
        frappe.set_user(original_user)
        for user in temporary_users:
            frappe.db.set_value("User", user, "enabled", 0)
            frappe.clear_cache(user=user)
        frappe.local.response = frappe._dict(docs=[])
    report_path = Path(frappe.get_site_path("private", "files", "role-page-audit.json"))
    report_path.write_text(json.dumps(report, indent=2, default=str))
    return {
        "browser_verified": False, "primary_doctypes": len(doctypes),
        "report_path": str(report_path), "errors": report["errors"],
        "roles": {role: {
            "workspaces": list(data["workspaces"]),
            "reports": data["reports"],
            "loaded_lists": sum(page["status"] == "loaded" for page in data["pages"].values()),
            "empty_lists": sum(page["status"] == "empty_list" for page in data["pages"].values()),
            "restricted": sum(page["status"] == "restricted" for page in data["pages"].values()),
            "sampled_forms": sum(page.get("sampled_forms", 0) for page in data["pages"].values()),
        } for role, data in report["roles"].items()},
    }

"""Launcher visibility for the separate HRO workspace."""
import frappe


def has_app_permission():
    if frappe.session.user == "Guest":
        return False
    return frappe.session.user == "Administrator" or bool(
        {"Employee HRO", "HR HRO", "Admin HRO"} & set(frappe.get_roles())
    )


def company_title():
    """Read the current label, without caching it across users or company edits."""
    if not has_app_permission():
        return "HRMS"
    from sr_hrms.single_company import company
    from sr_hrms.access.policies import get_accessible_company
    company_name = company() or get_accessible_company()
    if not company_name:
        return "HRMS"
    return frappe.db.get_value("Company", company_name, "company_name") or "HRMS"


def brand_apps(apps):
    """Brand our launcher without taking over another application's entry."""
    result = []
    for app in apps:
        entry = dict(app)
        if entry.get("name") == "sr_hrms":
            entry.update(title=company_title(), route="/hro")
        # Frappe can fall back to the first allowed workspace of another app.
        # Only neutralise a route owned by SR HRMS; never grant ERP permissions
        # or guess an Agent/CRM URL. Membership must never capture other apps.
        if (entry.get("name") != "sr_hrms"
                and str(entry.get("route", "")).startswith("/app/")):
            from frappe.utils import slug
            route = entry["route"].split("?", 1)[0].rstrip("/")
            workspaces = frappe.get_all("Workspace", filters={"module": "SR HRMS"}, pluck="name")
            if route in {"/app/" + slug(name.lower()) for name in workspaces}:
                entry["route"] = "/apps"
        result.append(entry)
    return result


@frappe.whitelist()
def get_apps():
    from frappe.apps import get_apps as frappe_get_apps

    return brand_apps(frappe_get_apps())


@frappe.whitelist()
def get_branding():
    if not has_app_permission():
        frappe.throw('HRMS access is required.', frappe.PermissionError)
    return {'title': company_title()}


def update_website_context(context):
    # /apps calls frappe.apps.get_apps directly, bypassing API method overrides.
    if context.get("path") == "apps" and isinstance(context.get("apps"), list):
        context.apps = brand_apps(context.apps)
        context.no_cache = 1

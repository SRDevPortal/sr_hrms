"""Deployment-owned single-company boundary for native ERPNext/HRMS records."""
import json
from urllib.parse import unquote
import frappe


def company():
    key = frappe.conf.get("sr_hrms_company") or frappe.conf.get("hro_company")
    if not key:
        frappe.throw("Configure sr_hrms_company in site configuration before using HRMS.")
    return frappe.db.get_value("Company", key, "name") or key


def _require(value):
    if value and value != company():
        frappe.throw("This application is restricted to its configured company.", frappe.PermissionError)


def validate(doc, method=None):
    if doc.doctype.endswith(" HRO"):
        return  # Legacy archive has its own read/write restrictions.
    if doc.doctype == "Company":
        _require(doc.company_name if doc.is_new() or not doc.name else doc.name)
        if doc.get("parent_company"):
            frappe.throw("Company hierarchies are disabled in this single-company application.")
    old = doc.get_doc_before_save()
    old_children = {row.name: row for row in old.get_all_children()} if old else {}
    for row in [doc, *doc.get_all_children()]:
        # Shared masters may contain historical rows for archived companies.
        # Keep those untouched; only unchanged existing child rows are exempt.
        previous = old_children.get(row.name) if row is not doc else None
        if previous and all(previous.get(f.fieldname) == row.get(f.fieldname) for f in row.meta.fields):
            continue
        for field in row.meta.fields:
            value = row.get(field.fieldname)
            if not value or field.fieldtype != "Link":
                continue
            if field.options == "Company":
                _require(value)
            elif field.options in {"Employee", "Account", "Cost Center", "Department", "Salary Structure"}:
                _require(frappe.db.get_value(field.options, value, "company"))
    if doc.doctype == "User Permission" and doc.allow == "Company":
        _require(doc.for_value)
    if doc.doctype == "Employee Transfer":
        for row in doc.get("transfer_details") or []:
            if row.fieldname == "company":
                _require(row.new)


def protect_company(doc, *args, **kwargs):
    frappe.throw("Company deletion and ID renaming are disabled. Edit the company display name instead.")


def query(user=None, doctype=None):
    if not doctype or doctype.endswith(" HRO"):
        return ""
    meta = frappe.get_meta(doctype)
    table = "`tab" + doctype.replace("`", "``") + "`"
    if doctype == "Company":
        return f"{table}.name = {frappe.db.escape(company())}"
    if meta.has_field("company"):
        field = meta.get_field("company")
        if field.fieldtype == "Link" and field.options == "Company":
            return f"({table}.company = {frappe.db.escape(company())} or coalesce({table}.company, '') = '')"
    if meta.has_field("employee") and meta.get_field("employee").options == "Employee":
        return f"{table}.employee in (select name from `tabEmployee` where company = {frappe.db.escape(company())})"
    return ""


def permission(doc, user=None, ptype=None, **kwargs):
    if doc.doctype.endswith(" HRO"):
        return None
    if doc.doctype == "Company":
        return False if doc.name != company() else None
    value = doc.get("company")
    if value and value != company():
        return False
    employee = doc.get("employee")
    if employee and doc.meta.has_field("employee") and doc.meta.get_field("employee").options == "Employee":
        if frappe.db.get_value("Employee", employee, "company") != company():
            return False
    return None


def boot(bootinfo):
    bootinfo.sr_hrms_company = company()


def guard_request():
    """Check explicit document/API targets even for Frappe's Administrator."""
    request = getattr(frappe.local, "request", None)
    path = unquote(getattr(request, "path", ""))
    args = frappe.form_dict
    if args.get("company"):
        _require(args.company)
    filters = args.get("filters")
    if isinstance(filters, str):
        filters = json.loads(filters)
    if isinstance(filters, dict) and isinstance(filters.get("company"), str):
        _require(filters["company"])
    dt, name = args.get("doctype") or args.get("dt"), args.get("name") or args.get("dn")
    for prefix in ("/api/resource/", "/api/v1/resource/", "/api/v2/document/"):
        if path.startswith(prefix):
            pieces = path[len(prefix):].split("/", 2)
            dt, name = pieces[0], pieces[1] if len(pieces) > 1 else None
    if dt and name and frappe.db.exists("DocType", dt) and frappe.db.exists(dt, name):
        doc = frappe.get_doc(dt, name)
        if permission(doc) is False:
            frappe.throw("This application is restricted to its configured company.", frappe.PermissionError)

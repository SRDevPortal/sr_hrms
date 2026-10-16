"""Persist Admin HRO Salary Slip permissions after install and migration."""
import frappe
from frappe.permissions import add_permission, update_permission_property


def install():
    if not frappe.db.exists("Role", "Admin HRO"):
        return
    for doctype in ("Salary Slip", "Salary Slip HRO"):
        if not frappe.db.exists("DocType", doctype):
            continue
        if not frappe.db.exists("Custom DocPerm", {"parent":doctype,"role":"Admin HRO","permlevel":0}):
            add_permission(doctype, "Admin HRO", ptype="read")
        for permission in ("read", "write", "create", "delete", "submit", "cancel",
                           "amend", "report", "export", "share", "print", "email", "select"):
            update_permission_property(doctype, "Admin HRO", 0, permission, 1, validate=False)
        frappe.clear_cache(doctype=doctype)

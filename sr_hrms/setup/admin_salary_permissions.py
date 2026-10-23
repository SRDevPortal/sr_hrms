"""Persist Admin HRO Salary Slip permissions after install and migration."""
import frappe
from frappe.permissions import add_permission, update_permission_property


def install():
    install_currency_permissions()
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


def install_currency_permissions():
    """Payroll editors need reference-data access without currency administration."""
    from sr_hrms.setup.native_master_schema import _permission

    if not frappe.db.exists("DocType", "Currency"):
        return
    if not frappe.db.exists("Custom DocPerm", {"parent": "Currency"}):
        for row in frappe.get_all("DocPerm", filters={"parent": "Currency"}, fields=["*"]):
            _permission("Currency", row)
    for role in ("Admin HRO", "HR HRO"):
        if not frappe.db.exists("Role", role):
            continue
        permissions = dict.fromkeys(("write", "create", "delete", "submit", "cancel",
                                     "amend", "report", "export", "import", "share",
                                     "print", "email"), 0)
        _permission("Currency", dict(permissions, role=role, read=1, select=1))
    frappe.clear_cache(doctype="Currency")

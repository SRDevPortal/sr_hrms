"""Keep the HRMS entry independent from ERP Home."""
import frappe


def install():
    if frappe.db.exists("Workspace", "HR Home HRO") and not frappe.db.exists("Workspace", "HRMS"):
        frappe.rename_doc("Workspace", "HR Home HRO", "HRMS", force=True)
    if frappe.db.exists("Workspace", "HRMS"):
        frappe.db.set_value("Workspace", "HRMS", {
            "title": "HRMS", "label": "HRMS", "icon": "organization",
        })
    frappe.clear_cache()

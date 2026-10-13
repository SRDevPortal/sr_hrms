import frappe


def execute():
    old_name = "SR HRMS"
    new_name = "HR Home HRO"

    if not frappe.db.exists("Workspace", old_name):
        return

    if frappe.db.exists("Workspace", new_name):
        frappe.delete_doc("Workspace", old_name, force=True, ignore_permissions=True)
        return

    frappe.rename_doc("Workspace", old_name, new_name, force=True)

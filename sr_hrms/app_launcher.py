"""Launcher visibility for the separate HRO workspace."""
import frappe


def has_app_permission():
    if frappe.session.user == "Guest":
        return False
    return frappe.session.user == "Administrator" or bool(
        {"Employee HRO", "HR HRO", "Admin HRO"} & set(frappe.get_roles())
    )

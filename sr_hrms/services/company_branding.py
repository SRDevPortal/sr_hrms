"""Use the configured company display name without renaming linked records."""
import frappe


def display_name(company):
    if not company:
        return 'HR Team'
    return frappe.db.get_value('Company', company, 'company_name') or company

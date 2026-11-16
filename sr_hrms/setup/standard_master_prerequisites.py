"""Required upstream masters for company setup; preserve existing site records."""
import frappe


def ensure_standard_masters():
    # ERPNext Company.on_update creates Goods In Transit when initializing its
    # accounts/warehouses. Disposable restores may omit this global seed record.
    if not frappe.db.exists('Warehouse Type', 'Transit'):
        frappe.get_doc({
            'doctype': 'Warehouse Type',
            'name': 'Transit',
            'description': 'Goods in transit',
        }).insert(ignore_permissions=True, ignore_if_duplicate=True)

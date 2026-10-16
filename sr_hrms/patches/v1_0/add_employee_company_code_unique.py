import frappe


def execute():
    # This patch can precede native custom-field installation on older sites.
    # Native constraints are installed by after_migrate, once their columns exist.
    if not frappe.db.exists('DocType', 'Employee HRO'):
        return
    name = 'uniq_employee_company_code'
    if not frappe.db.sql('SHOW INDEX FROM `tabEmployee HRO` WHERE Key_name=%s', name):
        frappe.db.add_unique('Employee HRO', ['company', 'employee_code'], constraint_name=name)

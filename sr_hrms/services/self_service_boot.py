"""Self-service navigation without granting access to HR master records."""
import frappe


def configure(bootinfo):
    if bootinfo.hro_user_type != 'Employee HRO':
        return
    # ListView fetches metadata and joins titles for every advertised Link type.
    # Advertising unreadable masters makes even the permitted Employee list hang.
    bootinfo.link_title_doctypes = [dt for dt in bootinfo.get('link_title_doctypes', [])
                                  if frappe.has_permission(dt, 'read')]
    bootinfo.hro_employee = frappe.db.get_value('Employee', {
        'company': bootinfo.hro_company, 'user_id': frappe.session.user,
    }, 'name')

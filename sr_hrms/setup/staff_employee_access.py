"""Keep self-service Employee restrictions off company-wide HR staff."""
import frappe
from sr_hrms.single_company import company


def repair_user(doc, method=None):
    from sr_hrms.services.employee_access import enabled
    if enabled():
        return
    if not company() or not ({row.role for row in doc.roles} & {'Admin HRO', 'HR HRO'}):
        return
    for name in frappe.get_all('User Permission', filters={
            'user': doc.name, 'allow': ['in', ['Employee', 'Employee HRO']]}, pluck='name'):
        value = frappe.db.get_value('User Permission',name,'for_value')
        if not frappe.db.exists('Employee',{'name':value,'company':company(),'user_id':doc.name}):
            continue  # Preserve explicit restrictions for other employees/apps.
        frappe.delete_doc('User Permission', name, ignore_permissions=True)
    frappe.clear_cache(user=doc.name)


def install():
    if not company():
        return
    users = frappe.get_all('Has Role', filters={'parenttype':'User',
        'role':['in',['Admin HRO','HR HRO']]}, pluck='parent')
    for user in set(users):
        repair_user(frappe.get_doc('User', user))


def validate_employee_restriction(doc, method=None):
    if (company() and doc.allow in ('Employee', 'Employee HRO') and
            frappe.db.get_value('Employee',doc.for_value,'company') == company() and
            set(frappe.get_roles(doc.user)) & {'Admin HRO', 'HR HRO'}):
        frappe.throw('Admin HRO and HR HRO manage employees across their company. Do not add an individual Employee restriction; retain the Company permission instead.')

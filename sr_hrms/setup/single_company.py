"""Idempotent metadata setup for a deployment-owned, single-company site."""
import frappe
from sr_hrms.single_company import company, LEGACY_ROLES

APPLICATION_WORKSPACES = (
    "HR Home HRO", "People Operations HRO", "Attendance Operations HRO", "Leave Operations HRO",
    "Payroll Operations HRO", "HR Reports HRO", "HR Setup HRO",
)


def initialize_single_company():
    """New installations start with Buopso; populated sites require explicit migration."""
    if not company() and not frappe.db.count("Company HRO"):
        frappe.get_doc({"doctype":"Company HRO", "company_name":"Buopso", "legal_name":"Buopso",
            "abbreviation":"BUOPSO", "country":"India", "default_currency":"INR",
            "leave_counting_basis":"Working Days"}).insert(ignore_permissions=True)
        from frappe.installer import update_site_config
        update_site_config("hro_company", "Buopso")
        frappe.conf.hro_company = "Buopso"
    configure_single_company()


def configure_single_company():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({"User": [{"fieldname":"hro_role", "label":"HRO Role",
        "fieldtype":"Select", "options":"\nEmployee HRO\nHR HRO\nAdmin HRO", "insert_after":"user_type",
        "description":"Optional access to the separate HRO workspace. Other application roles are preserved."}]}, update=True)
    configured = company()
    if not configured:
        return
    # Backfill display-only labels; leave the immutable credit amounts and references intact.
    if frappe.db.has_column('Leave Accrual HRO', 'earned_month'):
        frappe.db.sql('''UPDATE `tabLeave Accrual HRO` credit
            LEFT JOIN `tabEmployee HRO` employee ON employee.name=credit.employee
            LEFT JOIN `tabLeave Allocation HRO` allocation ON allocation.name=credit.allocation
            LEFT JOIN `tabLeave Type HRO` leave_type ON leave_type.name=allocation.leave_type
            SET credit.employee_name=employee.full_name,
                credit.leave_type_name=leave_type.leave_type_name,
                credit.earned_month=DATE_FORMAT(credit.posting_date, '%M %Y')''')
    # Single-company conversion removes company switching, not HR HRO workflows.
    # Restore visibility even on sites where the earlier conversion hid these pages.
    for name in APPLICATION_WORKSPACES:
        if frappe.db.exists("Workspace", name):
            frappe.db.set_value("Workspace", name, "is_hidden", 0)
            frappe.db.set_value("Workspace", name, "parent_page", "")
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    for role in LEGACY_ROLES:
        if frappe.db.exists("Role", role):
            frappe.db.set_value("Role", role, "disabled", 1)
    for doctype in frappe.get_all("DocType", filters={"module":"SR HRMS"}, pluck="name"):
        meta = frappe.get_meta(doctype)
        for field in meta.fields:
            if field.fieldtype == "Link" and field.options == "Company HRO":
                for prop, value, kind in [("default",configured,"Data"), ("hidden",1,"Check"),
                                          ("read_only",1,"Check"), ("in_list_view",0,"Check"),
                                          ("in_standard_filter",0,"Check")]:
                    # Layout/default changes do not alter legacy Dynamic Link definitions.
                    make_property_setter(doctype, field.fieldname, prop, value, kind, validate_fields_for_doctype=False)
        if doctype == "Employee HRO":
            make_property_setter(doctype, "company_history", "hidden", 1, "Check", validate_fields_for_doctype=False)
            for prop in ('hidden', 'read_only'):
                make_property_setter(doctype, "user_id", prop, 1, "Check", validate_fields_for_doctype=False)
            make_property_setter(doctype, 'current_company_joining_date', 'label', 'Joining Date', 'Data', validate_fields_for_doctype=False)
            for prop, value in [('hidden',1), ('read_only',1), ('reqd',0)]:
                make_property_setter(doctype, 'original_joining_date', prop, value, 'Check', validate_fields_for_doctype=False)
        if doctype == 'Employee Address HRO':
            for field in ('valid_from', 'valid_to'):
                for prop, value in [('hidden',1), ('read_only',1), ('reqd',0), ('in_list_view',0)]:
                    make_property_setter(doctype, field, prop, value, 'Check', validate_fields_for_doctype=False)
    frappe.db.sql('''UPDATE `tabEmployee HRO`
        SET current_company_joining_date=COALESCE(current_company_joining_date,original_joining_date),
            original_joining_date=COALESCE(current_company_joining_date,original_joining_date)
        WHERE company=%s''', configured)
    frappe.db.sql("""UPDATE `tabEmployee HRO` SET login_email=user_id
        WHERE IFNULL(user_id, '') != '' AND IFNULL(login_email, '') = ''""")
    frappe.clear_cache()

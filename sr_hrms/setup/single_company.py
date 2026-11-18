"""Idempotent metadata setup for a deployment-owned, single-company site."""
import frappe
from sr_hrms.services import employee_gateway
from sr_hrms.single_company import company, LEGACY_ROLES

APPLICATION_WORKSPACES = (
    "HRMS",
    "HR Home HRO", "People Operations HRO", "Attendance Operations HRO", "Leave Operations HRO",
    "Payroll Operations HRO", "HR Reports HRO", "HR Setup HRO",
)


def initialize_single_company():
    """Resolve one native accounting company; never guess among multiple companies."""
    current, requested = company(), frappe.conf.get("sr_hrms_company")
    if current and requested and current != requested:
        frappe.throw("hro_company and sr_hrms_company disagree; reconcile the company mapping before setup.")
    configured = current or requested
    if configured:
        configured = employee_gateway.exists("Company", configured)
        if not configured:
            frappe.throw("The configured company must be migrated to standard Company before setup.")
    else:
        companies = employee_gateway.get_all("Company", pluck="name", limit_page_length=2)
        if len(companies) > 1:
            frappe.throw("Set sr_hrms_company to the one Company owned by this HRMS installation.")
        configured = companies[0] if companies else None
    if not configured:
        # The existing ERPNext setup / Company form owns business identity.
        # Leave a new installation unbound until that form has been saved.
        return
    from frappe.installer import update_site_config
    # Persist before binding: an interrupted starter setup must resume on migrate.
    update_site_config("sr_hrms_setup_pending", True)
    frappe.conf.sr_hrms_setup_pending = True
    for key in ("hro_company", "sr_hrms_company"):
        update_site_config(key, configured)
        frappe.conf[key] = configured
    configure_single_company()
    bind_setup_salary_components(configured)
    from sr_hrms.setup.starter_policies import ensure_starter_templates
    ensure_starter_templates(configured)
    # Do not commit the caller's transaction. If it rolls back, leave the marker
    # pending so the next migrate resumes the idempotent initializer.
    def mark_complete():
        update_site_config("sr_hrms_setup_pending", False)
        frappe.conf.sr_hrms_setup_pending = False
    frappe.db.after_commit.add(mark_complete)


def recover_company_setup():
    """Resume failed installation without reseeding an established deployment."""
    if not company() or frappe.conf.get("sr_hrms_setup_pending"):
        initialize_single_company()
        return
    requested = frappe.conf.get("sr_hrms_company")
    if requested and requested != company():
        frappe.throw("hro_company and sr_hrms_company disagree; reconcile the company mapping before setup.")
    if not employee_gateway.exists("Company", company()):
        frappe.throw("The configured HRMS Company does not exist; correct the company mapping before migration.")
    configure_single_company()


def bind_setup_salary_components(configured):
    """Expose standard setup components in the sole company's payroll editor."""
    if frappe.db.count('Company') != 1:
        return
    for name in ('Basic', 'Arrear', 'Leave Encashment', 'Income Tax',
                 'Professional Tax', 'Provident Fund', 'House Rent Allowance'):
        row = frappe.db.get_value('Salary Component', name, ['company', 'salary_component'], as_dict=True)
        if row and not row.company and row.salary_component == name:
            frappe.db.set_value('Salary Component', name, 'company', configured)


def company_saved(doc, method=None):
    """Finish initial setup only after a successful Company transaction."""
    if frappe.flags.in_test or frappe.flags.in_install or frappe.flags.in_migrate:
        return
    if not (company() or frappe.conf.get('sr_hrms_company')):
        # No site-config or metadata side effects if the Company save rolls back.
        frappe.db.after_commit.add(finish_company_setup)
    elif doc.name == (company() or frappe.conf.get('sr_hrms_company')):
        frappe.publish_realtime('sr_hrms_branding_changed', {}, after_commit=True)


def finish_company_setup():
    initialize_single_company()
    frappe.db.commit()


def configure_single_company():
    # Retained for clients installed before the final schema retirement.
    if not frappe.conf.get('sr_native_employee_backend'):
        from frappe.installer import update_site_config
        update_site_config('sr_native_employee_backend', True)
        frappe.conf.sr_native_employee_backend = True
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({"User": [{"fieldname":"hro_role", "label":"HRO Role",
        "fieldtype":"Select", "options":"\nEmployee HRO\nHR HRO\nAdmin HRO", "insert_after":"user_type",
        "description":"Optional access to the separate HRO workspace. Other application roles are preserved."}]}, update=True)
    configured = company()
    if not configured:
        return
    # Frappe resolves user/global Link defaults before DocField defaults. A
    # previously installed framework test company must not populate hidden,
    # read-only Company fields on the native forms.
    frappe.defaults.set_global_default("company", configured)
    app_users = set(employee_gateway.get_all("User", filters={"hro_role": ["in", ["Employee HRO", "HR HRO", "Admin HRO"]]}, pluck="name"))
    app_users.add("Administrator")
    for user in app_users:
        if frappe.defaults.get_user_default("company", user=user) != configured:
            frappe.defaults.set_user_default("company", configured, user=user)
    # Backfill display-only labels; leave the immutable credit amounts and references intact.
    native_employee = employee_gateway.enabled()
    employee_table = 'Employee' if native_employee else 'Employee HRO'
    employee_label = 'employee_name' if native_employee else 'full_name'
    if frappe.db.has_column('Leave Accrual', 'earned_month'):
        frappe.db.sql(f'''UPDATE `tabLeave Accrual` credit
            LEFT JOIN `tab{employee_table}` employee ON employee.name=credit.employee
            LEFT JOIN `tabLeave Allocation` allocation ON allocation.name=credit.allocation
            LEFT JOIN `tabLeave Type` leave_type ON leave_type.name=allocation.leave_type
            SET credit.employee_name=employee.{employee_label},
                credit.leave_type_name=leave_type.leave_type_name,
                credit.earned_month=DATE_FORMAT(credit.posting_date, '%M %Y')''')
    # Single-company conversion removes company switching, not HR HRO workflows.
    # Restore visibility even on sites where the earlier conversion hid these pages.
    for name in APPLICATION_WORKSPACES:
        if employee_gateway.exists("Workspace", name):
            frappe.db.set_value("Workspace", name, "is_hidden", 0)
            frappe.db.set_value("Workspace", name, "parent_page", "")
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    for role in LEGACY_ROLES:
        if employee_gateway.exists("Role", role):
            frappe.db.set_value("Role", role, "disabled", 1)
    from sr_hrms.setup.native_master_schema import MASTERS, EXTRA_NATIVE_TYPES
    from sr_hrms.services.native_transactions import CONFIG
    managed_doctypes = employee_gateway.get_all("DocType", filters={"module":"SR HRMS"}, pluck="name") + list(MASTERS + EXTRA_NATIVE_TYPES) + list(CONFIG)
    if native_employee: managed_doctypes.append('Employee')
    for doctype in managed_doctypes:
        meta = employee_gateway.get_meta(doctype)
        for field in meta.fields:
            if field.fieldtype == "Link" and field.options == "Company":
                for prop, value, kind in [("default",configured,"Data"), ("hidden",1,"Check"),
                                          ("read_only",1,"Check"), ("in_list_view",0,"Check"),
                                          ("in_standard_filter",0,"Check")]:
                    # Layout/default changes do not alter legacy Dynamic Link definitions.
                    make_property_setter(doctype, field.fieldname, prop, value, kind, validate_fields_for_doctype=False)
        if doctype == "Employee":
            from sr_hrms.services.employee_repository import fieldname
            make_property_setter(doctype, fieldname("company_history"), "hidden", 1, "Check", validate_fields_for_doctype=False)
            for prop in ('hidden', 'read_only'):
                make_property_setter(doctype, "user_id", prop, 1, "Check", validate_fields_for_doctype=False)
            make_property_setter(doctype, fieldname('current_company_joining_date'), 'label', 'Joining Date', 'Data', validate_fields_for_doctype=False)
            for prop, value in [('hidden',1), ('read_only',1), ('reqd',0)]:
                make_property_setter(doctype, fieldname('original_joining_date'), prop, value, 'Check', validate_fields_for_doctype=False)
        if doctype == 'SR Employee Address':
            for field in ('valid_from', 'valid_to'):
                for prop, value in [('hidden',1), ('read_only',1), ('reqd',0), ('in_list_view',0)]:
                    make_property_setter(doctype, field, prop, value, 'Check', validate_fields_for_doctype=False)
    if not native_employee:
        frappe.db.sql('''UPDATE `tabEmployee HRO`
            SET current_company_joining_date=COALESCE(current_company_joining_date,original_joining_date),
                original_joining_date=COALESCE(current_company_joining_date,original_joining_date)
            WHERE company=%s''', configured)
        frappe.db.sql("""UPDATE `tabEmployee HRO` SET login_email=user_id
            WHERE IFNULL(user_id, '') != '' AND IFNULL(login_email, '') = ''""")
    frappe.clear_cache()

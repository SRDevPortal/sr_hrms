import frappe

ROLES = ("Employee HRO", "HR HRO", "Admin HRO", "HR Manager HRO", "HR User HRO", "Accounts Manager HRO", "Accounts User HRO")


def before_install():
    create_roles()


def after_install():
    create_roles()
    from sr_hrms.setup.native_company_schema import install as install_company_profile
    install_company_profile()
    from sr_hrms.setup.native_master_schema import install as install_employment_masters
    install_employment_masters()
    from sr_hrms.setup.native_transaction_schema import install as install_transactions
    install_transactions()
    from sr_hrms.setup.install_native_employee_form import execute as install_employee_form
    install_employee_form()
    ensure_database_constraints()
    backfill_checkin_titles()
    repair_completed_setup_home()
    ensure_payslip_print_format()
    from sr_hrms.setup.single_company import initialize_single_company
    initialize_single_company()
    ensure_app_branding()
    from sr_hrms.services.native_leave_scheduler import configure
    configure()


def after_migrate():
    create_roles()
    from sr_hrms.setup.native_company_schema import install as install_company_profile
    install_company_profile()
    from sr_hrms.setup.native_master_schema import install as install_employment_masters
    install_employment_masters()
    from sr_hrms.setup.native_transaction_schema import install as install_transactions
    install_transactions()
    from sr_hrms.setup.install_native_employee_form import execute as install_employee_form
    install_employee_form()
    ensure_database_constraints()
    backfill_checkin_titles()
    repair_completed_setup_home()
    backfill_salary_slip_currency()
    backfill_payroll_entry_currency()
    backfill_payroll_form_currency()
    ensure_payslip_print_format()
    from sr_hrms.setup.single_company import configure_single_company
    configure_single_company()
    ensure_app_branding()
    from sr_hrms.services.native_leave_scheduler import configure
    configure()


def ensure_app_branding():
    from sr_hrms.setup.navigation_display_labels import install
    install()


def ensure_payslip_print_format():
    name = "HRMS Payslip HRO"
    html = '{% include "sr_hrms/templates/print_formats/hrms_payslip.html" %}'
    if not frappe.db.exists("Print Format", name):
        frappe.get_doc(dict(doctype="Print Format", name=name, doc_type="Salary Slip",
                           module="SR HRMS", standard="No", custom_format=1,
                           print_format_type="Jinja", html=html)).insert(ignore_permissions=True)
    # Preserve a site's explicitly chosen custom format.
    current = frappe.get_meta("Salary Slip").default_print_format
    if not current or current == "Standard":
        from frappe.custom.doctype.property_setter.property_setter import make_property_setter
        make_property_setter("Salary Slip", None, "default_print_format", name, "Data", for_doctype=True)


def backfill_payroll_entry_currency():
    if frappe.db.has_column("Payroll Entry", "currency"):
        frappe.db.sql("""
            UPDATE `tabPayroll Entry` entry
            INNER JOIN `tabCompany` company ON company.name = entry.company
            SET entry.currency = company.default_currency
            WHERE IFNULL(entry.currency, '') = ''
        """)


def backfill_payroll_form_currency():
    for doctype in ("Additional Salary", "Employee Payroll Profile"):
        if frappe.db.has_column(doctype, "currency"):
            frappe.db.sql(f"""
                UPDATE `tab{doctype}` record
                INNER JOIN `tabCompany` company ON company.name = record.company
                SET record.currency = company.default_currency
                WHERE IFNULL(record.currency, '') = ''
            """)


def backfill_salary_slip_currency():
    """Fill only missing display currency; preserve amounts/status/timestamps."""
    if not frappe.db.has_column("Salary Slip", "currency"):
        return
    frappe.db.sql("""
        UPDATE `tabSalary Slip` slip
        INNER JOIN `tabCompany` company ON company.name = slip.company
        SET slip.currency = company.default_currency
        WHERE IFNULL(slip.currency, '') = ''
    """)


def repair_completed_setup_home():
    """Restore Desk navigation only when a completed site retains the wizard default."""
    if frappe.is_setup_complete() and frappe.db.get_default("desktop:home_page") == "setup-wizard":
        frappe.db.set_default("desktop:home_page", "workspace")
        frappe.clear_cache()


def create_roles():
    for role_name in ROLES:
        if not frappe.db.exists("Role", role_name):
            frappe.get_doc({"doctype": "Role", "role_name": role_name}).insert(ignore_permissions=True)


def ensure_database_constraints():
    if frappe.db.table_exists("Employee Checkin"):
        frappe.db.sql("UPDATE `tabEmployee Checkin` SET imported_record_id=NULL WHERE imported_record_id=''")
    # These former unconditional keys prevented reversals and off-cycle batches.
    # Application validation serializes active regular payroll creation on Company/Employee.
    for doctype, index in (
        ("Payroll Entry", "uniq_payroll_entry_company_period"),
        ("Salary Slip", "uniq_salary_slip_employee_period"),
    ):
        if frappe.db.table_exists(doctype):
            if frappe.db.db_type == "mariadb":
                if frappe.db.sql(f"SHOW INDEX FROM `tab{doctype}` WHERE Key_name=%s", index):
                    frappe.db.sql_ddl(f"ALTER TABLE `tab{doctype}` DROP INDEX `{index}`")
            else:
                frappe.db.sql_ddl(f'DROP INDEX IF EXISTS "{index}"')
    constraints = (
        ("Employee", ["company", "employee_number"], "uniq_employee_company_code"),
        ("Attendance", ["employee", "attendance_date"], "uniq_attendance_employee_date"),
        ("Employee Checkin", ["company", "source", "imported_record_id"], "uniq_checkin_import"),
        (
            "Attendance Device",
            ["company", "device_identifier"],
            "uniq_attendance_device_company_identifier",
        ),
        (
            "Device Sync Log",
            ["attendance_device", "sync_reference"],
            "uniq_device_sync_reference",
        ),
        (
            "Leave Allocation",
            ["employee", "leave_type", "leave_period"],
            "uniq_leave_allocation_employee_type_period",
        ),
        ("Salary Component", ["company", "component_name"], "uniq_salary_component_company_name"),
        ("Salary Structure", ["company", "structure_name"], "uniq_salary_structure_company_name"),
        ("Payroll Cycle", ["company", "period_name"], "uniq_payroll_period_company_name"),
    )
    for doctype, fields, constraint_name in constraints:
        if not frappe.db.table_exists(doctype):
            continue
        try:
            frappe.db.add_unique(doctype, fields, constraint_name=constraint_name)
        except Exception as exc:
            # add_unique is idempotent on supported Frappe databases only when
            # the index is absent. Never hide duplicate data or another failure.
            message = str(exc).lower()
            duplicate_index = any(token in message for token in ("duplicate key name", "already exists"))
            if not duplicate_index:
                raise


def backfill_checkin_titles():
    if not frappe.db.table_exists("Employee Checkin"):
        return
    from sr_hrms.services.checkin_rules import (
        make_checkin_title,
    )

    rows = frappe.get_all(
        "Employee Checkin",
        fields=["name", "time", "log_type", "checkin_title"],
        limit_page_length=0,
    )
    for row in rows:
        title = make_checkin_title(row.time, row.log_type)
        if row.checkin_title != title:
            frappe.db.set_value(
                "Employee Checkin",
                row.name,
                "checkin_title",
                title,
                update_modified=False,
            )

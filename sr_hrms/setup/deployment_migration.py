"""Preflight native cutover on any site before the first schema patch runs."""
import frappe


def before_migrate():
    from sr_hrms.setup.install_schema import prepare_schema_sync
    prepare_schema_sync()
    acquire_migration_lock()
    if not frappe.db.exists("DocType", "Company HRO"):
        return
    legacy = frappe.get_all("Company HRO", fields=["name", "company_name", "country", "default_currency"])
    if len(legacy) != 1:
        frappe.throw("Native HRMS migration requires exactly one legacy company; reconcile companies before deployment.")
    source = legacy[0]
    configured = frappe.conf.get("hro_company")
    if configured and configured != source.name:
        frappe.throw("hro_company does not match the legacy company. No migration changes were made.")
    target = frappe.conf.get("sr_hrms_company")
    if not target:
        if frappe.db.exists("Company", source.name):
            target = frappe.db.get_value("Company", {"name": source.name}, "name")
        else:
            companies = frappe.get_all("Company", fields=["name", "company_name"])
            matches = [row.name for row in companies
                       if (row.company_name or "").strip().casefold() == (source.company_name or "").strip().casefold()]
            if len(matches) == 1:
                target = matches[0]
            elif len(companies) == 1:
                # A single-company site's HR brand can differ from its legal
                # accounting name. There is only one possible native identity.
                target = companies[0].name
    if not target or not frappe.db.exists("Company", target):
        frappe.throw("Set sr_hrms_company in site_config.json to the existing ERPNext Company for this HRMS, then rerun migrate.")
    target = frappe.db.get_value("Company", {"name": target}, "name")
    native = frappe.db.get_value("Company", target, ["country", "default_currency"], as_dict=True)
    if (source.country, source.default_currency) != (native.country, native.default_currency):
        frappe.throw("Legacy and target company country/currency differ. Reconcile the company mapping before migration.")
    errors = []
    from frappe.model.rename_doc import get_link_fields
    for field in get_link_fields("Company HRO"):
        if not frappe.db.exists("DocType", field.parent):
            continue
        values = ([frappe.db.get_single_value(field.parent, field.fieldname)] if field.issingle else
                  frappe.get_all(field.parent, pluck=field.fieldname, distinct=True))
        if any(value and value != source.name for value in values):
            errors.append(f"Unmapped legacy company reference: {field.parent}.{field.fieldname}")
    for old, new in _targets().items():
        if old == "Employee HRO" or not frappe.db.exists("DocType", old) or not frappe.db.exists("DocType", new):
            continue
        for row in frappe.get_all(old, fields=["name"]):
            if frappe.db.exists(new, row.name):
                errors.append(f"Identity collision: {old} -> {new}: {row.name}")
    for old in ("Employee Company Transfer HRO",):
        if frappe.db.exists("DocType", old) and frappe.db.count(old):
            errors.append(f"Historical transfers need an explicit mapping: {old}")
    if frappe.db.exists("DocType", "Employee HRO"):
        from sr_hrms.setup.employee_identity_mapping import plan_employee_mapping
        _, employee_errors = plan_employee_mapping(
            frappe.get_all("Employee HRO", fields=["name", "employee_code", "user_id"]),
            frappe.get_all("Employee", fields=["name", "employee_number", "user_id", "company"]), target)
        errors.extend(employee_errors)
    if errors:
        frappe.throw("Native HRMS migration preflight failed before schema changes:\n" + "\n".join(errors)
            + "\nRun: bench --site SITE_NAME execute sr_hrms.setup.migration_conflicts.inspect"
            + "\nReview the read-only report; do not delete records or skip migration checks.")
    # Only persist an unambiguous, validated mapping. Never choose the first Company.
    from frappe.installer import update_site_config
    for key, value in (("hro_company", source.name), ("sr_hrms_company", target)):
        update_site_config(key, value)
        frappe.conf[key] = value


def _targets():
    names = ("Department", "Designation", "Employment Type", "Employee Grade", "Shift Type",
             "Branch", "Holiday List", "Leave Period", "Employee", "Employee Checkin",
             "Leave Type", "Salary Component", "Shift Assignment", "Leave Policy")
    targets = {name + " HRO": name for name in names}
    targets["Work Location HRO"] = "Branch"
    from sr_hrms.services.native_transactions import CONFIG
    targets.update({spec["old"]: name for name, spec in CONFIG.items()})
    return targets


def verify():
    """Fail deployment if retired app schemas or child ownership remain active."""
    from sr_hrms.setup.unique_constraints import verify_constraints
    verify_constraints()
    legacy = frappe.get_all("DocType", filters={"module":"SR HRMS", "name":["like","% HRO"]}, pluck="name")
    if legacy:
        frappe.throw("Native HRMS migration is incomplete: " + ", ".join(legacy))
    for child in ("Salary Detail", "Payroll Employee Detail", "Employee Education", "Employee External Work History",
                  "SR Employee Address", "SR Employee Dependent", "SR Employee Document",
                  "SR Employee Emergency Contact", "SR Employee Company History"):
        if frappe.db.exists("DocType", child) and frappe.db.exists(child, {
                "parenttype":["in",["Salary Slip HRO","Salary Structure HRO","Payroll Entry HRO","Employee HRO"]]}):
            frappe.throw("Legacy child ownership remains in " + child)
    for dt in ("Employee", "Salary Slip", "Payroll Entry", "Leave Allocation", "Attendance"):
        marker = "custom_sr_status" if dt == "Employee" else "custom_sr_managed"
        if not frappe.get_meta(dt).has_field(marker):
            frappe.throw("Native HRMS schema setup is missing: " + dt + "." + marker)
    # Exercise the actual permission-query hooks/server script against the native
    # table. A stale SQL table alias must fail verification, not the first UI load.
    from frappe.model.db_query import DatabaseQuery
    query = DatabaseQuery("Company")
    query.user = frappe.session.user
    condition = query.get_permission_query_conditions()
    if condition:
        frappe.db.sql("SELECT `tabCompany`.`name` FROM `tabCompany` WHERE (" + condition + ") LIMIT 0")
    return {"legacy_doctypes":0, "employees":frappe.db.count("Employee"),
            "salary_slips":frappe.db.count("Salary Slip"), "hrms_workspace":bool(frappe.db.exists("Workspace","HRMS"))}


def acquire_migration_lock():
    """Serialize this site's schema changes even across different containers.

    MariaDB advisory locks survive DDL commits and release when the migration
    connection closes. A filesystem lock alone cannot protect separate pods.
    """
    from hashlib import sha256
    key = 'sr_hrms_migrate_' + sha256(frappe.conf.db_name.encode()).hexdigest()[:32]
    result = frappe.db.sql('SELECT GET_LOCK(%s, 0)', (key,))
    if not result or result[0][0] != 1:
        frappe.throw('Another HRMS migration is already running for this database. Wait for it to finish before retrying.')


def repair_company_permission_scripts():
    """Retarget the SQL identifier in migrated Company permission scripts only.

    DocType Link fields are retargeted by migration, but script text is not.
    Keep every predicate and role check; never disable permission enforcement.
    """
    if not frappe.db.exists("DocType", "Server Script"):
        return
    for row in frappe.get_all("Server Script", filters={"script_type":"Permission Query",
            "reference_doctype":"Company", "disabled":0}, fields=["name", "script"]):
        updated = native_company_permission_script(row.script or "")
        if updated != row.script:
            doc = frappe.get_doc("Server Script", row.name)
            doc.script = updated
            doc.save(ignore_permissions=True)
            frappe.clear_cache()


def native_company_permission_script(script):
    return script.replace("`tabCompany HRO`", "`tabCompany`")


def verify_release(expected_app_path):
    """Stop deployment before maintenance/backup if bench imports another checkout."""
    from pathlib import Path
    actual = Path(frappe.get_app_path("sr_hrms")).resolve()
    expected = Path(expected_app_path).resolve()
    if actual != expected:
        frappe.throw(f"Wrong HRMS checkout: bench imports {actual}; deployment expects {expected}. "
                     "Correct the bench environment before migrating.")
    return {"app_path": str(actual)}

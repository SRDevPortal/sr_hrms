"""Preflight native cutover on any site before the first schema patch runs."""
import frappe


def before_migrate():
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
        if not frappe.db.exists("DocType", old) or not frappe.db.exists("DocType", new):
            continue
        for row in frappe.get_all(old, fields=["name"]):
            if frappe.db.exists(new, row.name):
                errors.append(f"Identity collision: {old} -> {new}: {row.name}")
    for old in ("Employee Company Transfer HRO",):
        if frappe.db.exists("DocType", old) and frappe.db.count(old):
            errors.append(f"Historical transfers need an explicit mapping: {old}")
    if frappe.db.exists("DocType", "Employee HRO"):
        identities = {"employee_number": set(), "user_id": set()}
        for row in frappe.get_all("Employee HRO", fields=["name", "employee_code", "user_id"]):
            for field, value in (("employee_number", row.employee_code), ("user_id", row.user_id)):
                normalized = str(value or '').strip().casefold()
                if normalized and normalized in identities[field]:
                    errors.append(f"Employee {row.name}: duplicate legacy {field}")
                identities[field].add(normalized)
                if value and frappe.db.exists("Employee", {field: value}):
                    candidate = frappe.db.get_value("Employee", {field:value}, "name")
                    errors.append(f"Employee {row.name}: native {field} already exists on Employee {candidate}")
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
    legacy = frappe.get_all("DocType", filters={"module":"SR HRMS", "name":["like","% HRO"]}, pluck="name")
    if legacy:
        frappe.throw("Native HRMS migration is incomplete: " + ", ".join(legacy))
    for child in ("Salary Detail", "Payroll Employee Detail", "Employee Education", "Employee External Work History"):
        if frappe.db.exists("DocType", child) and frappe.db.exists(child, {
                "parenttype":["in",["Salary Slip HRO","Salary Structure HRO","Payroll Entry HRO","Employee HRO"]]}):
            frappe.throw("Legacy child ownership remains in " + child)
    for dt in ("Employee", "Salary Slip", "Payroll Entry", "Leave Allocation", "Attendance"):
        marker = "custom_sr_status" if dt == "Employee" else "custom_sr_managed"
        if not frappe.get_meta(dt).has_field(marker):
            frappe.throw("Native HRMS schema setup is missing: " + dt + "." + marker)
    return {"legacy_doctypes":0, "employees":frappe.db.count("Employee"),
            "salary_slips":frappe.db.count("Salary Slip"), "hrms_workspace":bool(frappe.db.exists("Workspace","HRMS"))}

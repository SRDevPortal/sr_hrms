"""Local Employee integration rehearsal using the standard HRMS controller.

No HTTP endpoints or production hooks. This module is deliberately not enabled
until the remaining UI, lifecycle, permission and payroll adapters are ready.
"""
from pathlib import Path
import json

import frappe
from frappe.utils import getdate, validate_email_address

from sr_hrms.setup.standard_hrms_audit import schemas
from sr_hrms.setup.standard_ui_contract import employee_contract


def require_local_admin():
    if frappe.local.site != "sr-hro-test.local" or frappe.session.user != "Administrator":
        frappe.throw("Native Employee rehearsal is available only to the local Administrator.", frappe.PermissionError)


def require_schema_setup():
    """Allow trusted install/migrate hooks without exposing rehearsal tools."""
    if frappe.flags.in_migrate or frappe.flags.in_install or frappe.flags.in_patch:
        return
    require_local_admin()


def get_contract():
    source = schemas(Path(frappe.get_app_path("sr_hrms")) / "sr_hrms")
    # A schema contract is required after the old DocType definitions retire.
    # These JSON files are not installed as DocTypes.
    for name in ("Employee HRO", "Employee Education HRO", "Employee Previous Experience HRO", "Employee Company History HRO"):
        path = Path(frappe.get_app_path("sr_hrms")) / "setup/contracts" / (frappe.scrub(name) + ".json")
        if name not in source and path.exists():
            source[name] = json.loads(path.read_text())
    native = frappe.get_meta("Employee").as_dict()
    targets = {name: frappe.get_meta(name).as_dict()
               for name in ("Employee Education", "Employee External Work History")}
    return source, employee_contract(source["Employee HRO"], native, source, targets)


def install_rehearsal_fields():
    """Additive local schema setup, not a data migration or activation switch."""
    require_schema_setup()
    for obsolete in ("SR Employee Education", "SR Employee Previous Experience"):
        if frappe.db.exists("DocType", obsolete) and frappe.db.count(obsolete):
            frappe.throw("Migrate existing rows before retiring the duplicate child table: " + obsolete)
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    source, contract = get_contract()
    for name, child in contract["supporting_children"].items():
        child_fields = []
        for field in child["fields"]:
            copied = {k: v for k, v in field.items() if k in {
                "fieldname", "fieldtype", "label", "options", "reqd", "read_only", "in_list_view"}}
            if str(copied.get("options", "")).endswith(" HRO"):
                frappe.throw("Unresolved child link: " + name + "." + copied["fieldname"])
            child_fields.append(copied)
        _ensure_child_or_master(name, child_fields, child=True)
    custom = []
    for field in contract["custom_fields"]:
        field = dict(field)
        # The existing UI enforces its required fields. Requiring these globally
        # would break standard imports and unrelated native HRMS workflows.
        field["reqd"] = 0
        field["hidden"] = 1
        if field["fieldname"] == "custom_sr_status":
            # Frappe selects the first option when no default is configured.
            # Native forms must not silently opt into custom onboarding.
            field["options"] = "\n" + field["options"].lstrip("\n")
            field["default"] = ""
        if str(field.get("options", "")).endswith(" HRO"):
            frappe.throw("Unresolved custom link: " + field["fieldname"])
        custom.append(field)
    create_custom_fields({"Employee": custom, **contract["child_extensions"]}, update=True)
    retire_duplicate_employee_children()
    return contract


def retire_duplicate_employee_children():
    """Retire empty prototype tables once their standard replacements exist."""
    require_schema_setup()
    pairs = (("custom_sr_education", "SR Employee Education"),
             ("custom_sr_previous_experience", "SR Employee Previous Experience"))
    # Preflight every reference before any deletion. Data is never discarded.
    for fieldname, obsolete in pairs:
        if frappe.db.exists("DocType", obsolete) and frappe.db.count(obsolete):
            frappe.throw("Existing child records require explicit migration: " + obsolete)
        if frappe.db.exists("DocField", {"options": obsolete}):
            frappe.throw("A standard field still references " + obsolete)
        for field in frappe.get_all("Custom Field", filters={"options": obsolete}, fields=["name", "dt", "fieldname"]):
            if (field.dt, field.fieldname) != ("Employee", fieldname):
                frappe.throw("Another custom field still references " + obsolete)
    for fieldname, obsolete in pairs:
        name = frappe.db.get_value("Custom Field", {"dt": "Employee", "fieldname": fieldname, "options": obsolete})
        if name:
            frappe.delete_doc("Custom Field", name)
        if frappe.db.exists("DocType", obsolete):
            frappe.delete_doc("DocType", obsolete)


def _ensure_child_or_master(name, fields, child):
    if frappe.db.exists("DocType", name):
        meta = frappe.get_meta(name)
        if bool(meta.istable) != bool(child):
            frappe.throw("Existing supporting schema has a different type: " + name)
        for field in fields:
            existing = meta.get_field(field["fieldname"])
            if not existing or existing.fieldtype != field["fieldtype"] or (existing.options or "") != (field.get("options") or ""):
                frappe.throw("Existing supporting schema requires review: " + name + "." + field["fieldname"])
        return
    frappe.get_doc(dict(doctype="DocType", name=name, module="SR HRMS", custom=1,
        istable=int(child), autoname="hash", fields=fields,
        permissions=[] if child else [dict(role="Admin HRO", read=1, create=1, write=1, delete=1)]
    )).insert()


def save_employee(values, link_ids, name=None):
    require_local_admin()
    savepoint = "native_employee_" + frappe.generate_hash(length=8)
    frappe.db.savepoint(savepoint)
    try:
        return _save_employee(values, link_ids, name)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise


def _save_employee(values, link_ids, name=None):
    """Save the existing UI field vocabulary into a standard Employee.

    Explicit record mappings prevent accidentally linking identically labelled
    records in another company. Unsupported lifecycle states fail closed.
    Passwords are accepted as write-only input and stored by Frappe encryption.
    """
    require_local_admin()
    source, contract = get_contract()
    company = frappe.conf.get("sr_hrms_company")
    if not company or not frappe.db.exists("Company", company):
        frappe.throw("Configure an existing native company for the local rehearsal.")
    doc = frappe.get_doc("Employee", name) if name else frappe.new_doc("Employee")
    old_doc = frappe.get_doc("Employee", name) if name else None
    if name and doc.company != company:
        frappe.throw("Employee is outside the configured company.", frappe.PermissionError)
    old_user = doc.user_id
    old_code = doc.employee_number
    source_fields = {f["fieldname"]: f for f in source["Employee HRO"]["fields"]}
    for key, value in values.items():
        if key not in contract["mapping"]:
            frappe.throw("Unmapped Employee field: " + key)
        field = source_fields[key]
        if field.get("read_only"):
            frappe.throw("Derived Employee field cannot be supplied: " + key)
        if field["fieldtype"] == "Password" and value and set(str(value)) == {"*"}:
            continue
        if field["fieldtype"] in {"Table", "Table MultiSelect"}:
            child = source[field["options"]]
            allowed = {f["fieldname"]: f for f in child["fields"]
                       if f["fieldtype"] not in {"Section Break", "Column Break"}}
            rows = []
            for row in value or []:
                if set(row) - set(allowed):
                    frappe.throw("Unknown child fields in " + key)
                child_mapping = contract["child_mappings"].get(key, {})
                rows.append({child_mapping.get(k, k): _link(v, allowed[k], link_ids, company) for k, v in row.items()})
            value = rows
        else:
            value = _link(value, field, link_ids, company)
        doc.set(contract["mapping"][key]["target"], value)
    doc.employee_number = (doc.employee_number or "").strip().upper()
    from sr_hrms.services.employee_codes import validate_business_code
    validate_business_code(doc.employee_number, False, old_code if name else None, company=company)
    if not doc.employee_number:
        frappe.throw("Employee code is required.")
    frappe.get_doc("Company", company, for_update=True)
    if frappe.db.exists("Employee", {"company": company, "employee_number": doc.employee_number,
                                     "name": ["!=", doc.name or ""]}):
        frappe.throw("Employee code already exists in this company.")
    if doc.company != company:
        frappe.throw("Employee must belong to the configured company.", frappe.PermissionError)
    status = doc.get("custom_sr_status")
    from sr_hrms.services.native_employee_controller import STATUSES
    if status not in STATUSES:
        frappe.throw("Select a valid employee status.")
    doc.status = STATUSES[status]
    gender = doc.get("custom_sr_gender")
    if gender:
        if not frappe.db.exists("Gender", gender):
            frappe.throw("Resolve the Gender master mapping before saving: " + gender)
        doc.gender = gender
    doc.relieving_date = doc.get("custom_sr_last_working_date")
    # Preserve both dates; standard attendance uses the company joining date.
    if status != "Pending Onboarding" and (not doc.date_of_joining or not doc.date_of_birth):
        frappe.throw("Joining date and date of birth are required by native Employee.")
    if doc.date_of_birth and doc.date_of_joining and getdate(doc.date_of_birth) >= getdate(doc.date_of_joining):
        frappe.throw("Date of birth must precede joining date.")
    from sr_hrms.services.native_employee_rules import validate_employee
    validate_employee(doc, contract, old_doc)
    if not frappe.conf.get("sr_native_employee_backend"):
        _provision_login(doc, old_user)
    from sr_hrms.single_company import _native_employee_login
    token = _native_employee_login.set(doc.user_id)
    try:
        if name:
            doc.save()
        else:
            doc.insert()
    finally:
        _native_employee_login.reset(token)
    return read_employee(doc.name)


def _provision_login(doc, old_user):
    from sr_hrms.services.employee_activation import independent_status
    email = (doc.get("custom_sr_login_email") or "").strip().lower()
    if not email:
        if doc.user_id != old_user:
            frappe.throw("Use Login Email to create or attach an employee login.")
        return
    if validate_email_address(email, throw=True) != email or any(c in email for c in ",<>"):
        frappe.throw("Enter one valid login email.")
    if old_user and old_user != email:
        frappe.throw("An existing employee login cannot be reassigned.")
    if frappe.db.exists("Employee HRO", {"user_id": email}):
        frappe.throw("This account still belongs to a legacy employee. Migrate its mapping before linking it.")
    if frappe.db.exists("Employee", {"user_id": email, "name": ["!=", doc.name or ""]}):
        frappe.throw("This account already belongs to another native employee.")
    if frappe.db.exists("User", email):
        user = frappe.get_doc("User", email)
        if independent_status():
            if old_user != email:
                from sr_hrms.services.employee_identity import eligible_user
                eligible_user(email, doc)
        elif not user.enabled or user.hro_role != "Employee HRO":
            frappe.throw("Only an enabled Employee account can be attached in this rehearsal.")
    else:
        from sr_hrms.single_company import _employee_onboarding_user
        user = frappe.get_doc(dict(doctype="User", email=email, first_name=doc.first_name,
            last_name=doc.last_name, user_type="System User", enabled=0 if independent_status() else 1,
            hro_role="Employee HRO", roles=[dict(role="Employee HRO")], send_welcome_email=0))
        token = _employee_onboarding_user.set(user)
        try:
            user.insert()
        finally:
            _employee_onboarding_user.reset(token)
    doc.custom_sr_login_email = email
    doc.user_id = email
    doc.create_user_permission = 1


def _link(value, field, links, company):
    if not value or field["fieldtype"] != "Link":
        return value
    key = (field["options"], value)
    if key not in links:
        frappe.throw("Explicit link mapping required: " + field["fieldname"])
    from sr_hrms.setup.standard_ui_contract import LINK_TARGETS
    target = LINK_TARGETS.get(field["options"], field["options"])
    mapped = links[key]
    if not frappe.db.exists(target, mapped):
        frappe.throw("Mapped record does not exist: " + field["fieldname"])
    if target == "Company" and mapped != company:
        frappe.throw("Company mapping is outside the configured company.", frappe.PermissionError)
    if frappe.get_meta(target).has_field("company"):
        assigned = frappe.db.get_value(target, mapped, "company")
        if assigned and assigned != company:
            frappe.throw("Linked record is outside the configured company.", frappe.PermissionError)
    return mapped


def read_employee(name):
    require_local_admin()
    doc = frappe.get_doc("Employee", name)
    if doc.company != frappe.conf.get("sr_hrms_company"):
        frappe.throw("Employee is outside the configured company.", frappe.PermissionError)
    _, contract = get_contract()
    result = {"name": doc.name}
    for key, mapping in contract["mapping"].items():
        # Do not return even encrypted/masked password placeholders to the UI.
        if mapping.get("sensitive"):
            continue
        value = doc.get(mapping["target"])
        if isinstance(value, list):
            child_mapping = contract["child_mappings"].get(key)
            value = [{source: row.get(target) for source, target in child_mapping.items()} for row in value] if child_mapping else [r.as_dict() for r in value]
        result[key] = value
    return result

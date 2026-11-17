"""Install the custom employee form layout on standard Employee, locally."""
import json

import frappe
from sr_hrms.services import employee_gateway
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from sr_hrms.setup.native_master_schema import make_property_setter

from sr_hrms.services.native_employee import require_schema_setup, install_rehearsal_fields, get_contract
from sr_hrms.setup.native_employee_layout import compile_layout
from sr_hrms.setup.standard_hrms_audit import LAYOUT


def install_permissions(spec=None):
    """Install the Employee role contract as well as its form layout."""
    from sr_hrms.setup.native_master_schema import _permission, contract

    spec = spec or contract("Employee HRO")
    # Custom permissions replace native DocPerm rows, so preserve the native
    # grants when creating the first customization on a fresh installation.
    if not frappe.db.exists("Custom DocPerm", {"parent": "Employee"}):
        for row in frappe.get_all("DocPerm", filters={"parent": "Employee"}, fields=["*"]):
            _permission("Employee", row)
    for row in spec["permissions"]:
        # Custom DocPerm defaults can grant export/print even when the contract
        # omits them. Omitted capabilities must remain disabled.
        permissions = dict.fromkeys(("read", "write", "create", "delete", "submit",
                                     "cancel", "amend", "report", "export", "import",
                                     "share", "print", "email", "select"), 0)
        _permission("Employee", {**permissions, **row})
    frappe.clear_cache(doctype="Employee")


def execute():
    require_schema_setup()
    install_rehearsal_fields()
    source, contract = get_contract()
    install_permissions(source["Employee HRO"])
    layout = compile_layout(source["Employee HRO"], contract)
    assignment_fields = [
        dict(fieldname='custom_sr_work_leave_tab', fieldtype='Tab Break', label='Work & Leave Assignment'),
        dict(fieldname='custom_sr_work_leave_section', fieldtype='Section Break', label='Assignments'),
        dict(fieldname='custom_sr_work_leave_panel', fieldtype='HTML', label='Work & Leave Assignment'),
    ]
    layout['fields'].extend(assignment_fields)
    layout['field_order'].extend(field['fieldname'] for field in assignment_fields)
    create_custom_fields({'Employee': assignment_fields}, update=True)
    breaks = [{k: v for k, v in field.items() if k in
               {"fieldname", "fieldtype", "label", "collapsible", "permlevel"}}
              for field in layout["fields"] if field["fieldtype"] in LAYOUT]
    for field in breaks:
        if field.get("label"):
            field["label"] = field["label"].replace(" HRO", "")
    create_custom_fields({"Employee": breaks}, update=True)
    meta = employee_gateway.get_meta("Employee")
    visible = set(layout["field_order"])
    # Preserve upstream field definitions and server-side mandatory checks.
    # Only presentation metadata changes; the native controller remains active.
    for field in meta.fields:
        hidden = field.fieldname not in visible and not (field.reqd and not field.default)
        make_property_setter("Employee", field.fieldname, "hidden", int(hidden), "Check")
    for field in layout["fields"]:
        for key, kind in (("label", "Data"), ("description", "Text"), ("read_only", "Check"), ("hidden", "Check"),
                          ("depends_on", "Data"), ("mandatory_depends_on", "Data"),
                          ("read_only_depends_on", "Data")):
            value = field.get(key, 0 if kind == "Check" else "")
            if isinstance(value, str):
                value = value.replace(" HRO", "")
            make_property_setter("Employee", field["fieldname"], key, value, kind)
    order = layout["field_order"] + [field.fieldname for field in meta.fields if field.fieldname not in visible]
    make_property_setter("Employee", None, "field_order", json.dumps(order), "Data", for_doctype=True)
    make_property_setter("Employee", None, "search_fields",
        "employee_number,employee_name,custom_sr_login_email,company_email", "Data", for_doctype=True)
    make_property_setter("Employee", None, "title_field", "employee_name", "Data", for_doctype=True)
    make_property_setter("Employee", None, "show_title_field_in_link", 1, "Check", for_doctype=True)
    make_property_setter("Employee", "custom_sr_login_email", "in_standard_filter", 1, "Check")
    from sr_hrms.services.gender_options import ensure_master_choices
    make_property_setter('Employee', 'custom_sr_gender', 'options',
        '\n' + '\n'.join(ensure_master_choices()), 'Text')
    make_property_setter('Employee', 'custom_sr_gender', 'default', '', 'Data')
    for key in ('in_list_view', 'in_standard_filter'):
        make_property_setter('Employee', 'custom_sr_status', key, int(key == 'in_standard_filter'), 'Check')
        make_property_setter('Employee', 'status', key, 0, 'Check')
    if frappe.conf.get('sr_hrms_company'):
        from sr_hrms.services.employee_repository import fieldname
        for name in ('company', 'company_history', 'user_id'):
            make_property_setter('Employee', fieldname(name), 'hidden', 1, 'Check')
        make_property_setter('Employee', 'company', 'read_only', 1, 'Check')
    frappe.clear_cache(doctype="Employee")
    installed = employee_gateway.get_meta("Employee")
    assert [f.fieldname for f in installed.fields][:len(visible)] == layout["field_order"]
    return {"doctype": "Employee", "layout_fields": len(layout["fields"]),
            "old_routes_redirected": bool(frappe.conf.get("sr_native_employee_backend"))}

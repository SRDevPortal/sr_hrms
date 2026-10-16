"""Reuse standard Shift Type while retaining the application's attendance policy."""
import frappe

FIELDS = {"begin_checkin_before_shift_minutes": "begin_check_in_before_shift_start_time",
          "allow_checkin_after_shift_minutes": "allow_check_out_after_shift_end_time"}


def execute():
    from sr_hrms.setup.native_master_schema import install, contract
    from sr_hrms.patches.v1_0.migrate_native_employment_masters import _retarget
    old, new = "Shift Type HRO", "Shift Type"
    if not frappe.db.exists("DocType", old):
        return
    rows = frappe.get_all(old, fields=["*"])
    for row in rows:
        if frappe.db.exists(new, row.name):
            frappe.throw("Native shift ID already exists: " + row.name)
    install()
    field_map = {destination: source for source, destination in FIELDS.items()}
    for row in rows:
        values = {f["fieldname"]: row.get(field_map.get(f["fieldname"], f["fieldname"]))
                  for f in contract(new)["fields"] if f["fieldtype"] not in {"Section Break", "Column Break"}}
        # Existing custom attendance processing stays in control until Employee,
        # Checkin and Attendance are migrated together. Never run two processors.
        doc = frappe.get_doc(dict(values, doctype=new, enable_auto_attendance=0))
        doc.insert(set_name=row.name, ignore_permissions=True)
        frappe.db.set_value(new, doc.name, {key: row[key] for key in
            ("creation", "modified", "owner", "modified_by")}, update_modified=False)
    _retarget(old, new)
    frappe.db.delete("Property Setter", {"doc_type": old})
    frappe.delete_doc("DocType", old, force=True, ignore_permissions=True)
    frappe.clear_cache()

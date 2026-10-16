"""Read retired source schemas without importing their removed controllers."""
import frappe


class LegacyRecord(frappe._dict):
    def get_password(self, fieldname, raise_exception=True):
        from frappe.utils.password import get_decrypted_password
        return get_decrypted_password(self.doctype, self.name, fieldname,
                                      raise_exception=raise_exception)


def get_legacy_doc(doctype, name):
    """Migration-only, read-only document snapshot including owned child rows."""
    if not (frappe.flags.in_patch or frappe.flags.in_migrate):
        frappe.throw("Legacy document reader is available only during migration.")
    values = frappe.db.get_value(doctype, name, "*", as_dict=True)
    if not values:
        frappe.throw(f"Missing legacy migration source: {doctype} {name}")
    doc = LegacyRecord(values)
    doc.doctype = doctype
    for field in frappe.get_meta(doctype).get_table_fields():
        doc[field.fieldname] = frappe.get_all(field.options,
            filters={"parent": name, "parenttype": doctype, "parentfield": field.fieldname},
            fields=["*"], order_by="idx asc")
    return doc

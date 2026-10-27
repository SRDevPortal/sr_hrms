from sr_hrms.single_company import can_manage_operational_document
from sr_hrms.single_company import is_admin
import frappe
from frappe import _
from frappe.model.document import Document


class CompanyMaster(Document):
    master_label_field = None

    def validate(self):
        label_field = self.master_label_field
        if label_field:
            value = " ".join((self.get(label_field) or "").split())
            self.set(label_field, value)
            duplicate = frappe.db.exists(
                self.doctype,
                {
                    "company": self.company,
                    label_field: value,
                    "name": ["!=", self.name or ""],
                },
            )
            if duplicate:
                frappe.throw(_("{0} already exists in company {1}.").format(value, self.company))

        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.company != self.company:
            frappe.throw(_("Company cannot be changed after this record is created."))

    def on_trash(self):
        if not can_manage_operational_document(self):
            frappe.throw(
                _("Company masters cannot be deleted; disable them instead."),
                frappe.PermissionError,
            )

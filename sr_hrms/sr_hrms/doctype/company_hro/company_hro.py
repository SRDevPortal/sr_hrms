import re

import frappe
from frappe import _
from frappe.model.document import Document


class CompanyHRO(Document):
    def autoname(self):
        # Choose the stable ID once; later display-name edits must not rename links.
        self.name = " ".join((self.company_name or "").split())

    def validate(self):
        self.company_name = " ".join((self.company_name or "").split())
        self.abbreviation = (self.abbreviation or "").strip().upper()

        if not re.fullmatch(r"[A-Z0-9]{2,10}", self.abbreviation):
            frappe.throw(_("Company HRO abbreviation must contain 2–10 uppercase letters or digits."))

        self._validate_identifier("pan", r"[A-Z]{5}[0-9]{4}[A-Z]", _("PAN"))
        self._validate_identifier("gstin", r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", _("GSTIN"))
        self._validate_identifier("cin", r"[A-Z][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}", _("CIN"))

    def _validate_identifier(self, fieldname, pattern, label):
        value = (self.get(fieldname) or "").replace(" ", "").upper()
        self.set(fieldname, value)
        if value and not re.fullmatch(pattern, value):
            frappe.throw(_("{0} has an invalid format.").format(label))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Only Administrator can delete a Company HRO."), frappe.PermissionError)

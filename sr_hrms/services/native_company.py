"""Company profile extensions on ERPNext's accounting-aware Company controller."""
import re

import frappe
from erpnext.setup.doctype.company.company import Company


class NativeCompany(Company):
    def on_update(self):
        from sr_hrms.setup.standard_master_prerequisites import ensure_standard_masters
        ensure_standard_masters()
        super().on_update()

    def before_rename(self, old, new, merge=False):
        frappe.throw('Company ID renaming is disabled. Edit Company Name in the profile instead.')

    def _sync_autoname_field(self):
        # ERPNext's field naming normally resets company_name to the record ID.
        # The existing UI treats this as an editable display name while all
        # accounting links retain the configured, immutable company identity.
        if not self.is_new() and self.name == frappe.conf.get("hro_company"):
            return
        super()._sync_autoname_field()

    def validate(self):
        self.company_name = " ".join((self.company_name or "").split())
        self.abbr = (self.abbr or "").strip().upper()
        old = self.get_doc_before_save()
        if (not old or old.abbr != self.abbr) and not re.fullmatch(r"[A-Z0-9]{2,10}", self.abbr):
            frappe.throw("Company abbreviation must contain 2–10 uppercase letters or digits.")
        for field, pattern, label in (
            ("pan", r"[A-Z]{5}[0-9]{4}[A-Z]", "PAN"),
            ("gstin", r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", "GSTIN"),
            ("cin", r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}", "CIN"),
        ):
            value = self.get(field)
            if value:
                value = re.sub(r"\s+", "", value).upper()
                if not re.fullmatch(pattern, value):
                    frappe.throw(f"{label} has an invalid format.")
                self.set(field, value)
        super().validate()

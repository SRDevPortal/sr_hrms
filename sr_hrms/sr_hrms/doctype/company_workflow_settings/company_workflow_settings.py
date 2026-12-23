import frappe
from frappe.model.document import Document

from sr_hrms.single_company import company, require_admin


class CompanyWorkflowSettings(Document):
    def validate(self):
        require_admin()
        if not company() or self.company != company() or self.name != self.company:
            frappe.throw("Choose the configured HRMS company.", frappe.PermissionError)
        if not self.enabled:
            return
        if self.routing:
            if not self.routes:
                frappe.throw("Add a joining rule before enabling routing.")
            seen = set()
            for row in self.routes:
                key = (row.department or "", row.designation or "")
                if not any(key) or key in seen:
                    frappe.throw("Provide a unique department or designation for each rule.")
                seen.add(key)
                if row.department and frappe.db.get_value("Department", row.department, "company") != self.company:
                    frappe.throw("Choose a department from this company.")
                if not frappe.db.get_value("Joining Checklist Template", row.checklist, "enabled"):
                    frappe.throw("Choose an enabled checklist.")
        if self.signing:
            if not self.agreements:
                frappe.throw("Add at least one document to sign.")
            seen = set()
            for row in self.agreements:
                if not all((row.get(key) or "").strip() for key in ("title", "version_label", "body", "consent")):
                    frappe.throw("Complete all document and consent fields.")
                key = row.title.strip().casefold()
                if key in seen:
                    frappe.throw("Document titles must be unique.")
                seen.add(key)

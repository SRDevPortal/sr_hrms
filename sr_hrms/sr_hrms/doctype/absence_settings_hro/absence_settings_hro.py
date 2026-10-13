import frappe
from frappe.model.document import Document


class AbsenceSettingsHRO(Document):
    def validate(self):
        seen=set()
        for row in self.categories:
            row.label=(row.label or '').strip()
            if not row.label or row.label.lower() in seen: frappe.throw('Category names must be unique and non-empty.')
            seen.add(row.label.lower())
            if row.behavior in ('Party','DH','NH') and row.allow_half_day:
                frappe.throw('Party, DH and NH are full-day categories. Disable Half Day for these rows.')

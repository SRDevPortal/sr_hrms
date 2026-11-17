from frappe.model.document import Document
import frappe
from frappe.utils import cint

class JoiningSettings(Document):
    def validate(self):
        self.candidate_idle_minutes=cint(self.candidate_idle_minutes or 60)
        self.candidate_max_minutes=cint(self.candidate_max_minutes or 480)
        if not 5 <= self.candidate_idle_minutes <= 240:
            frappe.throw('Candidate inactivity timeout must be between 5 and 240 minutes.')
        if not self.candidate_idle_minutes <= self.candidate_max_minutes <= 1440:
            frappe.throw('Maximum candidate session must be at least the inactivity timeout and at most 1440 minutes.')

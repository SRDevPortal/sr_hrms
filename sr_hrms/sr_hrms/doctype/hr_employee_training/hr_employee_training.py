import frappe
from frappe.model.document import Document
from frappe.utils import add_days, cint, getdate, now_datetime, today
from sr_hrms.services.attendance.rules import require_company_hr_manager
from contextvars import ContextVar
from sr_hrms.services.lifecycle_policy import applies, settings, ENROLLING

CLOSING = ContextVar("hr_training_closing", default=False)


class HREmployeeTraining(Document):
    def validate(self):
        emp = frappe.get_doc("Employee", self.employee, for_update=True)
        if not ENROLLING.get():
            require_company_hr_manager(emp.company)
        old = self.get_doc_before_save()
        if not old:
            cfg = settings(emp.company)
            if (emp.status != "Active" or not applies(cfg, emp.date_of_joining, "training_enabled") or
                    emp.designation != cfg.get("training_designation")):
                frappe.throw("Employee does not match the active training policy.")
            self.company, self.employee_name = emp.company, emp.employee_name
            self.start_date = emp.date_of_joining
            self.duration_days = cint(cfg["training_days"])
            self.end_date = add_days(self.start_date, self.duration_days - 1)
            self.status = "In Progress"
            self.completed_by = self.completed_on = None
        else:
            for field in ("employee", "company", "start_date", "end_date", "duration_days"):
                if str(self.get(field)) != str(old.get(field)):
                    frappe.throw("Training employee and policy snapshot cannot be changed.")
            if not CLOSING.get():
                if old.status != "In Progress":
                    frappe.throw("Completed or cancelled training is locked.")
                self.status = old.status
                self.completed_by, self.completed_on = old.completed_by, old.completed_on

    @frappe.whitelist(methods=["POST"])
    def finish(self, outcome, note):
        require_company_hr_manager(self.company)
        frappe.get_doc(self.doctype, self.name, for_update=True)
        self.reload()
        require_company_hr_manager(self.company)
        if self.status != "In Progress":
            frappe.throw("Training has already been completed or cancelled.")
        if frappe.db.get_value("Employee", self.employee, "user_id") == frappe.session.user:
            frappe.throw("Another HR reviewer must close your training.", frappe.PermissionError)
        if outcome not in ("Completed", "Cancelled") or not (note or "").strip():
            frappe.throw("Choose Completed or Cancelled and provide review evidence.")
        if outcome == "Completed" and getdate(today()) < getdate(self.end_date):
            frappe.throw("Training cannot be completed before its scheduled end date.")
        self.status, self.review_notes = outcome, note.strip()
        self.completed_by, self.completed_on = frappe.session.user, now_datetime()
        token = CLOSING.set(True)
        try:
            self.save()
        finally:
            CLOSING.reset(token)

    def on_trash(self):
        frappe.throw("Cancel unused training records; retain the review history.")

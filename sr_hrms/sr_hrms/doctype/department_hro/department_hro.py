import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet


class DepartmentHRO(NestedSet):
    nsm_parent_field = "parent_department"

    def validate(self):
        self.department_name = " ".join((self.department_name or "").split())
        old_doc = self.get_doc_before_save()
        if old_doc and old_doc.company != self.company:
            frappe.throw(_("Company HRO cannot be changed after a Department HRO is created."))

        if self.parent_department:
            parent_company = frappe.db.get_value("Department HRO", self.parent_department, "company")
            if parent_company != self.company:
                frappe.throw(_("Parent Department HRO must belong to the same Company HRO."))

        duplicate = frappe.db.exists(
            "Department HRO",
            {
                "company": self.company,
                "department_name": self.department_name,
                "name": ["!=", self.name or ""],
            },
        )
        if duplicate:
            frappe.throw(_("Department HRO already exists in this Company HRO."))

    def on_trash(self):
        if frappe.session.user != "Administrator":
            frappe.throw(_("Disable Departments instead of deleting them."), frappe.PermissionError)
        super().on_trash()

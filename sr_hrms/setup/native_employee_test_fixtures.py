"""Transaction-local standard masters for migration integration tests."""
import frappe


def employment_masters(company):
    suffix = frappe.generate_hash(length=8)
    department = frappe.get_doc(dict(doctype="Department", department_name="Migration " + suffix,
                                     company=company)).insert()
    designation = frappe.get_doc(dict(doctype="Designation", designation_name="Migration " + suffix, company=company)).insert()
    employment = frappe.get_doc(dict(doctype="Employment Type", employee_type_name="Migration " + suffix, company=company)).insert()
    values = dict(department="ui-department", designation="ui-designation", employment_type="ui-employment")
    links = {("Department", "ui-department"): department.name,
             ("Designation", "ui-designation"): designation.name,
             ("Employment Type", "ui-employment"): employment.name}
    return values, links

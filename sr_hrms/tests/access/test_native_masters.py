import frappe

from sr_hrms.tests.shared.base import FrappeTestCase
from sr_hrms.tests.shared.factories import create_company


class TestNativeEmploymentMasters(FrappeTestCase):
    def test_migrated_ids_do_not_replace_readable_labels(self):
        frappe.set_user("Administrator")
        company = create_company("Native master identity")
        for dt, label_field in (("Designation", "designation_name"),
                                 ("Employment Type", "employee_type_name"), ("Branch", "branch")):
            token = frappe.generate_hash(length=10)
            label = "Readable " + token
            doc = frappe.get_doc(dict(doctype=dt, company=company.name, **{label_field: label}))
            doc.insert(set_name=token)
            self.assertEqual(doc.name, token)
            self.assertEqual(frappe.db.get_value(dt, token, label_field), label)
            doc.set(label_field, "Updated " + token)
            doc.save()
            self.assertEqual(doc.name, token)
            self.assertEqual(frappe.db.get_value(dt, token, label_field), "Updated " + token)

    def test_native_calendar_validates_and_keeps_holiday_kind(self):
        company = create_company("Native calendar")
        token = frappe.generate_hash(length=10)
        doc = frappe.get_doc(dict(doctype="Holiday List", company=company.name,
            holiday_list_name="Calendar " + token, from_date="2026-01-01", to_date="2026-12-31",
            holidays=[dict(holiday_date="2026-09-19",description="Special day",holiday_type="NH")]))
        doc.insert(set_name=token)
        self.assertEqual(doc.total_holidays, 1)
        self.assertEqual(doc.holiday_list_name, "Calendar " + token)
        self.assertEqual(doc.holidays[0].holiday_type, "NH")
        doc.append("holidays",dict(holiday_date="2026-09-19",description="Duplicate"))
        with self.assertRaises(frappe.ValidationError): doc.save()

    def test_native_department_still_enforces_tree_parent(self):
        frappe.set_user("Administrator")
        company = create_company("Native department tree")
        parent = frappe.get_doc(dict(doctype="Department", company=company.name,
            department_name=frappe.generate_hash(length=10), is_group=0)).insert()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc(dict(doctype="Department", company=company.name,
                department_name=frappe.generate_hash(length=10), parent_department=parent.name)).insert()

import unittest
from sr_hrms.setup.standard_hrms_audit import audit, compare


class TestStandardHrmsAudit(unittest.TestCase):
    def test_reports_missing_fields_and_lifecycle_without_guessing(self):
        source = {"name": "Employee HRO", "fields": [
            {"fieldname": "original_joining_date", "fieldtype": "Date"}]}
        target = {"name": "Employee", "is_submittable": 1, "fields": [
            {"fieldname": "date_of_joining", "fieldtype": "Date", "reqd": 1}]}
        result = compare(source, target)
        self.assertTrue(result["submission_lifecycle_differs"])
        self.assertEqual(result["mandatory_target_fields_without_same_name_source"], ["date_of_joining"])
        self.assertIsNone(result["fields"][0]["target"])
        self.assertFalse(result["fields"][0]["behavior_verified"])

    def test_links_and_select_options_require_review(self):
        source = {"name": "Test HRO", "fields": [
            {"fieldname": "employee", "fieldtype": "Link", "options": "Employee HRO"},
            {"fieldname": "status", "fieldtype": "Select", "options": "Approved"}]}
        target = {"name": "Test", "fields": [
            {"fieldname": "employee", "fieldtype": "Link", "options": "Employee"},
            {"fieldname": "status", "fieldtype": "Select", "options": "Submitted"}]}
        result = compare(source, target)["fields"]
        self.assertIn("record_id_mapping_required", result[0]["issues"])
        self.assertIn("options_or_link_target_differs", result[1]["issues"])

    def test_no_target_is_explicitly_unresolved(self):
        result = audit({"Work Schedule": {"name": "Work Schedule"}}, {})
        self.assertEqual(result["candidate_count"], 0)
        self.assertEqual(result["unresolved_count"], 1)

    def test_layout_fields_not_treated_as_data_loss(self):
        result = compare({"name": "A", "fields": [
            {"fieldname": "section", "fieldtype": "Section Break"}]}, {"name": "B"})
        self.assertEqual(result["fields"], [])

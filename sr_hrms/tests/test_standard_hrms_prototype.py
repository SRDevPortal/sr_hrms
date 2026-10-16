import unittest
from sr_hrms.setup.standard_hrms_prototype import plan_employee


class TestEmployeeMigrationPrototype(unittest.TestCase):
    def setUp(self):
        self.schema = {"name": "Employee", "fields": [
            {"fieldname": "first_name", "fieldtype": "Data", "reqd": 1},
            {"fieldname": "company", "fieldtype": "Link", "options": "Company", "reqd": 1},
            {"fieldname": "status", "fieldtype": "Select", "options": "Active\nInactive", "reqd": 1}]}
        self.source = dict(doctype="Employee HRO", name="old-id", first_name="Test", company="old-company", status="Active")
        self.mapping = dict(first_name="first_name", company="company", status="status")
        self.links = {("Company", "old-company"): "new-company"}

    def plan(self, **kwargs):
        return plan_employee(self.source, self.schema, self.mapping, self.links, **kwargs)

    def test_explicit_mapping_produces_draft_without_reusing_source_id(self):
        result = self.plan()
        self.assertTrue(result["ready_for_controller_validation"])
        self.assertEqual(result["draft"]["company"], "new-company")
        self.assertNotIn("name", result["draft"])
        self.assertEqual(result["writes_performed"], 0)
        self.assertFalse(result["controller_validation_performed"])

    def test_missing_link_blocks_draft(self):
        self.links.clear()
        self.assertIsNone(self.plan()["draft"])

    def test_pending_onboarding_cannot_silently_become_active(self):
        self.source["status"] = "Pending Onboarding"
        self.assertIsNone(self.plan()["draft"])

    def test_no_silent_field_loss(self):
        self.source["bank_account_number"] = "synthetic"
        self.assertIsNone(self.plan()["draft"])
        self.assertTrue(self.plan(archive_fields=["bank_account_number"])["ready_for_controller_validation"])

    def test_required_value_blocks_draft(self):
        del self.source["first_name"]
        self.assertIsNone(self.plan()["draft"])

    def test_duplicate_destination_blocks_draft(self):
        self.mapping["preferred_name"] = "first_name"
        self.assertIsNone(self.plan()["draft"])

    def test_repeat_is_deterministic_and_does_not_mutate_source(self):
        before = self.source.copy()
        self.assertEqual(self.plan(), self.plan())
        self.assertEqual(before, self.source)

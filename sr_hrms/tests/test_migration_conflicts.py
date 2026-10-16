import copy
import unittest

from sr_hrms.setup.migration_conflicts import employee_conflicts


class EmployeeConflictTests(unittest.TestCase):
    def setUp(self):
        self.legacy = [{"name": "legacy-1", "employee_code": "EMP-1", "user_id": "person@example.test"}]

    def test_shared_user_alone_never_suggests_profile_reuse(self):
        native = [{"name": "native-1", "employee_number": "OTHER", "user_id": "person@example.test", "company": "Company"}]
        candidate = employee_conflicts(self.legacy, native, "Company")[0]["candidates"][0]
        self.assertEqual(candidate["matched_fields"], ["user_id"])
        self.assertEqual(candidate["review_action"], "review_identity_and_user_link")

    def test_code_user_and_company_are_all_required_for_reuse_review(self):
        native = [{"name": "native-1", "employee_number": "emp-1", "user_id": "PERSON@example.test", "company": "Company"}]
        candidate = employee_conflicts(self.legacy, native, "Company")[0]["candidates"][0]
        self.assertEqual(candidate["review_action"], "compare_profiles_for_reuse")
        native[0]["company"] = "Different company"
        self.assertEqual(employee_conflicts(self.legacy, native, "Company")[0]["candidates"][0]["review_action"],
                         "review_identity_and_user_link")

    def test_multiple_matches_are_reported_without_picking_one(self):
        native = [{"name": "native-1", "employee_number": "EMP-1", "company": "Company"},
                  {"name": "native-2", "user_id": "person@example.test", "company": "Company"}]
        report = employee_conflicts(self.legacy, native, "Company")[0]
        self.assertTrue(report["multiple_native_candidates"])
        self.assertEqual(len(report["candidates"]), 2)

    def test_diagnostics_do_not_modify_records_or_output_user_credentials(self):
        native = [{"name": "native-1", "user_id": "person@example.test", "company": "Company"}]
        before = copy.deepcopy((self.legacy, native))
        result = employee_conflicts(self.legacy, native, "Company")
        self.assertEqual((self.legacy, native), before)
        self.assertNotIn("person@example.test", str(result))

    def test_blank_user_links_do_not_create_false_matches(self):
        self.legacy[0]["user_id"] = None
        self.assertEqual(employee_conflicts(self.legacy, [{"name": "native-1", "user_id": None}], "Company"), [])


if __name__ == "__main__":
    unittest.main()

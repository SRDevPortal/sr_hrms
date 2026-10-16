import unittest

from sr_hrms.setup.standard_ui_contract import employee_contract, translate_values


class TestStandardUIContract(unittest.TestCase):
    def setUp(self):
        self.source = {"name": "Employee HRO", "fields": [
            {"fieldname": "first_name", "fieldtype": "Data"},
            {"fieldname": "company", "fieldtype": "Link", "options": "Company"},
            {"fieldname": "status", "fieldtype": "Select", "options": "Pending Onboarding\nActive\nOn Leave"},
            {"fieldname": "bank_account_number", "fieldtype": "Password", "permlevel": 1},
            {"fieldname": "current_company_joining_date", "fieldtype": "Date"},
        ]}
        self.native = {"name": "Employee", "fields": [
            {"fieldname": "first_name", "fieldtype": "Data"},
            {"fieldname": "company", "fieldtype": "Link", "options": "Company"},
            {"fieldname": "status", "fieldtype": "Select", "options": "Active\nInactive\nLeft", "reqd": 1},
            {"fieldname": "bank_account_number", "fieldtype": "Data"},
            {"fieldname": "date_of_joining", "fieldtype": "Date", "reqd": 1},
        ]}
        self.contract = employee_contract(self.source, self.native, {}, {})

    def test_all_fields_have_unique_storage(self):
        targets = [m["target"] for m in self.contract["mapping"].values()]
        self.assertEqual(len(targets), len(self.source["fields"]))
        self.assertEqual(len(targets), len(set(targets)))
        self.assertEqual(self.contract["mapping"]["current_company_joining_date"]["target"], "date_of_joining")

    def test_encrypted_fields_are_not_downgraded(self):
        bank = next(f for f in self.contract["custom_fields"] if f["fieldname"] == "custom_sr_bank_account_number")
        self.assertEqual(bank["fieldtype"], "Password")
        self.assertEqual(bank["permlevel"], 1)
        with self.assertRaisesRegex(ValueError, "Dedicated adapter"):
            translate_values({"bank_account_number": "synthetic"}, self.contract, {}, self.source)

    def test_pending_status_is_preserved_without_activation(self):
        values = translate_values({"status": "Pending Onboarding"}, self.contract, {}, self.source)
        self.assertEqual(values, {"custom_sr_status": "Pending Onboarding"})
        self.assertFalse(self.contract["ready_for_activation"])
        self.assertIn("status", self.contract["mandatory_native_fields_to_resolve"])

    def test_links_require_explicit_mapping(self):
        with self.assertRaisesRegex(ValueError, "Explicit link"):
            translate_values({"company": "Old"}, self.contract, {}, self.source)
        self.assertEqual(translate_values({"company": "Old"}, self.contract,
            {("Company", "Old"): "New"}, self.source), {"company": "New"})

    def test_unknown_fields_are_not_silently_discarded(self):
        with self.assertRaisesRegex(ValueError, "Unmapped"):
            translate_values({"unknown": 1}, self.contract, {}, self.source)

    def test_existing_standard_children_are_reused(self):
        from pathlib import Path
        from sr_hrms.setup.standard_hrms_audit import schemas
        from sr_hrms.tests.shared.contracts import source_contracts
        source = source_contracts()
        native = {"name": "Employee", "fields": [
            {"fieldname": "education", "fieldtype": "Table", "options": "Employee Education"},
            {"fieldname": "external_work_history", "fieldtype": "Table", "options": "Employee External Work History"}]}
        targets = {"Employee Education": {"fields": [
            {"fieldname": "qualification", "fieldtype": "Data"},
            {"fieldname": "school_univ", "fieldtype": "Small Text"}]},
            "Employee External Work History": {"fields": [
                {"fieldname": "company_name", "fieldtype": "Data"},
                {"fieldname": "designation", "fieldtype": "Data"}]}}
        contract = employee_contract(source["Employee HRO"], native, source, targets)
        self.assertEqual(contract["mapping"]["education"], {"target": "education", "storage": "standard"})
        self.assertEqual(contract["mapping"]["previous_experience"]["target"], "external_work_history")
        self.assertEqual(contract["child_mappings"]["education"]["institution"], "school_univ")
        self.assertNotIn("SR Employee Education", contract["supporting_children"])
        self.assertNotIn("SR Employee Previous Experience", contract["supporting_children"])
        from sr_hrms.setup.native_employee_layout import compile_layout
        layout = compile_layout(source["Employee HRO"], contract)
        by_name = {field["fieldname"]: field for field in layout["fields"]}
        self.assertEqual(by_name["education"]["options"], "Employee Education")
        self.assertEqual(by_name["external_work_history"]["options"], "Employee External Work History")

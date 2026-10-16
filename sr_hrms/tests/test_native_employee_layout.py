import unittest
from pathlib import Path

from sr_hrms.setup.native_employee_layout import compile_layout, translate_condition
from sr_hrms.setup.standard_hrms_audit import schemas
from sr_hrms.setup.standard_ui_contract import employee_contract


class TestNativeEmployeeLayout(unittest.TestCase):
    def test_existing_form_preserves_order_tabs_and_required_conditions(self):
        from sr_hrms.tests.shared.contracts import source_contracts
        source_schemas = source_contracts()
        source = source_schemas["Employee HRO"]
        native = {"name": "Employee", "fields": [
            {"fieldname": "first_name", "fieldtype": "Data"},
            {"fieldname": "company", "fieldtype": "Link", "options": "Company"},
            {"fieldname": "date_of_joining", "fieldtype": "Date"},
        ]}
        contract = employee_contract(source, native, source_schemas, {})
        layout = compile_layout(source, contract)
        self.assertEqual(len(source["fields"]), len(layout["fields"]))
        self.assertEqual([f.get("label") for f in source["fields"] if f["fieldtype"] == "Tab Break"],
                         [f.get("label") for f in layout["fields"] if f["fieldtype"] == "Tab Break"])
        self.assertEqual(layout["field_order"], [layout["mapping"][key] for key in source["field_order"]])
        for field in layout["fields"]:
            if field.get("mandatory_depends_on"):
                self.assertEqual(field["mandatory_depends_on"], "eval:doc.custom_sr_status !== 'Pending Onboarding'")
            if field["fieldtype"] in {"Link", "Table"}:
                self.assertFalse(field["options"].endswith(" HRO"))
        passwords = [f for f in layout["fields"] if f["fieldtype"] == "Password"]
        self.assertTrue(passwords)
        self.assertTrue(all(f.get("permlevel") == 1 for f in passwords))

    def test_unsupported_expression_is_not_silently_rewritten(self):
        with self.assertRaises(ValueError):
            translate_condition("eval:some_function(doc.status)", {"status": "custom_sr_status"})
        with self.assertRaises(ValueError):
            translate_condition("missing", {"status": "custom_sr_status"})

    def test_incomplete_layout_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "every source field"):
            compile_layout({"fields": [{"fieldname": "name", "fieldtype": "Data"}],
                            "field_order": ["other"]}, {"mapping": {}, "custom_fields": []})

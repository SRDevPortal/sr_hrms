from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from sr_hrms.services import appointment_offer as offers


class OfferLabels(TestCase):
    def test_quote_and_annexure(self):
        def breakdown(_):
            lines = [dict(category="Earning", component=key, label=f"BH Annexure - {key} - Example Ltd", amount=value)
                     for key, value in [("Basic", 13500), ("HRA", 6750), ("Other Allowance", 6750)]]
            return dict(lines=lines, currency="INR", warnings=[],
                        totals=dict(recovery=0, additions=0, gross=27000, net=27000,
                                    ctc=27000, employer=0, deductions=0))

        import json
        doc = SimpleNamespace(company="Example Ltd", letter_kind="Appointment Letter",
                              get=lambda key: json.dumps({"offer_labels": {
                                  "Basic": "My base", "HRA": "Rent", "Other Allowance": "Other"}}))
        args = dict(structure="test", basis="Monthly", amount="27000",
                    pf="Not applicable", esi="No", ctc_split=1)
        with patch.object(offers, "assignment", return_value=None), \
             patch.object(offers, "structures", return_value=[SimpleNamespace(name="test")]), \
             patch.object(offers, "company", return_value="Example Ltd"), \
             patch.object(offers.frappe, "get_doc", return_value=doc), \
             patch.object(offers.salary_preview, "assignment_breakdown", breakdown), \
             patch.object(offers.frappe, "db", SimpleNamespace(get_value=lambda *a: "version")):
            original = offers.calculate("E", "2026-12-04", args)
            result = offers.calculate("E", "2026-12-04", dict(args, label_template="T"))
            salary = result["salary"]
            offers.checked("E", "2026-12-04", result["record"], salary)
        self.assertEqual(original["salary"]["totals"], salary["totals"])
        self.assertIn("BH Annexure", original["salary"]["rows"][0]["label"])
        self.assertEqual([r["label"] for r in salary["rows"]], ["My base", "Rent", "Other"])
        html = offers.appointment_salary.markup(salary, "QA")
        self.assertNotIn("Example Ltd", html)
        self.assertIn("162,000.00", html)
        self.assertEqual(html.count("81,000.00"), 2)

    def test_validation(self):
        rows = [dict(structure="S", component=k, label=k, group="Earning") for k in ("a", "b")]
        with patch.object(offers, "label_components", return_value=rows), patch.object(
                offers.frappe, "throw", side_effect=ValueError):
            self.assertEqual(offers.validate_labels({"a": "  Custom  ", "b": ""}), {"a": "Custom"})
            for bad in ({"a": "B"}, {"a": "same", "b": "Same"}, {"foreign": "name"},
                        {"a": "<script>"}, {"a": "x" * 101}, {"a": 1}, []):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    offers.validate_labels(bad)

    def test_no_template_keeps_original(self):
        lines = [dict(component="a", label="Original")]
        offers.apply_labels(lines, None)
        self.assertEqual(lines[0]["label"], "Original")

    def test_other_company_blocked(self):
        with patch.object(offers, "company", return_value="A"), patch.object(
                offers.frappe, "get_doc", return_value=SimpleNamespace(company="B")), patch.object(
                offers.frappe, "throw", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                offers.apply_labels([], "foreign")

    def test_non_admin_cannot_change_labels(self):
        doc = SimpleNamespace(get=lambda key: '{"offer_structure":"S"}', letter_kind="Appointment Letter")
        with patch.object(offers, "require_admin", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                offers.save_defaults(doc, {"offer_labels": {"a": "New"}})

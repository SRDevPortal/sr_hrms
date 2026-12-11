import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('preview_checks', Path(__file__).resolve().parents[1] / 'services/salary_preview_checks.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
warnings = module.preview_warnings


class PreviewChecksTests(unittest.TestCase):
    def test_incomplete_template_warns_without_rewriting_inputs_or_totals(self):
        a = dict(salary_basis='Monthly Gross', monthly_gross=20000, company='Existing Company')
        lines = [dict(category='Earning', amount=10000)]
        totals = dict(gross=10000, net=10000)
        before = copy.deepcopy((a, lines, totals))
        result = warnings(a, lines, totals)
        self.assertEqual(result[0]['code'], 'gross_mismatch')
        self.assertIn('20,000.00', result[0]['message'])
        self.assertIn('10,000.00', result[0]['message'])
        self.assertEqual((a, lines, totals), before)

    def test_full_split_is_not_flagged_for_either_existing_company(self):
        for company in ('Buopso', 'Bharat Homeopathy Private Limited'):
            self.assertEqual(warnings(dict(company=company, salary_basis='Monthly Gross', monthly_gross=20000),
                [dict(category='Earning', amount=x) for x in (10000,5000,5000)], dict(gross=20000)), [])

    def test_inactive_template_warns_without_activating_it(self):
        a = dict(salary_basis='Annual CTC', monthly_gross=18000)
        self.assertEqual(warnings(a, [], dict(gross=18000), False)[0]['code'], 'inactive_template')

    def test_unknown_earnings_do_not_produce_false_mismatch(self):
        self.assertEqual(warnings(dict(salary_basis='Monthly Gross', monthly_gross=20000),
            [dict(category='Earning', amount=None)], dict(gross=0)), [])

    def test_unknown_tds_does_not_hide_known_earnings_mismatch(self):
        self.assertEqual(warnings(dict(salary_basis='Monthly Gross', monthly_gross=20000),
            [dict(category='Earning', amount=10000),dict(category='Employee Deduction', amount=None)],
            dict(gross=10000))[0]['code'], 'gross_mismatch')

    def test_ctc_and_rounding_are_not_false_positives(self):
        self.assertEqual(warnings(dict(salary_basis='Annual CTC', monthly_gross=20000),
            [dict(category='Earning', amount=18000)], dict(gross=18000)), [])
        self.assertEqual(warnings(dict(salary_basis='Monthly Gross', monthly_gross=10000),
            [dict(category='Earning', amount=3333.33)]*3, dict(gross=9999.99)), [])


if __name__ == '__main__':
    unittest.main()

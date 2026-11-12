import calendar
import unittest
from datetime import date
from decimal import Decimal
from sr_hrms.services.policy_math import (month_shift, probation_credit, payable_ot,
                                         ed_allowance, lapse_amount, number)


class TestPolicyMath(unittest.TestCase):
    def test_calendar_transition_clamps_month_end(self):
        for year, expected in ((2024, 29), (2025, 28)):
            self.assertEqual(month_shift(date(year, 1, 31), 1), date(year, 2, expected))
        self.assertEqual(month_shift(date(2025, 11, 30), 3), date(2026, 2, 28))

    def test_full_month_rates_for_every_month_including_leap_year(self):
        for year in (2024, 2025, 2026):
            for month in range(1, 13):
                first = date(year, month, 1)
                last = date(year, month, calendar.monthrange(year, month)[1])
                with self.subTest(year=year, month=month):
                    self.assertEqual(probation_credit(first, last, None, '.5', '1.5'), Decimal('.50'))
                    self.assertEqual(probation_credit(first, last, first, '.5', '1.5'), Decimal('1.50'))

    def test_daily_transition_and_next_month(self):
        args = (date(2026, 4, 1), date(2026, 4, 30), date(2026, 4, 16), '.5', '1.5')
        self.assertEqual(probation_credit(*args), Decimal('1.00'))
        self.assertEqual(probation_credit(*args, transition_mode='Next Month'), Decimal('.50'))

    def test_partial_month_modes_and_zero_rate(self):
        args = (date(2026, 4, 16), date(2026, 4, 30), None, 1, 2)
        self.assertEqual(probation_credit(*args, partial='Skip'), 0)
        self.assertEqual(probation_credit(*args, partial='Prorate'), Decimal('.50'))
        self.assertEqual(probation_credit(*args, partial='Full Month'), 1)
        self.assertEqual(probation_credit(date(2026, 4, 1), date(2026, 4, 30), None, 0, 1.5), 0)

    def test_invalid_credit_ranges_and_rates(self):
        for start, end in [(date(2026, 1, 31), date(2026, 2, 1)), (date(2026, 1, 5), date(2026, 1, 4))]:
            with self.assertRaises(ValueError): probation_credit(start, end, None, 1, 2)
        with self.assertRaises(ValueError): probation_credit(date(2026, 1, 1), date(2026, 1, 31), None, -1, 2)

    def test_ot_threshold_cap_and_rounding_boundaries(self):
        for minutes in (0, 1, 14, 14.999):
            self.assertEqual(payable_ot(minutes, minimum=15), 0)
        self.assertEqual(payable_ot(15, minimum=15), Decimal('.25'))
        self.assertEqual(payable_ot(29, increment=15, rounding='Down'), Decimal('.25'))
        self.assertEqual(payable_ot(22.5, increment=15, rounding='Nearest'), Decimal('.5'))
        self.assertEqual(payable_ot(16, increment=15, rounding='Up'), Decimal('.5'))
        self.assertEqual(payable_ot(119, maximum=100, increment=60, rounding='Up'), Decimal(100)/60)

    def test_ot_invalid_and_nonfinite_inputs(self):
        for value in ('NaN', 'Infinity', '-Infinity'):
            with self.assertRaises(ValueError): number(value)
        for kwargs in ({'minutes': -1}, {'minutes': 1, 'increment': 0}, {'minutes': 1, 'rounding': 'Invalid'}):
            with self.assertRaises(ValueError): payable_ot(**kwargs)

    def test_ed_limits_pending_reservations_and_zero(self):
        self.assertTrue(ed_allowance(120, 0, 0, 1, 120, 120))
        self.assertFalse(ed_allowance(120, 1, 120, 1, 120, 120))
        self.assertFalse(ed_allowance(121, 0, 0, 2, 240, 120))
        self.assertFalse(ed_allowance(60, 1, 61, 2, 120, 120))
        self.assertTrue(ed_allowance(60, 1, 60, 2, 120, 120))
        self.assertFalse(ed_allowance(0, 0, 0, 1, 120, 120))

    def test_lapse_never_expires_more_than_available_or_credit(self):
        for balance in (0, .5, 1, 10):
            for credit in (0, .5, 1.5):
                for consumed in (0, .5, 2):
                    result = lapse_amount(balance, credit, consumed, 'Current Month Credit')
                    self.assertGreaterEqual(result, 0)
                    self.assertLessEqual(result, Decimal(str(balance)))
                    self.assertLessEqual(result, max(Decimal(str(credit))-Decimal(str(consumed)), 0))
        self.assertEqual(lapse_amount(10, 1, 0), 10)


if __name__ == '__main__':
    unittest.main()

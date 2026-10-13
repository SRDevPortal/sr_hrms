"""Portable tests: python -m unittest <this module>."""

import unittest
from datetime import datetime

from sr_hrms.setup.simulated_punches import build_batch


class TestSimulatedPunches(unittest.TestCase):
    def test_repeated_generation_preserves_ids_and_leading_zeroes(self):
        batch = build_batch("DEV-SIM-F22-01", "00042", "2026-09-01")
        self.assertEqual(batch, build_batch("DEV-SIM-F22-01", "00042", "2026-09-01"))
        self.assertEqual(batch["punches"][0]["biometric_user_id"], "00042")
        self.assertNotEqual(batch["punches"][0]["transaction_id"], batch["punches"][1]["transaction_id"])

    def test_overnight_out_is_next_day_eight_hours_later(self):
        punches = build_batch("DEV-SIM-F22-01", "1", "2026-09-01", "overnight")["punches"]
        start, end = [datetime.fromisoformat(row["timestamp"]) for row in punches]
        self.assertEqual((end - start).total_seconds(), 8 * 3600)
        self.assertEqual(end.date().isoformat(), "2026-09-02")

    def test_same_event_across_scenarios_has_same_identity(self):
        full = build_batch("DEV-SIM-F22-01", "1", "2026-09-01")
        half = build_batch("DEV-SIM-F22-01", "1", "2026-09-01", "half_day")
        self.assertEqual(full["punches"][0], half["punches"][0])
        self.assertNotEqual(full["sync_reference"], half["sync_reference"])

    def test_missing_out_does_not_invent_direction(self):
        batch = build_batch("DEV-SIM-F22-01", "1", "2026-09-01", "missing_out")
        self.assertEqual([row["log_type"] for row in batch["punches"]], ["IN"])

    def test_real_devices_invalid_ids_dates_and_scenarios_are_rejected(self):
        for args in (
            ("DEV-REAL-F22", "1", "2026-09-01"),
            ("DEV-SIM-F22-01", 42, "2026-09-01"),
            ("DEV-SIM-F22-01", " ", "2026-09-01"),
            ("DEV-SIM-F22-01", "1", "2026-02-30"),
            ("DEV-SIM-F22-01", "1", "2026-09-01", "unknown"),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                build_batch(*args)

"""Tests for the history transformations used by Recorder and Energy."""

import importlib.util
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import unittest

module_path = Path(__file__).parents[1] / "custom_components/meridian_usage/history.py"
spec = importlib.util.spec_from_file_location("meridian_history", module_path)
history = importlib.util.module_from_spec(spec)
spec.loader.exec_module(history)


class HistoryTests(unittest.TestCase):
    def test_electric_deduplicates_while_retaining_marked_estimate(self):
        samples = [
            {"DAILYTIMESTAMPFORMAT": "01/03/2025", "TOTALENERGY": "NaN"},
            {"DAILYTIMESTAMPFORMAT": "01/04/2025", "TOTALENERGY": "28"},
            {
                "DAILYTIMESTAMPFORMAT": "01/04/2025",
                "TOTALENERGY": "28",
                "ENDREADING": "1234",
                "EstimateAverage": "Type: Estimated",
            },
            {"DAILYTIMESTAMPFORMAT": "01/05/2025", "TOTALENERGY": "24"},
        ]
        points = history.statistics(history.electric_usage(samples), through=date(2025, 1, 5))
        self.assertEqual([p["sum"] for p in points], [0, 28, 52])
        self.assertEqual(points[1]["start"].isoformat(), "2025-01-04T23:00:00-05:00")

    def test_gas_initial_reading_does_not_create_a_fake_bill(self):
        samples = [("01/10/25", 0), ("02/10/25", "17"), ("02/10/2025", "17")]
        points = history.statistics(history.gas_usage(samples), through=date(2025, 2, 11))
        self.assertEqual([p["sum"] for p in points], [0, 17])

    def test_revised_portal_values_rebuild_later_statistics(self):
        start = date(2025, 2, 10)
        samples = {start: Decimal(12), start + timedelta(days=1): Decimal(18)}
        samples[start] = Decimal(10)
        points = history.statistics(samples, through=start + timedelta(days=1))
        self.assertEqual([p["sum"] for p in points], [0, 10, 28])

    def test_conflicting_gas_bills_are_rejected(self):
        with self.assertRaises(history.UsageDataError):
            history.gas_usage([("02/10/25", 17), ("02/10/25", 19)])

    def test_conflicting_daily_totals_are_rejected(self):
        with self.assertRaises(history.UsageDataError):
            history.electric_usage([
                {"DAILYTIMESTAMPFORMAT": "02/10/2025", "TOTALENERGY": "2"},
                {"DAILYTIMESTAMPFORMAT": "02/10/2025", "TOTALENERGY": "3"},
            ])


if __name__ == "__main__":
    unittest.main()

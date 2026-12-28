#!/usr/bin/env python3
"""Unit tests for the pure hung-run classifier in launchd-health-check.py."""
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "launchd-health-check.py"
SPEC = importlib.util.spec_from_file_location("launchd_health_hung_run", SCRIPT)
health = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(health)


class HungRunTest(unittest.TestCase):
    def test_idle_and_past_three_times_median_is_hung(self):
        self.assertTrue(health.is_run_hung(361, [60, 120, 180], 0))

    def test_idle_and_under_three_times_median_is_not_hung(self):
        self.assertFalse(health.is_run_hung(359, [60, 120, 180], 0))

    def test_busy_past_three_times_median_but_under_six_hours_is_not_hung(self):
        self.assertFalse(health.is_run_hung(361, [60, 120, 180], 1))

    def test_busy_and_past_six_hours_is_hung(self):
        self.assertTrue(health.is_run_hung(6 * 60 * 60 + 1, [60, 120, 180], 1))

    def test_empty_history_under_six_hours_is_not_hung(self):
        self.assertFalse(health.is_run_hung(361, [], 0))


if __name__ == "__main__":
    unittest.main()

"""ticket-count.py leaves held alerts out of the per-project count (ASK-7845).

No network and no live state: count() is pure, fed hand-built issues.
"""
import importlib.util
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tc = _load("ticket_count", "ticket-count.py")
triage = _load("linear_alert_triage_tc", "linear-alert-triage.py")
ALERT = "Filed automatically.\n\n<!-- kipi-alert-fingerprint: fp1 -->"


def issue(project, desc="work", labels=()):
    return {"description": desc, "project": {"name": project},
            "labels": {"nodes": [{"name": n} for n in labels]}}


class TestHeldAlertsAreLeftOut(unittest.TestCase):

    def test_held_alert_is_counted_apart(self):
        per, held = tc.count([
            issue("kipi-system"),
            issue("kipi-system", ALERT),                       # open, unheld alert
            issue("kipi-system", ALERT, ("triage:held",)),     # held: left out
            issue("chief", ALERT, ("triage:held",)),
            issue(None),
        ], triage)
        self.assertEqual(per["kipi-system"], 2)
        self.assertNotIn("chief", per)
        self.assertEqual(per["(no project)"], 1)
        self.assertEqual(held, 2)
        self.assertIn("left out: 2 held alert(s)", tc.render(per, held))

    def test_a_held_label_on_ordinary_work_is_still_counted(self):
        per, held = tc.count([issue("kipi-system", "work", ("triage:held",))], triage)
        self.assertEqual((per["kipi-system"], held), (1, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""A key the API refuses reads $0, says so, and a long pause reaches Sana (ASK-6870).

THE SCAR. 2026-12-06 to 2026-12-11 the fleet sat paused for five days while
`fleet_api_key.py status` printed "key 1: $40.77 left". The provider said the
opposite: a direct 1-token call on 2026-12-11 got HTTP 400
invalid_request_error "Your credit balance is too low". The ledger kept only
`api_error_status=400`, so nobody could tell which number was true, and the
pause alert said "Do: nothing". Alert triage, the dispatch worker and the DoR
drafter all idled behind it.

FIXTURES ONLY: the Base harness from test_fleet_api_credit (KIPI_TEST=1, fake
keys, a fake `claude`, every path in the case's tmpdir). The alert command is a
recorder script in the same tmpdir; nothing here can reach slack-notify.sh.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import stat
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_fleet_api_credit import (  # noqa: E402
    Base, DEAD_KEY, LIVE_KEY_1, NOW_DT, keymod, spend, write_facts, FACTS)

DAY_2 = str(int((NOW_DT + dt.timedelta(days=1, hours=1)).timestamp()))
DAY_3 = str(int((NOW_DT + dt.timedelta(days=2)).timestamp()))

RECORDER = r'''#!/bin/sh
printf '%s\n' "$1" >> "$ALERT_RECORD"
'''


class RefusalVisible(Base):
    """The live shape: key 1 refused at the provider, key 2 under the reserve."""

    def setUp(self):
        super().setUp()
        d = self.tmp.name
        facts = json.loads(json.dumps(FACTS))
        facts["reserve_usd"] = 20
        write_facts(self.facts, facts)
        # Key 2 is $11 above zero and so $9 UNDER the founder's $20 reserve:
        # usable by nobody, exactly as on 2026-12-11.
        spend.record(2, 189.0, actor="seed")
        self.alerts = os.path.join(d, "alerts.txt")
        rec = os.path.join(d, "alert.sh")
        with open(rec, "w") as fh:
            fh.write(RECORDER)
        os.chmod(rec, os.stat(rec).st_mode | stat.S_IEXEC)
        os.environ["KIPI_FLEET_ALERT_CMD"] = rec
        os.environ["ALERT_RECORD"] = self.alerts

    def sent(self):
        if not os.path.exists(self.alerts):
            return []
        with open(self.alerts) as fh:
            return [l for l in fh.read().splitlines() if l.strip()]

    def refusals(self):
        return [r for r in spend._read_rows(spend.events_path())
                if r.get("kind") == "refused"]

    # -- the refusal is recorded, as a class ---------------------------------
    def test_refused_key_reads_zero_and_status_says_refused(self):
        self.kill_key_1()
        os.environ["FAKE_CLAUDE_REFUSAL"] = "prose-rc0"
        self.assertEqual(self.run_exec(), keymod.EXIT_NO_KEY)

        st = keymod.status()
        self.assertEqual(st["per_key_usd"][1], 0.0,
                         "a key the API refused reads $0, not the ledger estimate")
        self.assertEqual(st["per_key_estimate_usd"][1], 100.0,
                         "the ledger estimate is still shown, as an estimate")
        line = spend.describe_key(st, 1)
        self.assertIn("REFUSED by the API on %s" % spend.budget_day(), line)
        self.assertIn("$100.00", line)

        rows = self.refusals()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["slot"], 1)
        self.assertEqual(rows[0]["http_status"], 400)
        self.assertEqual(rows[0]["pattern"], "credit balance is too low")
        # The class, never the body: the API's own sentence is not stored.
        self.assertNotIn("Anthropic API", json.dumps(rows[0]))

    def test_a_refusal_no_pattern_matches_marks_nothing(self):
        """NEGATIVE CONTROL. A 429 is not a spent credit: no event, no $0."""
        self.kill_key_1()
        os.environ["FAKE_CLAUDE_REFUSAL"] = "rate-limited-429"
        self.run_exec()
        self.assertEqual(self.refusals(), [])
        self.assertEqual(spend.credit_left(1), 100.0)
        self.assertFalse(keymod.read_state()["paused"])

    # -- the zero must not wedge the daily re-probe --------------------------
    def test_next_day_re_probe_still_runs_and_a_success_clears_the_zero(self):
        self.kill_key_1()
        self.run_exec()
        self.assertEqual(spend.credit_left(1), 0.0)

        os.environ["KIPI_FLEET_NOW"] = DAY_2
        os.environ["KIPI_FLEET_FAKE_KEY_1"] = LIVE_KEY_1
        os.environ.pop("FAKE_CLAUDE_DEAD_KEY")
        self.assertEqual(self.run_exec(), 0,
                         "a $0 reading must not stop the day's re-probe "
                         "(the top-up is invisible until a run tries)")
        self.assertGreater(spend.credit_left(1), 0.0)
        self.assertFalse(keymod.read_state()["paused"])

    # -- paused_since is when the pause BEGAN --------------------------------
    def test_a_daily_re_refusal_keeps_the_original_paused_since(self):
        self.kill_key_1()
        self.run_exec()
        first = keymod.read_state()["paused_since"]
        os.environ["KIPI_FLEET_NOW"] = DAY_2
        self.run_exec()
        state = keymod.read_state()
        self.assertTrue(state["paused"])
        self.assertEqual(state["paused_since"], first,
                         "re-stamping it daily hid a 5-day pause as a 0-day one")

    # -- one alert per long pause ---------------------------------------------
    def test_a_pause_older_than_24h_files_one_line(self):
        self.kill_key_1()
        self.run_exec()
        self.assertEqual(self.sent(), [], "a fresh pause is not an alert")

        os.environ["KIPI_FLEET_NOW"] = DAY_2
        self.run_exec()                       # re-probe refused, > 24h paused
        self.run_exec()                       # same day, refused by the door
        self.assertEqual(keymod._main(["probe"]), keymod.EXIT_NO_KEY)
        os.environ["KIPI_FLEET_NOW"] = DAY_3
        self.run_exec()
        sent = self.sent()
        self.assertEqual(len(sent), 1, "ONE line per pause, got %r" % sent)
        msg = sent[0]
        self.assertIn("key 1 $0.00 (refused by the API", msg)
        self.assertIn("key 2 $11.00 (ledger estimate, under the $20.00 reserve", msg)
        self.assertIn("top-up", msg)

    def test_a_reserve_floor_stop_older_than_24h_files_one_line(self):
        """PR #1101 review r1 minor 1: no refusal, every key under the reserve.
        `probe` says paused, state["paused"] is False; the line must still go."""
        spend.record(1, 85.0, actor="seed", ok=True)    # key 1 $15 of $100, under $20
        self.assertEqual(keymod._main(["probe"]), keymod.EXIT_NO_KEY)
        self.assertFalse(keymod.read_state().get("paused"))
        self.assertEqual(self.sent(), [], "a fresh floor stop is not an alert")
        os.environ["KIPI_FLEET_NOW"] = DAY_2
        self.assertEqual(self.run_exec(), keymod.EXIT_CREDIT_GONE)
        keymod._main(["probe"])
        os.environ["KIPI_FLEET_NOW"] = DAY_3
        keymod._main(["probe"])
        sent = self.sent()
        self.assertEqual(len(sent), 1, "ONE line per stop, got %r" % sent)
        self.assertIn("key 1 $15.00 (ledger estimate, under the $20.00 reserve",
                      sent[0])

    def test_no_alert_command_in_test_mode_runs_nothing(self):
        """A test without the override must never reach the real alert path."""
        os.environ.pop("KIPI_FLEET_ALERT_CMD")
        self.assertIsNone(keymod.alert_command())


if __name__ == "__main__":
    unittest.main()

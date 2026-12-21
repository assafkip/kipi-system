#!/usr/bin/env python3
"""ASK-7323: a filed ticket leaves with a DoR or a hold, and the drafter stays up.

RED FIRST. The three regressions this pins were live on 2026-12-17:
  * a spent fleet key stopped the DoR drafter instead of billing the plan;
  * a stale fleet-key pause hid an installed-but-unloaded com.kipi.* job;
  * alert-to-linear.py returned with a bare needs-triage ticket, waiting overnight.

FIXTURES ONLY: no real Keychain, launchctl, claude, or Linear call.
"""
from __future__ import annotations

import importlib.util
import plistlib
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _completed(rc=0, out="", err=""):
    return subprocess.CompletedProcess([], rc, out, err)


GOOD_DOR = """- **Outcome:** one bounded result.
- **Files:** q-system/.q-system/scripts/linear-dor-drafter.py
- **Check:** python3 -m pytest q-system/.q-system/tests/test_ask_7323_dor_inflow.py -q
- **Blast radius:** skeleton-only.
- **Not doing:** no unrelated work.

**Energy:** Quick Win · **Time Est:** 30 min"""


def test_fleet_door_falls_back_to_plan_only_when_credit_is_gone(monkeypatch):
    fd = _load("ask7323_fleet_door", "fleet_door.py")
    monkeypatch.setenv("KIPI_FLEET_API_KEYS", "1")
    plan_calls = []

    def fake_plan(cmd, actor, env, **kw):
        plan_calls.append((list(cmd), actor))
        return _completed(out="planned\n")

    monkeypatch.setattr(fd, "_plan", fake_plan)
    monkeypatch.setattr(fd, "_spawn", lambda *a, **k: _completed(
        5, err="fleet_api_key: every known key's cycle credit is spent; no run.\n"))
    monkeypatch.setattr(fd, "_say_refusal", lambda *a, **k: None)
    res = fd.run(["claude", "-p", "x"], actor="dor-drafter", plan_on_no_credit=True)
    assert res.stdout == "planned\n"
    assert plan_calls == [(["claude", "-p", "x"], "dor-drafter")]

    plan_calls.clear()
    monkeypatch.setattr(fd, "_spawn", lambda *a, **k: _completed(
        4, err="fleet_api_key: no key for slot 2; refusing to fall back to the plan\n"))
    fd.run(["claude", "-p", "x"], actor="dor-drafter", plan_on_no_credit=True)
    assert plan_calls == [], "a missing key/configuration fault must not bill the plan"


def test_drafter_asks_the_door_for_the_credit_fallback(monkeypatch):
    dor = _load("ask7323_dor", "linear-dor-drafter.py")
    seen = []

    def fake_run(cmd, actor, **kw):
        seen.append((actor, kw))
        return _completed(out=GOOD_DOR)

    monkeypatch.setattr(dor, "claude_binary", lambda: "/bin/true")
    monkeypatch.setattr(dor.fleet_door, "run", fake_run)
    body, reason = dor.draft_one(
        {"identifier": "ASK-1", "title": "t", "description": "", "project": {"name": "kipi-system"}},
        5)
    assert body and not reason
    assert seen and seen[0][0] == dor.DOOR_ACTOR
    assert seen[0][1].get("plan_on_no_credit") is True


def test_launchd_health_reports_an_installed_unloaded_kipi_plist(tmp_path, monkeypatch):
    lh = _load("ask7323_launchd_health", "launchd-health-check.py")
    label = "com.kipi.linear-dor"
    (tmp_path / f"{label}.plist").write_bytes(plistlib.dumps({
        "Label": label, "ProgramArguments": ["/bin/true"]}))
    monkeypatch.setattr(lh, "LAUNCH_AGENTS", tmp_path)
    monkeypatch.setattr(lh, "load_stopped_labels", lambda: set())
    monkeypatch.setattr(lh, "load_watched_prefixes", lambda: ("com.kipi.",))
    monkeypatch.setattr(lh, "load_ignored_prefixes", lambda: ())
    monkeypatch.setattr(lh, "job_status", lambda _label: ("not_loaded", None))
    assert (label, "not_loaded", "installed but not running") in lh.discover_problems()


def test_a_stale_fleet_key_pause_on_a_plan_plist_is_dark(tmp_path, monkeypatch):
    lh = _load("ask7323_launchd_health_pause", "launchd-health-check.py")
    label = "com.kipi.linear-dor"
    plist = tmp_path / f"{label}.plist"
    plist.write_bytes(plistlib.dumps({
        "Label": label,
        "ProgramArguments": ["/bin/true"],
        "EnvironmentVariables": {"KIPI_FLEET_API_KEYS": "0"},
    }))
    monkeypatch.setattr(lh, "job_status", lambda _label: ("not_loaded", None))
    reasons = {label: "paused for credit: every useful run needs the fleet API key"}
    got = lh.status_problem(label, {label}, reasons=reasons, plist=plist)
    assert got[1] == "not_loaded"
    assert "bills the plan" in got[2] and "enable and bootstrap" in got[2]


def test_filing_calls_immediate_triage_before_returning(monkeypatch, tmp_path):
    atl = _load("ask7323_alert_filing", "alert-to-linear.py")
    calls = []

    class FakeLinear:
        def linear_api_key(self):
            return "fake"

        def graphql(self, query, variables):
            if "teams(filter" in query:
                return {"teams": {"nodes": [{"id": "team-1", "key": "ASK"}]}}
            if "labels(first" in query:
                return {"team": {"labels": {"nodes": [
                    {"id": "lab-owner", "name": "owner:sana"},
                    {"id": "lab-triage", "name": "needs-triage"},
                ]}}}
            if "projects(first" in query:
                return {"team": {"projects": {"nodes": [
                    {"id": "proj-1", "name": "kipi-system", "description": ""}]}}}
            if "issueCreate" in query:
                return {"issueCreate": {"success": True, "issue": {
                    "id": "iss-1", "identifier": "ASK-101",
                    "url": "https://linear.app/x"}}}
            raise AssertionError(f"unexpected query: {query[:80]}")

    def fake_triage(ln, identifier):
        calls.append(identifier)
        return True, f"{identifier}: HELD"

    monkeypatch.setattr(atl, "_load_linear", lambda: FakeLinear())
    monkeypatch.setattr(atl, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(atl, "_triage_at_filing", fake_triage)
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "queue.jsonl"))
    code, line = atl.file_alert("[kipi-system] auto-commit left 1 file(s) uncommitted", now=1000.0)
    assert code == atl.EXIT_OK
    assert calls == ["ASK-101"]
    assert "HELD" in line


def test_immediate_triage_holds_when_the_model_gives_no_verdict(monkeypatch):
    atl = _load("ask7323_alert_triage_wiring", "alert-to-linear.py")
    issue = {"id": "iss-1", "identifier": "ASK-9", "description": "alert",
             "labels": {"nodes": [{"id": "lab-owner", "name": "owner:sana"}]}}
    seen = []

    class FakeTriage:
        @staticmethod
        def is_alert_ticket(desc):
            return True

        @staticmethod
        def reread(ln, identifier):
            return issue

        @staticmethod
        def decide(issue, timeout=None, probe_budget=None):
            return None

        @staticmethod
        def do_hold(ln, issue, reason, apply):
            seen.append((issue["identifier"], reason, apply))
            return (True, f"{issue['identifier']}: HELD")

    monkeypatch.setattr(atl, "_load_triage", lambda: FakeTriage)
    wrote, line = atl._triage_at_filing(object(), "ASK-9")
    assert (wrote, line) == (True, "ASK-9: HELD")
    assert seen and seen[0][0] == "ASK-9" and seen[0][2] is True
    assert "no" in seen[0][1].lower() or "not" in seen[0][1].lower()


def test_a_refused_promotion_is_held_not_left_bare(monkeypatch):
    atl = _load("ask7323_alert_promotion_refused", "alert-to-linear.py")
    issue = {"id": "iss-1", "identifier": "ASK-9", "description": "alert"}
    seen = []

    class FakeTriage:
        @staticmethod
        def is_alert_ticket(desc):
            return True

        @staticmethod
        def reread(ln, identifier):
            return issue

        @staticmethod
        def decide(issue, timeout=None, probe_budget=None):
            return ("PROMOTE", "a draft")

        @staticmethod
        def do_promote(ln, issue, dor, why, apply):
            return (False, f"{issue['identifier']}: SKIPPED (no project)")

        @staticmethod
        def do_hold(ln, issue, reason, apply):
            seen.append((issue["identifier"], reason))
            return (True, f"{issue['identifier']}: HELD")

    monkeypatch.setattr(atl, "_load_triage", lambda: FakeTriage)
    wrote, line = atl._triage_at_filing(object(), "ASK-9")
    assert (wrote, line) == (True, "ASK-9: HELD")
    assert seen and "did not write" in seen[0][1] and "no project" in seen[0][1]


def test_a_raising_promotion_is_held_not_left_bare(monkeypatch):
    atl = _load("ask7323_alert_promotion_raised", "alert-to-linear.py")
    issue = {"id": "iss-1", "identifier": "ASK-9", "description": "alert"}
    seen = []

    class FakeTriage:
        @staticmethod
        def is_alert_ticket(desc):
            return True

        @staticmethod
        def reread(ln, identifier):
            return issue

        @staticmethod
        def decide(issue, timeout=None, probe_budget=None):
            return ("PROMOTE", "a draft")

        @staticmethod
        def do_promote(ln, issue, dor, why, apply):
            raise RuntimeError("Linear 500")

        @staticmethod
        def do_hold(ln, issue, reason, apply):
            seen.append((issue["identifier"], reason))
            return (True, f"{issue['identifier']}: HELD")

    monkeypatch.setattr(atl, "_load_triage", lambda: FakeTriage)
    wrote, line = atl._triage_at_filing(object(), "ASK-9")
    assert (wrote, line) == (True, "ASK-9: HELD")
    assert seen and "did not write" in seen[0][1]
    assert "RuntimeError: Linear 500" in seen[0][1]


def test_filing_model_call_fits_inside_the_callers_clock(monkeypatch):
    atl = _load("ask7323_alert_filing_budget", "alert-to-linear.py")
    seen = {}

    class FakeTriage:
        @staticmethod
        def is_alert_ticket(desc):
            return True

        @staticmethod
        def reread(ln, identifier):
            return {"id": "iss-1", "identifier": "ASK-9", "description": "alert"}

        @staticmethod
        def decide(issue, timeout=None, probe_budget=None):
            seen["timeout"] = timeout
            seen["probe_budget"] = probe_budget
            return ("HOLD", "not executable as written")

        @staticmethod
        def do_hold(ln, issue, reason, apply):
            return (True, f"{issue['identifier']}: HELD")

    monkeypatch.setattr(atl, "_load_triage", lambda: FakeTriage)
    wrote, _line = atl._triage_at_filing(object(), "ASK-9")
    assert wrote is True
    assert seen["timeout"] is not None and 0 < seen["timeout"] <= 15
    assert seen["probe_budget"] is not None and 0 < seen["probe_budget"] <= 5


def test_a_no_verdict_hold_carries_the_retry_marker(monkeypatch):
    atl = _load("ask7323_alert_retry_marker", "alert-to-linear.py")
    marker = "<!-- kipi-alert-hold-retry -->"
    seen = {}

    class FakeTriage:
        @staticmethod
        def is_alert_ticket(desc):
            return True

        @staticmethod
        def reread(ln, identifier):
            return {"id": "iss-1", "identifier": "ASK-9", "description": "alert"}

        @staticmethod
        def decide(issue, timeout=None, probe_budget=None):
            return None

        @staticmethod
        def do_hold(ln, issue, reason, apply):
            seen["reason"] = reason
            return (True, f"{issue['identifier']}: HELD")

    monkeypatch.setattr(atl, "_load_triage", lambda: FakeTriage)
    wrote, _line = atl._triage_at_filing(object(), "ASK-9")
    assert wrote is True
    assert marker in seen["reason"]


def test_a_no_verdict_hold_reenters_without_waiting_for_an_event():
    triage = _load("ask7323_alert_retry_reentry", "linear-alert-triage.py")
    marker = "<!-- kipi-alert-hold-retry -->"
    body = (f"{triage.HOLD_MARKER}\nTriage decision by "
            f"linear-alert-triage.py (nightly lane): not executable as written."
            f"\n\nNo verdict was produced. {marker}\n"
            f"{triage.hold_basis('alert')}")
    events = triage.hold_events(
        {"description": "alert"}, [(1000.0, body)], None)
    assert events and "no verdict" in events[0]

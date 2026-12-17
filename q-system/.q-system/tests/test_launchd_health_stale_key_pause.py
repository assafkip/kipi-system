#!/usr/bin/env python3
"""ASK-7323: a pause whose reason is gone is a dark job, not a deliberate one.

THE SCAR. com.kipi.linear-dor, the only writer of Definitions of Ready, was paused
on 2026-12-14 in ~/.config/kipi/launchd-paused.txt: "every useful run needs the
fleet API key, paused for credit". On 2026-12-15 its plist moved to the plan
(KIPI_FLEET_API_KEYS=0, RULE-2026-12-15, ASK-7120), so the reason was gone the
next day. launchd-health still read the line as "paused on purpose", which it never
files, and no ticket without a Definition of Ready reached the worker for 3 days.

RED FIRST: on main status_problem returns ("…", "paused", …) for the stale pause.

NEVER A LIVE PATH: launchctl is a fake, the pause ledger and the plist are tmp files.
"""
from __future__ import annotations

import importlib.util
import pathlib
import plistlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


lh = _load("launchd_health_stale_pause_under_test", SCRIPTS / "launchd-health-check.py")
LABEL = "com.kipi.linear-dor"
KEY_REASON = ("paused 2026-12-14 by Sana (ASK-592): every useful run needs the fleet API key, "
              "paused for credit until about 2027-01-11 (ASK-6687)")
FOUNDER_REASON = 'paused 2026-12-14 by Sana: founder 2026-12-14: "no Alice Jobs are needed"'


def plist(tmp_path, env=None):
    p = tmp_path / f"{LABEL}.plist"
    body = {"Label": LABEL, "ProgramArguments": ["/bin/true"]}
    if env is not None:
        body["EnvironmentVariables"] = env
    p.write_bytes(plistlib.dumps(body))
    return p


def unloaded(monkeypatch):
    monkeypatch.setattr(lh, "job_status", lambda label: ("not_loaded", None))


def test_a_key_pause_on_a_plan_billed_plist_is_reported_dark(tmp_path, monkeypatch):
    unloaded(monkeypatch)
    got = lh.status_problem(LABEL, {LABEL}, reasons={LABEL: KEY_REASON},
                            plist=plist(tmp_path, {"KIPI_FLEET_API_KEYS": "0"}))
    assert got[1] == "not_loaded"
    assert "bills the plan" in got[2] and "launchctl bootstrap" in got[2] and LABEL in got[2]


def test_a_key_pause_on_a_key_billed_plist_stays_paused(tmp_path, monkeypatch):
    # Negative control: the reason still holds, so it is still deliberate.
    unloaded(monkeypatch)
    for env in (None, {"KIPI_FLEET_API_KEYS": "1"}):
        got = lh.status_problem(LABEL, {LABEL}, reasons={LABEL: KEY_REASON}, plist=plist(tmp_path, env))
        assert got[1] == "paused"


def test_a_founder_pause_stays_paused_whatever_the_plist_bills(tmp_path, monkeypatch):
    unloaded(monkeypatch)
    got = lh.status_problem(LABEL, {LABEL}, reasons={LABEL: FOUNDER_REASON},
                            plist=plist(tmp_path, {"KIPI_FLEET_API_KEYS": "0"}))
    assert got[1] == "paused"


def test_a_founder_pause_that_also_names_the_key_stays_paused(tmp_path, monkeypatch):
    """The live com.kipi.openloops-heartbeat line: the founder closed it as not needed,
    and the line ALSO says its sweeps halted at the fleet key door. His ruling wins."""
    unloaded(monkeypatch)
    why = ('paused 2026-12-14 by Sana: founder closed the ticket 2026-12-14: not needed; ASK-914. '
           '59 of 60 sweeps since 2026-11-15 halted at the fleet key door (ASK-6687)')
    got = lh.status_problem(LABEL, {LABEL}, reasons={LABEL: why},
                            plist=plist(tmp_path, {"KIPI_FLEET_API_KEYS": "0"}))
    assert got[1] == "paused"


def test_an_unpaused_unloaded_job_is_dark(monkeypatch):
    # The base case the ticket names: installed, not loaded, no pause line.
    unloaded(monkeypatch)
    assert lh.status_problem(LABEL, set())[1] == "not_loaded"


def test_pause_reasons_are_read_from_the_ledger(tmp_path, monkeypatch):
    ledger = tmp_path / "launchd-paused.txt"
    ledger.write_text(f"{LABEL}  # {KEY_REASON}\ncom.kipi.other\n# a comment line\n")
    monkeypatch.setattr(lh, "PAUSED_LABEL_FILES", (ledger,))
    assert lh.load_pause_reasons() == {LABEL: KEY_REASON, "com.kipi.other": ""}


def test_the_drafter_plist_bills_the_plan():
    """DoD 2: the drafter runs on the plan when the key has no credit. fleet_door.run
    bills the plan whenever KIPI_FLEET_API_KEYS=0 (test_fleet_door.py
    TestOffSwitchIsLoud), so the drafter's own wiring is this env line."""
    tpl = plistlib.loads((SCRIPTS / "com.kipi.linear-dor.plist").read_bytes())
    assert (tpl.get("EnvironmentVariables") or {}).get("KIPI_FLEET_API_KEYS") == "0"
    assert lh.plist_bills_plan(SCRIPTS / "com.kipi.linear-dor.plist")

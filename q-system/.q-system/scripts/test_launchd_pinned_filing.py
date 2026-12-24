#!/usr/bin/env python3
"""ASK-7124 review regressions for the pinned-never-installed watchdog mode.

Two failure modes, both through the consumer that matters:

1. the kind reached `discover_problems()` but not Linear, because it was absent
   from LINEAR_DETECTOR_BY_KIND -- `file_linear_findings()` reported zero owed;
2. a pinned label deliberately paused before installation alerted forever,
   because the missing-install loop ignored the pause ledger.

Run: python3 -m pytest q-system/.q-system/scripts/test_launchd_pinned_filing.py -q
"""
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABEL = "com.kipi.pinned-never-installed"
DETAIL = ("job-checkouts.json pins it and no plist is installed; "
          "run install-plist.sh --pinned")


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


health = _load("launchd_health_pinned_filing", "launchd-health-check.py")
fleet = _load("fleet_health_pinned_filing", "fleet-health-daily.py")


class _RecordingFiler:
    """fleet-health's real renderer/key, with the network filer recorded."""

    finding_key = staticmethod(fleet.finding_key)
    launchd_finding = staticmethod(fleet.launchd_finding)

    def __init__(self):
        self.calls = []

    def file_findings(self, findings, apply, filer=None):
        self.calls.append({"findings": findings, "apply": apply, "filer": filer})
        return {"created": len(findings), "existing": 0, "skipped_no_key": 0,
                "updated": 0, "reopened": 0, "relisted": 0, "errors": 0}


def test_pinned_never_installed_files_under_the_dedicated_detector():
    """Not `launchd-dark`: fleet-health already files this same missing job as
    `launchd-never-installed`. A second detector id for one state is a second
    permanent Linear issue, and the dark body says a plist exists when it does
    not. The filing entry point must hand the real filer one finding, keyed on
    fleet-health's existing never-installed key, with the install action."""
    filer = _RecordingFiler()
    saved = health._FLEET_HEALTH
    health._FLEET_HEALTH = filer
    try:
        outcome = health.file_linear_findings(
            [(LABEL, "pinned_never_installed", DETAIL)], apply=False)
        line = health.linear_report_line(outcome, True)
    finally:
        health._FLEET_HEALTH = saved

    assert outcome["owed"] == 1
    assert line == "[dry] linear: would-file=1 already-tracked=0 unfiled=0"
    assert len(filer.calls) == 1
    call = filer.calls[0]
    assert call["apply"] is False
    assert call["filer"] == "launchd-health-check.py"
    finding = call["findings"][0]
    assert finding["detector"] == "launchd-never-installed"
    assert finding["key"] == fleet.finding_key("launchd-never-installed", LABEL)
    assert finding["key"] != fleet.finding_key("launchd-dark", LABEL)
    assert finding["title"] == (
        f"committed launchd template was never installed: {LABEL}")
    assert f"install-plist.sh {LABEL}" in finding["body"]


def test_never_installed_uses_one_shared_renderer(tmp_path):
    """The watchdog and fleet-health must render the same key identically, or
    every alternating run rewrites the issue. `launchd_finding()` delegates to
    the same `never_installed_finding()` the directory walk uses."""
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / f"{LABEL}.plist").write_text("<plist/>")
    agents = tmp_path / "agents"
    agents.mkdir()
    found = fleet.never_installed_findings(
        template_dir=templates, launch_agents=agents,
        paused_labels=["com.kipi.some-other-paused-job"])
    assert found == [fleet.launchd_finding("launchd-never-installed", LABEL)]


def test_a_deliberately_paused_pinned_job_is_not_a_missing_install_alert(tmp_path):
    """The reviewer's fake machine: a pinned job with no plist, paused on
    purpose, still came back as pinned_never_installed and was due again 12h
    later. The paused row stays visible, but problems_to_ping() and the Linear
    mapping both ignore it, exactly like an installed-but-paused job."""
    agents = tmp_path / "LaunchAgents"
    agents.mkdir()
    ledger = tmp_path / "paused.txt"
    ledger.write_text(LABEL + "\n")
    table = tmp_path / "job-checkouts.json"
    table.write_text(json.dumps({"pinned": [LABEL]}))

    saved = health.isolate_machine_inputs(tmp_path)
    filer = _RecordingFiler()
    saved_fleet = health._FLEET_HEALTH
    health._FLEET_HEALTH = filer
    try:
        health.LAUNCH_AGENTS = agents
        health.PAUSED_LABEL_FILES = (ledger,)
        health.JOB_CHECKOUTS_FILE = table
        paused_problems = health.discover_problems()
        due = health.problems_to_ping(
            paused_problems,
            {LABEL: {"kind": "pinned_never_installed", "pinged_at": 0}},
            12 * 3600)
        paused_outcome = health.file_linear_findings(
            paused_problems, apply=False)
        ledger.write_text("")
        unpaused_problems = health.discover_problems()
    finally:
        health._FLEET_HEALTH = saved_fleet
        for name, value in saved.items():
            setattr(health, name, value)

    assert paused_problems == [(LABEL, "paused", "paused on purpose")]
    assert due == []
    assert paused_outcome["owed"] == 0
    assert filer.calls == []
    assert unpaused_problems == [(LABEL, "pinned_never_installed", DETAIL)]
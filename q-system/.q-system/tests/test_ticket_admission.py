#!/usr/bin/env python3
"""A report with nothing to fix is not a ticket, on every create path (ASK-2551).

Founder, 2026-12-15: "Are you still opening tickets that report fails and are
not actionable?" Measured yes: 34 tickets in 24 hours. The consumer gate
(RULE-2026-12-13-CONSUMER) judged only the producer's ROW, so any message from
alert-to-linear.py passed. Founder, same day: "Fix this across all ticket
creation paths" and "this can't be only enforced in prose. Must be code".

The red texts are the real titles of ASK-7098, ASK-7091, ASK-7092 and ASK-7105
(machine paths scrubbed). On origin/main before this change, every red test
below files a ticket (fake.created == 1) or the verdict is ok.

The launchd half: ASK-1687 was reopened by a declared verdict exit, and
ASK-2551 stayed open after its job's last exit returned to 0.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
QS = os.path.join(HERE, "..")
SCRIPTS = os.path.join(QS, "scripts")
REG = os.path.join(QS, "ticket-producers.json")
REPO = os.path.abspath(os.path.join(QS, "..", ".."))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


gate = _load("exec_ticket_gate_adm", os.path.join(SCRIPTS, "exec_ticket_gate.py"))
a2l = _load("alert_to_linear_adm", os.path.join(SCRIPTS, "alert-to-linear.py"))
fhd = _load("fleet_health_daily_adm", os.path.join(SCRIPTS, "fleet-health-daily.py"))
wd = _load("launchd_health_check_adm", os.path.join(SCRIPTS, "launchd-health-check.py"))
FakeLinear = _load("t_a2l_adm", os.path.join(HERE, "test_alert_to_linear.py")).FakeLinear
A2L = os.path.join(SCRIPTS, "alert-to-linear.py")

# Real titles, 2026-12-14/15. Each is a report: nothing for a consumer to change.
INFO_ONLY = {
    "on-track": "[ask-content-engine-b61b56e0] 8 project update(s) posted. Everything on track.",
    "recovered": ("chief-bot:chief.machine:1635a2fe: machine-health: Mac ok (was warn): 11.1 GB "
                  "free, 4.5 GB swap, pressure 1, 3 Claude sessions"),
    "advisory-only": ("[ask-content-engine-e471a785] kb reconcile: 3 advisory findings in client "
                      "profiles since 2026-12-15T03:20:23.214800+00:00 (an accepted price the "
                      "registry lacks, an address not on the record, or an unfilled template line). "
                      "Read-only: python3 -m pipeline.kb_reconcile --report."),
    "self-paced": ("[unknown-project] kipi usage-pacer: account at 80%, at or past the weekly cap "
                   "70%; resumes after the weekly reset"),
}
# Real failures from the same window. Each filed until 2026-12-23; since
# RULE-2026-12-23-ALERTLOG each is a log row, and its job's standing ticket carries it.
FAILURES = {
    # ASK-7101 ("Daily podcast failed: Resend send failed", Canceled) left this list on
    # 2026-12-21: it names nothing a builder changes, so RULE-2026-12-21-NOUNBUILDABLE
    # refuses it (test_no_unbuildable_tickets.py).
    "ASK-7102": ("[ask-content-engine-b03c80fc] ftc-feed DEGRADED (Apify read the FTC feed and got "
                 "nothing usable; last good snapshot kept). The cause is the last lines of "
                 "<home>/.local/state/kipi/consulting/logs/ask-ftc-feed.err"),
    "ASK-7075": ("[example_instance] huntkit sync BLOCKED: manifest names missing source file: "
                 "<home>/projects/consulting/projects/example_instance/.claude/rules/q-investigation.md"),
}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    f = FakeLinear()
    monkeypatch.setattr(a2l, "_load_linear", lambda: f)
    return f


# --- red/green on the alert path, real texts ----------------------------------

@pytest.mark.parametrize("shape", sorted(INFO_ONLY))
def test_red_an_info_only_alert_files_no_ticket(shape, fake, tmp_path):
    code, line = a2l.file_alert(INFO_ONLY[shape], now=1000.0)
    assert fake.created == 0, f"{shape}: an info-only report opened a ticket"
    assert code == a2l.EXIT_OK and "refused (not a failure" in line
    log = (tmp_path / "noise.log").read_text()
    assert "[not-a-failure]" in log and shape in log, "refusal must be logged, never dropped"


@pytest.mark.parametrize("ident", sorted(FAILURES))
def test_a_real_failure_is_not_called_a_report(ident, fake, tmp_path):
    code, line = a2l.file_alert(FAILURES[ident], now=1000.0)
    assert code == a2l.EXIT_OK and fake.created == 0, line
    log = (tmp_path / "noise.log").read_text()
    assert "[alert]" in log and "[not-a-failure]" not in log, log


def test_the_refusal_reaches_spillover_linear_check_as_terminal():
    chk = _load("spillover_linear_check_adm", os.path.join(SCRIPTS, "spillover-linear-check.py"))
    link = chk.parse_filer_output(0, "refused (not a failure, RULE-2026-12-13-CONSUMER), logged", "")
    assert link["state"] == chk.NO_CONSUMER


# --- the structured field wins over the text ----------------------------------

def test_a_declared_status_ok_is_refused_even_on_the_hand_filed_door():
    v = gate.consumer_verdict("Nightly sync", "Status: ok\nConsumer: sana\nAction: rewrites the "
                              "sync job to batch its writes", gate.HOOK_CALLER)
    assert not v["ok"] and v["reasons"][0].startswith("not a failure")


def test_a_declared_status_failure_admits_a_title_that_looks_like_a_recovery():
    # The admission half alone; the alert decision after it is tested elsewhere.
    # Not the full ASK-7091 title: its "11.1 GB free" is the disk-low route, a
    # separate no-consumer ruling this test is not about.
    v = gate.consumer_verdict("machine-health: Mac ok (was warn): pressure 1",
                              "Status: failure\nswap is still climbing", A2L)
    assert v["route"] == "alert-log", v["reasons"]


def test_a_hand_filed_work_ticket_that_says_recovered_is_not_judged_by_text():
    v = gate.consumer_verdict("Alert path files recovered jobs", "Consumer: sana\nAction: changes "
                              "alert-to-linear.py to refuse recovery reports", gate.HOOK_CALLER)
    assert v["ok"], v["reasons"]


# --- contract: every create path in the registry reaches the check -------------

def _rows():
    return json.load(open(REG))["producers"]


def test_every_row_declares_its_admission_kind():
    bad = [r["id"] for r in _rows() if r.get("admission") not in ("report", "work")]
    assert not bad, f"rows with no admission: report|work: {bad}"


def test_every_local_create_path_calls_the_gate():
    """Static half: the file runs ensure() or consumer_verdict() at its create."""
    for r in _rows():
        for cp in r.get("create_paths") or []:
            if ":" in cp:
                continue
            src = open(os.path.join(REPO, cp), encoding="utf-8").read()
            assert re.search(r"\.(?:ensure|consumer_verdict)\(|\bno_consumer\(", src), \
                f"{cp} ({r['id']}) creates tickets without exec_ticket_gate"


@pytest.mark.parametrize("row", [r["id"] for r in json.load(open(REG))["producers"]])
def test_every_create_path_refuses_a_declared_ok_report(row):
    """Dynamic half: the per-message check runs for every caller the registry names.
    External rows (chief:, cloud:) are judged here too: chief/linear.py create_issue
    calls ensure() with caller chief:chief/linear.py (ASK-2335), so this is its contract."""
    r = next(x for x in _rows() if x["id"] == row)
    for cp in r["create_paths"]:
        caller = cp if ":" in cp else os.path.join(REPO, cp)
        v = gate.consumer_verdict(INFO_ONLY["on-track"], "Status: ok", caller)
        assert not v["ok"], f"{row} via {cp} admitted a declared ok report"
        if r["admission"] == "report":
            v = gate.consumer_verdict(INFO_ONLY["on-track"], "", caller)
            assert not v["ok"], f"{row} via {cp} admitted an on-track report"


def test_ensure_raises_for_an_info_only_report():
    with pytest.raises(gate.NoConsumerRefused):
        gate.ensure(INFO_ONLY["on-track"], "Filed automatically by the fleet alert path.",
                    defect=True, caller=A2L)


def test_the_save_issue_hook_denies_a_drained_info_only_alert(capsys):
    body = ("Filed automatically by the fleet alert path.\n\n```\n" + INFO_ONLY["recovered"]
            + "\n```\n\nConsumer: q-system/.q-system/scripts/linear-alert-triage.py\n"
            "Action: promotes it to linear-worker.sh, which fixes the code path the alert names")
    stdin = io.StringIO(json.dumps({"tool_name": "mcp__linear__save_issue",
                                    "tool_input": {"title": INFO_ONLY["recovered"][:100],
                                                   "description": body}}))
    gate.hook(stdin)
    out = capsys.readouterr().out
    assert '"deny"' in out and "not a failure" in out


# --- launchd: a verdict exit is not a failure ----------------------------------

VERDICTS = {"io.askconsulting.ask-sameness": {1: "the sameness gate's content verdict"}}


def test_the_shipped_map_declares_ask_sameness_exit_1():
    assert wd.verdict_reason("io.askconsulting.ask-sameness", 1)
    assert not wd.verdict_reason("io.askconsulting.ask-sameness", 2)
    assert not wd.verdict_reason("io.askconsulting.ask-problem-bank", 2)


def test_red_a_verdict_exit_is_not_a_launchd_problem(monkeypatch):
    monkeypatch.setattr(wd, "job_status", lambda label: ("failing", 1))
    monkeypatch.setattr(wd, "load_verdict_exits", lambda path=None: VERDICTS)
    assert wd.status_problem("io.askconsulting.ask-sameness", set()) is None
    assert wd.status_problem("io.askconsulting.ask-other", set()) == \
        ("io.askconsulting.ask-other", "failing", "exit 1")


# --- launchd: a ticket closes itself when the job's last exit returns to 0 ------

class FakeLs:
    TEAM_STATES_QUERY = "states"
    COMMENT_CREATE = "comment"
    ISSUE_UPDATE = "update"

    def __init__(self, tracked):
        self.tracked, self.calls = tracked, []

    def fetch_remote_state(self, team, project):
        return "team-1", {"id": "p"}, self.tracked

    def read_ledger(self):
        return {}

    def fetch_issue(self, linear_id):
        return {}

    def graphql(self, q, v):
        self.calls.append(q)
        if q == "states":
            return {"team": {"states": {"nodes": [{"id": "s-done", "type": "completed", "position": 1},
                                                  {"id": "s-todo", "type": "unstarted", "position": 0}]}}}
        if q == "update":
            assert v["input"] == {"stateId": "s-done"}
            return {"issueUpdate": {"success": True}}
        return {"commentCreate": {"success": True}}


def _open(label, state="unstarted"):
    return {fhd.finding_key("launchd-failing", label): {
        "linear_id": "id-" + label, "identifier": "ASK-1", "state_type": state, "team_id": "team-1"}}


def test_red_a_recovered_job_closes_its_own_ticket():
    ls = FakeLs(_open("io.askconsulting.ask-problem-bank"))
    out = fhd.close_recovered_launchd(True, linear=ls, verdicts={},
                                      statuses={"io.askconsulting.ask-problem-bank": "0"},
                                      ran_clean=lambda _l: True)
    assert out == {"closed": 1, "errors": 0} and "update" in ls.calls and "comment" in ls.calls


def test_a_verdict_exit_closes_its_ticket_and_a_real_failure_does_not():
    tracked = {**_open("io.askconsulting.ask-sameness"), **_open("io.askconsulting.ask-ftc-feed")}
    ls = FakeLs(tracked)
    out = fhd.close_recovered_launchd(True, linear=ls, verdicts=VERDICTS, statuses={
        "io.askconsulting.ask-sameness": "1", "io.askconsulting.ask-ftc-feed": "2"})
    assert out["closed"] == 1 and ls.calls.count("update") == 1


@pytest.mark.parametrize("state", ["canceled", "completed", "duplicate"])
def test_a_closed_ticket_is_never_touched(state):
    ls = FakeLs(_open("io.askconsulting.ask-problem-bank", state=state))
    assert fhd.close_recovered_launchd(True, linear=ls, verdicts={},
                                       statuses={"io.askconsulting.ask-problem-bank": "0"},
                                      ran_clean=lambda _l: True)["closed"] == 0
    assert ls.calls == []


NEVER_EXITED = """\
com.example.job = {
\tstate = not running
\truns = 0
\tlast exit code = (never exited)
}
"""
RAN_CLEAN = NEVER_EXITED.replace("runs = 0", "runs = 177").replace("(never exited)", "0")
RAN_FAILED = RAN_CLEAN.replace("= 0\n}", "= 2\n}")


def _stub_print(monkeypatch, text, rc=0):
    class R:
        returncode, stdout = rc, text
    monkeypatch.setattr(fhd.subprocess, "run", lambda *a, **k: R())


def test_red_a_never_exited_job_does_not_close_its_ticket(monkeypatch):
    # PR #1204 round 1 major: list Status 0 + `(never exited)` closed the ticket.
    _stub_print(monkeypatch, NEVER_EXITED)
    ls = FakeLs(_open("com.example.job"))
    out = fhd.close_recovered_launchd(True, linear=ls, verdicts={}, statuses={"com.example.job": "0"})
    assert out["closed"] == 0 and ls.calls == []


def test_a_real_clean_run_closes_through_the_real_probe(monkeypatch):
    _stub_print(monkeypatch, RAN_CLEAN)
    ls = FakeLs(_open("com.example.job"))
    out = fhd.close_recovered_launchd(True, linear=ls, verdicts={}, statuses={"com.example.job": "0"})
    assert out["closed"] == 1 and "update" in ls.calls


@pytest.mark.parametrize("text,rc", [(RAN_FAILED, 0), ("", 0), (RAN_CLEAN, 113), ("garbage", 0)])
def test_failed_unreadable_or_missing_evidence_stays_open(monkeypatch, text, rc):
    _stub_print(monkeypatch, text, rc)
    ls = FakeLs(_open("com.example.job"))
    out = fhd.close_recovered_launchd(True, linear=ls, verdicts={}, statuses={"com.example.job": "0"})
    assert out["closed"] == 0 and ls.calls == []


def test_without_an_injected_linear_a_test_run_never_reaches_linear(monkeypatch):
    monkeypatch.setattr(fhd, "_list_exit_codes", lambda: pytest.fail("read launchd under a test"))
    out = fhd.close_recovered_launchd(True)
    assert out["closed"] == 0 and out.get("skipped")


def test_a_dry_run_sends_no_mutation():
    ls = FakeLs(_open("io.askconsulting.ask-problem-bank"))
    out = fhd.close_recovered_launchd(False, linear=ls, verdicts={},
                                      statuses={"io.askconsulting.ask-problem-bank": "0"},
                                      ran_clean=lambda _l: True)
    assert out["closed"] == 1 and ls.calls == []


# --- PR #1201 round 1 -----------------------------------------------------------

def test_a_spillover_work_row_keeps_its_kind_despite_the_machine_marker():
    # A spillover finding is work by construction; its marker must not pull it
    # under the report-only title shapes (review minor 2).
    v = gate.consumer_verdict("spillover sp-abc12345 (medium) from ASK-1: kb reconcile emits "
                              "3 advisory findings as a ticket",
                              "<!-- kipi-spillover: sp-abc12345 -->\nFiled automatically", A2L)
    assert gate.is_machine_report("x", "Filed automatically"), "fixture must carry the marker"
    assert not any(r.startswith("not a failure") for r in v["reasons"]), v["reasons"]


def test_a_test_named_script_without_pytest_never_reaches_live_launchd(tmp_path):
    # Review major 1: module-level test code runs where PYTEST_CURRENT_TEST is unset.
    import subprocess
    import sys
    probe = tmp_path / "test_probe_close.py"
    probe.write_text(
        "import importlib.util, sys\n"
        f"s = importlib.util.spec_from_file_location('f', {os.path.join(SCRIPTS, 'fleet-health-daily.py')!r})\n"
        "f = importlib.util.module_from_spec(s); s.loader.exec_module(f)\n"
        "f._list_exit_codes = lambda: sys.exit('LIVE LAUNCHD READ')\n"
        "print(f.close_recovered_launchd(True))\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", "KIPI_TEST")}
    r = subprocess.run([sys.executable, str(probe)], capture_output=True, text=True, env=env,
                       timeout=60)
    assert r.returncode == 0 and "skipped" in r.stdout, r.stdout + r.stderr


def test_the_watchdog_closes_recovered_tickets_when_every_job_is_healthy(monkeypatch):
    # Review minor 3: the all-healthy state is the one a recovery produces.
    calls = []
    monkeypatch.setattr(wd, "discover_problems", lambda: [])
    monkeypatch.setattr(wd, "run_intent_check", lambda dry_run, broken_labels=None: None)
    monkeypatch.setattr(wd, "publish_heartbeat_pauses", lambda dry_run: None)
    monkeypatch.setattr(wd, "close_recovered_tickets", lambda dry_run: calls.append(dry_run))
    monkeypatch.setattr(wd, "STATE_FILE", wd.Path(os.devnull + ".absent"))
    wd.run(True)
    assert calls == [True]

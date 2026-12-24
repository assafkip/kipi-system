"""An alert is a log row, not a ticket (RULE-2026-12-23-ALERTLOG, ASK-7789).

Founder, 2026-12-23, by voice: "Didn't we remove the opening new tickets for alerts
because they're useless?" 38 tickets had opened that day by 1 PM, every one by a script.
The lines below are those tickets' own titles, so each was a ticket before this rule.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load("exec_ticket_gate_al", SCRIPTS / "exec_ticket_gate.py")
a2l = _load("alert_to_linear_al", SCRIPTS / "alert-to-linear.py")
fh = _load("fleet_health_al", SCRIPTS / "fleet-health-daily.py")
ut = _load("useless_tickets_al", SCRIPTS / "useless_tickets.py")
triage = _load("linear_alert_triage_al", SCRIPTS / "linear-alert-triage.py")
sweep = _load("stall_sweep_al", SCRIPTS / "stall-sweep.py")
sweep_kit = _load("t_stall_sweep_al", ROOT / "tests" / "test_stall_sweep.py")
FakeLinear = _load("t_a2l_al", ROOT / "tests" / "test_alert_to_linear.py").FakeLinear
NOW = dt.datetime(2026, 12, 23, 21, 0, tzinfo=dt.timezone.utc)

TODAY = {
    "ASK-7919": "[ask-content-engine-0a88d5ff] delivery reconciler: podcast: newest delivery marker is 42.5h old (> 30h)",
    "ASK-7923": ("chief-bot:chief.chief-jobs:9169377a: Lifeguard: chief live-check has no receipt row in 26h (the "
                 "newest row is 26h old). The daily runner is not probing bots."),
    "ASK-7926": ("[ask-content-engine-350e2459] runner-update FAILED (exit 1): merged fixes are not on the "
                 "content-engine runner"),
    "ASK-7936": ("chief-bot:chief.chief-jobs:3a5b4324: Lifeguard: chief client_ask did not land by 08:00 "
                 "(scheduled 07:00). receipt says delivered=True date=2026-12-22."),
    "ASK-7952": ("chief-bot:chief.chief-alert:69996650: chief deploy: com.chief.deploy's plist changed at "
                 "c25600147cd9, and the running deploy cannot reload its own plist"),
    # Names a file and a commit: the shape every earlier fix let through.
    "ASK-7935": ("[ask-content-engine-8b51e3e3] live-tree-watch RED: file kipi-system/instance-registry.json was "
                 "written by a job"),
}
EXEMPT = {
    "main-red": "[ask-content-engine-8b51e3e3] main is RED on the full suite: validate schedule run 51304295984 on 0a88d5ff",
    "security": "[kipi-system] SECURITY: unsanctioned .claude/ change -- 0 modified, 1 added, 0 removed",
    "data-loss": "[kipi-system] data loss: 14 ledger rows are gone from receipts.jsonl after the 02:00 run",
}
# ASK-7907 and its siblings quote another ticket's title inside a stall line.
QUOTES_RED_MAIN = ('critical-stall (ASK-7452): critical ticket ASK-7782 "main is red on the full suite" has had no '
                   'move for 6h')


# Three real open tickets the first dry run listed, a real spillover, and an alert quoting one.
A2L_BODY = "Filed automatically by the fleet alert path. The founder is not paged for these.\n\n```\n%s\n```\n"
NIGHTLY_RED = ("review-outcome-loop: scheduled workflow Nightly gates on main has been red 10 nights running (minimum 2), "
               "first red commit 40945d01a3, latest run 50769018457. Read the failed step of the latest run and fix main. (ASK-7794)")
FINDING = ("[consulting] kipi-web/node_modules is absent and the repo has no CI, so the ~70 vitest and playwright gates "
           "cannot run. Fix: npm ci in kipi-web, or a CI workflow. Found by ASK-7149 lane K2.")
SPILL = "spillover sp-493beb43 (medium) from ASK-7649: claude-hook-bridge token-guard refuses every tool after 50 calls"
QUOTES_SPILL = 'critical-stall (ASK-7452): critical ticket ASK-1 "spillover sp-493beb43 (medium)" has had no move for 6h'


@pytest.mark.parametrize("line,canceled", [(NIGHTLY_RED, False), (FINDING, False), (SPILL, False), (QUOTES_SPILL, True)])
def test_cleanup_leaves_a_red_main_and_work_that_came_through_the_alert_door(line, canceled):
    issue = {"identifier": "A-9", "title": line[:107] + "...", "description": A2L_BODY % line,
             "createdAt": "2026-12-22T00:00:00Z", "labels": {"nodes": []}, "state": {"type": "backlog"}}
    now = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)
    assert bool(ut.cleanup_plan([issue], set(), gate, now)["cancel"]) is canceled


@pytest.mark.parametrize("seen,canceled", [(3, False), (2, True)])
def test_cleanup_keeps_a_standing_ticket_opened_today_on_three_days_of_evidence(seen, canceled):
    issue = {"identifier": "A-9", "title": "x.py keeps failing: its alerts came back on 3 or more days",
             "description": f"{gate.standing_line(seen)}\n\n<!-- kipi-key: fleet-health/useless-lines/x.py -->",
             "createdAt": "2026-12-23T00:00:00Z", "labels": {"nodes": []}, "state": {"type": "backlog"}}
    now = dt.datetime(2026, 12, 23, 1, tzinfo=dt.timezone.utc)
    assert bool(ut.cleanup_plan([issue], set(), gate, now)["cancel"]) is canceled


CLOSERS = ("close_recovered_launchd", "close_recovered_sweep", "close_quiet")


# One case per closer. Scar: the first version stubbed two of the three as healthy, so it
# passed while both of them dropped their failures (PR 1548 round 3).
# The filer is a case too: its Slack line is only a log row since ASK-7789, so the exit code
# is what the launchd watchdog hears.
@pytest.mark.parametrize("failing", (None, "file_findings") + CLOSERS)
def test_a_daily_run_that_could_not_close_a_ticket_is_not_a_clean_run(failing, monkeypatch, tmp_path):
    errors = int(failing is not None)
    monkeypatch.setattr(sys, "argv", ["fleet-health-daily.py", "--apply"])
    monkeypatch.setattr(fh, "run_detectors", lambda: ([], {}))
    monkeypatch.setattr(fh, "file_findings", lambda *_a: {"created": 0, "errors": int(failing == "file_findings")})
    for close in CLOSERS:
        monkeypatch.setattr(fh, close, lambda *_a, n=int(close == failing): {"closed": 0, "errors": n})
    monkeypatch.setattr(fh, "outcome_line", lambda *_a: "")
    monkeypatch.setattr(fh, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(fh, "NOTIFY", tmp_path)
    told = []
    monkeypatch.setattr(fh.subprocess, "run", lambda cmd, **_k: told.append(cmd))
    assert fh.main() == errors
    told = [c[-1] for c in told if str(tmp_path) in c]
    assert len(told) == errors and all("1 ticket(s) could not be filed or closed" in t for t in told)
    assert json.loads((tmp_path / "state.json").read_text())["outcome"]["errors"] == errors


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setenv(ut.LEDGER_ENV, str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv(ut.NOISE_ENV, str(tmp_path / "noise.log"))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "queue.jsonl"))
    monkeypatch.setenv("KIPI_EMITTER_ROOTS", "")
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    return tmp_path


@pytest.fixture
def linear(monkeypatch):
    f = FakeLinear()
    monkeypatch.setattr(a2l, "_load_linear", lambda: f)
    return f


def _rows():
    return ut.read()


# --- the alert door ------------------------------------------------------------

@pytest.mark.parametrize("ident", sorted(TODAY))
def test_a_line_of_today_is_logged_with_its_producer_and_cause(ident, linear, files, monkeypatch):
    monkeypatch.setattr(a2l, "raised_by", lambda: "/x/deploy/content-runner.sh")
    code, line = a2l.file_alert(TODAY[ident], now=1798059600.0)
    assert (code, linear.created) == (a2l.EXIT_OK, 0), line
    assert gate.ALERT_RULE_ID in line
    log = (files / "noise.log").read_text()
    assert "[alert]" in log and " :: raised by /x/deploy/content-runner.sh" in log, "no silent refusal"
    ut.ingest(lambda line: "")
    (row,) = _rows()
    assert gate.ALERT_RULE_ID in row["cause"] and not row["producer"].startswith(ut.UNNAMED)


@pytest.mark.parametrize("cls", sorted(EXEMPT))
def test_the_three_exempt_classes_still_open_a_ticket(cls, linear):
    code, line = a2l.file_alert(EXEMPT[cls], now=1798059600.0)
    assert linear.created == 1, line
    assert gate.ticket_decision(EXEMPT[cls])["class"] == cls


# --- the rule is the only answer (PR 1548 round 4) ------------------------------
#
# Three repairs met one fault: a second judge took away a ticket the rule had granted. The
# suites that knew the second judges held the rule open with a stand-in, and this file never
# had a full queue. So: every kind the rule files, on a real line, through the real door, with
# the queue over its line and the day's old counters spent, and then past the cleanup.
MUST_FILE = {
    "security": EXEMPT["security"],
    "data-loss": EXEMPT["data-loss"],
    "retries-spent": ("[alert-to-linear] a queued alert failed 5 retries and was left in the Linear queue for "
                      "/linear-drain: worker stopped"),
    "main-red": EXEMPT["main-red"],
    "red-on-main": "[kipi-system] validate is red on main: 3 failed at 0a88d5ff",
    "nightly-suite-red": "[kipi-system] nightly red: chief main full suite, main is red: 3 failed",
    "nightly-run-red": "nightly gates.yml run is red: GitHub issue #1234",  # ASK-7164
    "review-outcome-red": NIGHTLY_RED,
    "cap-ladder": ("cap-ladder: the linear-identity pre-commit check refused commits on 12 tickets in 24h; "
                   "fix the shared check, not the tickets"),  # ASK-7774
    "pr-owner": ("[kipi-system] pr-owner: o/fx PR #9 (https://github.com/o/fx/pull/9) is outside the fleet "
                 "(head provenance is fork). pr-owner never acts on it."),
    "checkout-kept": ("[kipi-system] checkout-follow kept for app-main-kept (/Users/x/projects/app): 1 file(s) here hold "
                      "edits on lines origin/main also changed: job.sh. To do: open a PR on that repo that adds to "
                      "origin/main the lines of his"),
    "agent-finding": FINDING,
}
# Not through alert-to-linear.py: (caller, title, body) for the doors that file these.
OTHER_DOORS = {
    "mac-down": ("chief:chief/linear.py", "health:mac-down: no run record for 30 hours", "The Mac is silent."),
    "gates-red": ("q-system/.q-system/scripts/fleet-health-daily.py", "gates red on main",
                  "Fix it.\n<!-- kipi-key: fleet-health/gates-red/gates-red-101 -->"),
    "standing": ("q-system/.q-system/scripts/fleet-health-daily.py", "x.py keeps failing",
                 "Fix x.py.\n" + gate.standing_line(3) + "\n<!-- kipi-key: fleet-health/useless-lines/x.py -->"),
    "drafter": ("q-system/.q-system/scripts/linear-dor-drafter.py", "the drafter's run failed",
                "Fix it.\n<!-- kipi-key: linear-dor/run-failure -->"),
}
AT = 1798059600.0


@pytest.fixture(params=["queue-over-its-line", "low-precision-list"])
def full_queue(request, files, linear):
    """What the old judges read, as they left it on this Mac: the real files, not a stand-in."""
    now = dt.datetime.fromtimestamp(AT, dt.timezone.utc)
    (files / "queue-depth.json").write_text(json.dumps(
        {"ts": now.isoformat(), "over_line": True, "open_non_held": 574, "line": 150}))
    (files / f"budget-{now.astimezone():%Y-%m-%d}.json").write_text(json.dumps({"global": 99, "detectors": {}}))
    if request.param == "low-precision-list":
        (files / "precision-floor.json").write_text(json.dumps({"computed_at": AT, "floored": [
            "cap-ladder", "pr-owner", "consulting", "nightly gates", "nightly red", "review-outcome-loop"]}))
    return linear


def _held_for_months(title, body):
    return _open("A-1", title, body=body, age=60, labels=["triage:held"])


@pytest.mark.parametrize("kind", sorted(MUST_FILE))
def test_every_kind_the_rule_files_gets_its_own_ticket_over_a_full_queue_and_keeps_it(kind, full_queue):
    line = MUST_FILE[kind]
    code, said = a2l.file_alert(line, now=AT)
    assert code == a2l.EXIT_OK and said.startswith("filed "), said
    ticket = full_queue.create_input
    assert full_queue.created == 1 and ticket["title"] == a2l.title_for(line)
    plan = ut.cleanup_plan([_held_for_months(ticket["title"], ticket["description"])], set(), gate, NOW)
    assert plan == {"cancel": [], "kept": []}


@pytest.mark.parametrize("kind", sorted(OTHER_DOORS))
def test_the_kinds_of_the_other_doors_open_and_stay_open_too(kind):
    caller, title, body = OTHER_DOORS[kind]
    text = gate.ensure(title, body, check_hint="a test passes", defect=True, caller=caller)
    plan = ut.cleanup_plan([_held_for_months(title, text)], set(), gate, NOW)
    assert plan == {"cancel": [], "kept": []}


def _alternatives(pattern):
    """The top-level `a|b|c` of an exempt pattern, each a kind of its own."""
    inner = re.fullmatch(r"\(\?i:(.*)\)", pattern)
    out, depth = [""], 0
    for ch in inner.group(1) if inner else pattern:
        depth += (ch == "(") - (ch == ")")
        if ch == "|" and not depth:
            out.append("")
        else:
            out[-1] += ch
    return [("(?i)" if inner else "") + a for a in out]


def test_the_two_lists_above_name_every_kind_the_registry_files():
    """A kind added to the registry with no line above is a kind nobody drove through the door."""
    reg = json.loads((ROOT / "ticket-producers.json").read_text())
    lines = [gate._alert_line(x, "") for x in MUST_FILE.values()] + [t for _c, t, _b in OTHER_DOORS.values()]
    keys = [m.group(1) for _c, _t, b in OTHER_DOORS.values() for m in [gate._KEY_MARK.search(b)] if m]
    for e in reg["alert_rule"]["exempt"]:
        for alternative in _alternatives(e["match"]):
            assert any(re.search(alternative, x) for x in lines), alternative
        assert not e.get("key") or any(re.search(e["key"], k) for k in keys), e
    for s in reg["alert_rule"]["standing"]:
        field, seen = ("title", lines) if s.get("title") else ("key", keys)
        assert any(re.search(s[field], x) for x in seen), s
    for r in reg["producers"]:
        if r.get("admission") == "work" and any(p.endswith("/alert-to-linear.py") for p in r["create_paths"]):
            refused = any(rt.get("match") == "." and rt["consumer"] is None for rt in r.get("routes") or [])
            assert refused or any(re.search(r["signature"], x) for x in lines), r["id"]


@pytest.mark.parametrize("ident", sorted(TODAY))
def test_a_plain_alert_over_a_full_queue_opens_nothing_and_joins_no_shared_ticket(ident, full_queue):
    code, said = a2l.file_alert(TODAY[ident], now=AT)
    assert code == a2l.EXIT_OK and said.startswith("refused ("), said
    assert full_queue.created == 0 and full_queue.comments == 0


def test_a_line_that_quotes_a_red_main_is_not_a_red_main(linear):
    assert a2l.file_alert(QUOTES_RED_MAIN, now=1798059600.0)[0] == a2l.EXIT_OK and linear.created == 0


def test_a_caller_that_asks_where_its_alert_went_hears_the_ledger(linear):
    """pr-owner.py and stall-sweep.py read this; "" made them ask again every hour."""
    said = a2l.file_alert(TODAY["ASK-7926"], now=1798059600.0)[1]
    assert a2l.ticket_named(said) == a2l.LEDGER_NAME
    assert a2l.ticket_named("filed ASK-1 x") == "ASK-1" and a2l.ticket_named("suppressed (noise)") == ""


def test_a_queued_line_the_door_now_logs_leaves_the_queue(linear, files):
    ops = [{"op": "issue", "key": "k1", "source": a2l.ALERT_QUEUE_SOURCE, "message": TODAY["ASK-7926"], "title": "t"}]

    class Queue:
        def read_ops(self):
            return list(ops)

        def pending_items(self):
            return [i for i in ops if i["op"] == "issue"]
    import unittest.mock as mock
    with mock.patch.object(a2l, "_append_op", lambda _q, op: ops.append(op)), \
            mock.patch.object(a2l, "_load_queue", lambda: Queue(), create=True):
        out = a2l.drain_queued_alerts(now=1798059600.0)
    assert out and out[0][0] is True and ops[-1] == {"op": "drain", "key": "k1", "identifier": "logged"}


def test_work_filed_through_the_alert_door_is_not_an_alert():
    """A spillover row is work that carries the alert body and fingerprint."""
    body = "Filed automatically by the fleet alert path.\n\n```\nx\n```\n<!-- kipi-alert-fingerprint: ab -->"
    assert gate.is_alert_ticket("x", body)
    assert gate.alert_problems("x", body, {"admission": "work"}) == []
    assert gate.alert_problems("x", body, {"admission": "work", "declare": "per-ticket"}), "a drained alert"
    assert gate.alert_problems("x", body, {"admission": "report"})


def test_the_cloud_checks_one_ticket_for_a_silent_mac_stands():
    mac = "health:mac-down: the newest run records are 30 hours old"
    assert gate.ticket_decision(mac)["class"] == "standing"
    assert gate.ticket_decision("health:chief.sweep: chief sweep was due Wed 07:05 PT")["verdict"] == "log"


def test_the_calling_script_is_named_even_through_a_shell(files):
    import subprocess
    script = files / "nightly-thing.sh"
    script.write_text(f'#!/bin/bash\n"{sys.executable}" -c "import importlib.util as u;'
                      f's=u.spec_from_file_location(\'a\',\'{SCRIPTS}/alert-to-linear.py\');'
                      'm=u.module_from_spec(s);s.loader.exec_module(m);print(m.raised_by())"\necho\n')
    out = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                         env={**os.environ, "COLUMNS": "40"})
    assert out.stdout.strip().endswith("nightly-thing.sh"), out


# --- every other door asks the same function -----------------------------------

REPORT_DOORS = [r for r in json.loads((ROOT / "ticket-producers.json").read_text())["producers"]
                if r.get("admission") == "report"]


def _paths():
    return [(r["id"], p) for r in REPORT_DOORS for p in r.get("create_paths") or [] if not p.startswith("chief")
            and ":" not in p.split("/")[0]]


@pytest.mark.parametrize("pid,path", _paths(), ids=[p[0] for p in _paths()])
def test_every_alert_door_gets_the_refusal_from_ensure(pid, path):
    with pytest.raises(gate.PlanTicketRefused):
        gate.ensure("newest delivery marker is 42.5h old", "Fix `q-system/.q-system/scripts/kipi-dispatch.sh`.",
                    check_hint="a test passes", defect=True, caller=path)


def test_a_door_that_refuses_writes_the_row_itself():
    with pytest.raises(gate.AlertLogged):
        gate.ensure("sweep: 3 gaps", "Fix `q-system/.q-system/scripts/stall-sweep.py`.\n<!-- kipi-key: stall-sweep/x -->",
                    check_hint="a test passes", defect=True, caller="q-system/.q-system/scripts/stall-sweep.py")
    (row,) = _rows()
    assert row["producer"].endswith("stall-sweep.py") and row["job"] == "stall-sweep/x"


def test_a_ticket_written_on_purpose_is_not_an_alert():
    v = gate.consumer_verdict("Hold, not charge, a commit refused by a test that is red on clean main",
                              "Consumer: sana\nAction: changes cap-ladder.py to hold the commit", gate.HOOK_CALLER)
    assert v["ok"], v["reasons"]


def test_the_sweep_reports_a_logged_gap_and_opens_nothing():
    plan = sweep.plan([sweep_kit.ticket(labels=("owner:cole",))], [], sweep_kit.ctx(), sweep_kit.NOW)
    board = sweep_kit.FakeSync()
    ident, said = sweep.gap_ticket(board, "T", "other-owner", plan["gaps"]["other-owner"], {"new": 3}, {})
    assert ident == "" and board.created == [], said
    # DECLINED_PREFIX is what keeps the hourly run green: the gap has its ledger row.
    assert said.startswith(sweep.DECLINED_PREFIX) and gate.ALERT_RULE_ID in said
    assert len(_rows()) == 1


def test_the_hourly_sweep_runs_the_cleanup_and_reports_a_failure():
    import types
    seen = []
    ok = lambda cmd, **_k: seen.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr="")  # noqa: E731
    bad = lambda cmd, **_k: types.SimpleNamespace(returncode=1, stdout="", stderr="Linear 500")  # noqa: E731
    assert sweep.cancel_logged_alerts(ok) == ""
    assert seen[0][1].endswith("useless_tickets.py") and seen[0][2:] == ["--cleanup", "--apply"]
    assert "Linear 500" in sweep.cancel_logged_alerts(bad)


@pytest.mark.parametrize("line,verdict", [
    # Real lines: ASK-7774 of 12-22 and ASK-7019's shape. Work waits on each ticket.
    ("cap-ladder: the linear-identity pre-commit check refused commits on 12 tickets in 24h; "
     "fix the shared check, not the tickets", "file"),
    ("pr-owner: o/fx PR #9 (https://github.com/o/fx/pull/9) is outside the fleet (head provenance is fork). "
     "pr-owner never acts on it.", "file"),
    # A write of pr-owner's own that failed, and a line that only quotes one, stay in the log.
    ("pr-owner: o/fx PR #9 (https://github.com/o/fx/pull/9) at 1234abcd, decision close: a write of "
     "pr-owner's own did not take (close): HTTP 502", "log"),
    ("stall-sweep.py: stuck on pr-owner: o/fx PR #9 (https://github.com/o/fx/pull/9) is outside the fleet (x)", "log"),
])
def test_only_an_alert_that_work_waits_on_opens_its_ticket_on_day_one(line, verdict):
    assert gate.ticket_decision(line)["verdict"] == verdict


# --- the one standing ticket ---------------------------------------------------

FINDING = {"detector": "launchd-failing", "subject": "com.kipi.lessons-daily", "key": "fleet-health/launchd-failing/com.kipi.lessons-daily",
           "title": "launchd job failing: com.kipi.lessons-daily (exit 1)",
           "body": "`q-system/.q-system/scripts/lessons-daily.sh` exits 1.\n\n## Action\nFix the script."}


class Board:
    def __init__(self, keys=None):
        self.keys, self.creates, self.updates, self.comments = keys or {}, [], [], []

    COMMENT_CREATE, ISSUE_UPDATE, ISSUE_CREATE = "commentCreate", "issueUpdate", "issueCreate"
    TEAM_STATES_QUERY = "states"

    def append_ledger(self, _records):
        return 1

    def read_ledger(self):
        return {}

    def fetch_remote_state(self, *_a, **_k):
        return "T", {"id": "P"}, self.keys

    def graphql(self, q, v=None):
        if "issueCreate" in q:
            self.creates.append(v)
            return {"issueCreate": {"success": True, "issue": {"id": "i", "identifier": "ASK-9"}}}
        if "commentCreate" in q:
            self.comments.append(v)
            return {"commentCreate": {"success": True}}
        if "issueUpdate" in q:
            self.updates.append(v)
            return {"issueUpdate": {"success": True}}
        return {"team": {"states": {"nodes": [{"id": "done", "name": "Done", "type": "completed", "position": 1}]},
                         "labels": {"nodes": []}}}


@pytest.mark.parametrize("days,want", [(1, "waiting"), (2, "waiting"), (3, "created")])
def test_a_job_gets_its_ticket_on_the_third_day(days, want, monkeypatch):
    monkeypatch.setattr(fh, "days_seen", lambda key: days)
    board = Board()
    got = fh._create_one(board, fh._with_days(FINDING), True, "T", {"id": "P"}, "fleet-health-daily.py")
    assert got == want and len(board.creates) == (want == "created")
    assert len(_rows()) == (want == "waiting"), "a waiting day is a ledger row, which is what counts the days"


def test_a_red_main_does_not_wait_for_a_readable_ledger(monkeypatch):
    def broken(key):
        raise OSError("ledger")
    monkeypatch.setattr(fh, "days_seen", broken)
    red = {**FINDING, "key": "fleet-health/gates-red/gates-red-101", "title": "gates red on main"}
    assert fh._with_days(red) is red
    with pytest.raises(OSError):
        fh._with_days(FINDING)


def test_a_check_that_could_not_ask_github_is_no_red_main():
    blind = "Could not read the nightly gates-red issues on GitHub", "<!-- kipi-key: fleet-health/gates-red/gates-red-blind -->"
    assert gate.ticket_decision(*blind)["class"] == "waiting"
    assert gate.ticket_decision(*blind, days=3)["class"] == "standing"


def test_days_are_counted_from_the_waiting_rows():
    for back in (1, 1, 2):
        ut.append(door="kipi", producer="kipi-system:x/fleet-health-daily.py", job=FINDING["key"], line="l", cause="c",
                  at=NOW - dt.timedelta(days=back))
    assert ut.days_seen(FINDING["key"], now=NOW) == 3
    assert ut.days_seen("fleet-health/other/x", now=NOW) == 1


def _alerts(days_back, producer="kipi-system:q-system/.q-system/scripts/worktree-reaper.py", **kw):
    for d in days_back:
        ut.append(door=kw.get("door", "kipi"), producer=producer, job=kw.get("job"), line=kw.get("line", "reaper FAILED"),
                  cause=f"alert, only logged ({ut.ALERT_RULE})", at=NOW - dt.timedelta(days=d, hours=1))


def test_a_script_gets_one_ticket_after_three_days_and_none_after_a_quiet_week():
    _alerts([0, 1])
    assert ut.findings(now=NOW) == []
    _alerts([2])
    (f,) = ut.findings(now=NOW)
    assert f["days"] == 3 and "worktree-reaper.py keeps failing" in f["title"]
    assert ut.findings(now=NOW + dt.timedelta(days=ut.WINDOW_DAYS + 1)) == [], "quiet: fleet-health closes it"


def test_an_expired_sign_in_never_becomes_a_builders_ticket():
    line = "NotebookLM login expired - daily podcast is paused. Fix (~30s): run `nlm login` in your terminal"  # ASK-7882
    got = gate.ticket_decision(line)
    assert (got["verdict"], got["class"]) == ("log", "founder-only") and "ASK-7882" in got["cause"]
    for d in range(ut.MIN_LINES + 3):
        ut.append(door="kipi", producer="consulting:gtm/scripts/podcast/check_auth.sh", line=line, cause=got["cause"],
                  at=NOW - dt.timedelta(days=d % 5, hours=1))
    assert ut.findings(now=NOW) == []


def test_two_chief_jobs_are_two_tickets_and_not_one_for_the_lifeguard():
    for job in ("chief.prep", "cole.daily"):
        _alerts([0, 1, 2], "chief:chief/jobs.py", door="chief", job=job, line=f"Lifeguard: {job} did not land")
    assert {f["subject"] for f in ut.findings(now=NOW)} == {"chief-job:chief.prep", "chief-job:cole.daily"}


def test_a_job_with_a_launchd_ticket_gets_no_second_one():
    other = {"detector": "useless-lines", "subject": "kipi-system:q-system/.q-system/scripts/lessons-daily.sh"}
    kept = {"detector": "useless-lines", "subject": "kipi-system:q-system/.q-system/scripts/worktree-reaper.py"}
    assert fh.one_per_job([FINDING, other, kept]) == [FINDING, kept]


# --- closing: on a yes, never on a missing answer (PR 1548 round 5) --------------
#
# The closer took "not in today's findings" for "repaired". A detector that could not look
# has no findings either, so with `gh` down the open red-main tickets were closed.

REAPER = "kipi-system:q-system/.q-system/scripts/worktree-reaper.py"


def _heard(files, days=range(10, -1, -1), torn=None):
    """The alert door wrote a line about something else each day, so its silence on a script is
    real. `torn`: how many days ago a line of it was cut off."""
    out = []
    for d in days:
        at = int((NOW - dt.timedelta(days=d, hours=2)).timestamp())
        out.append(f"{at} [kipi-system] nightly sync finished")
        if d == torn:
            out.append(f"{at + 9} [alert] [kipi-system] reaper FAI")
    (files / "noise.log").write_text("\n".join(out) + "\n")


def _ledger(state, files):
    if state != "the ledger is lost":
        _alerts([8, 9, 10] if state != "a line came six days ago" else [6, 9, 10])
    _heard(files, {"the door is silent": [10, 9], "the door slept and is back": [10, 9, 0]}.get(state, range(10, -1, -1)),
           torn={"a line of its log is cut off": 3, "quiet, and an old line is cut off": 9}.get(state))
    # Another gate writes its own row for the same door. That does not prove the alert door writes.
    _alerts([0], "kipi-system:q-system/.q-system/scripts/stall-sweep.py", job="stall-sweep/x")
    if state == "a row of the ledger is cut off":
        with open(files / "ledger.jsonl", "a") as fh:
            fh.write('{"at": "2026-12-22T10:00:00+00:00", "door": "ki\n')
    if state == "the ledger cannot be read":
        (files / "ledger.jsonl").unlink()
        (files / "ledger.jsonl").mkdir()


@pytest.mark.parametrize("state,errors", [("the ledger is lost", 0), ("the ledger cannot be read", 1),
                                          ("the door is silent", 0), ("the door slept and is back", 0),
                                          ("a line of its log is cut off", 0), ("a row of the ledger is cut off", 0),
                                          ("a line came six days ago", 0), ("quiet, and an old line is cut off", 0),
                                          ("quiet", 0)])
def test_no_closer_ends_a_ticket_on_a_run_that_could_not_look(state, errors, files):
    """Every kind of fleet-health ticket, through every closer. Only a proven quiet week closes
    one, and only the ticket of that one script."""
    _ledger(state, files)
    quiet_key = fh.finding_key("useless-lines", REAPER)
    keys = [fh.finding_key(d["id"], "x") for d in fh.DETECTORS] + ["fleet-health/gates-red/gates-red-101", quiet_key]
    assert "fleet-health/gates-red/x" in keys
    board = Board({k: {"linear_id": k, "identifier": k, "state_type": "unstarted", "team_id": "T"} for k in keys})
    fh.close_recovered_launchd(True, linear=board, verdicts={}, statuses={}, ran_clean=lambda _l: False)
    fh.close_recovered_sweep(True, linear=board, rows=[], log_block=lambda _r: None)
    got = fh.close_quiet(True, linear=board, quiet=lambda: ut.quiet_subjects(NOW))
    want = [quiet_key] if state.startswith("quiet") else []
    assert [u["id"] for u in board.updates] == want and len(board.comments) == len(want)
    assert got == {"closed": len(want), "errors": errors}


def test_a_quiet_script_that_never_earned_a_ticket_is_no_close(files):
    _alerts([8, 9])
    _heard(files)
    assert ut.quiet_subjects(NOW) == []
    _alerts([10])
    assert ut.quiet_subjects(NOW) == [REAPER]
    # An old copy of the door opened a ticket for it this week and the cleanup canceled it.
    ut.append(door="cleanup", producer=REAPER, line="reaper FAILED", cause="c", ticket="ASK-1", action="canceled",
              at=NOW - dt.timedelta(days=2))
    assert ut.quiet_subjects(NOW) == []


def test_a_chief_job_is_quiet_only_while_chief_still_writes(files):
    _heard(files)
    _alerts([8, 9, 10], "chief:chief/jobs.py", door="chief", job="chief.prep")
    assert ut.quiet_subjects(NOW) == []
    _alerts([0], "chief:chief/jobs.py", door="chief", job="cole.daily")
    assert ut.quiet_subjects(NOW) == [], "one day heard is not a week heard"
    _alerts(range(1, 7), "chief:chief/jobs.py", door="chief", job="cole.daily")
    assert ut.quiet_subjects(NOW) == ["chief-job:chief.prep"]


class DownBoard(Board):
    def fetch_remote_state(self, *_a, **_k):
        raise OSError("Linear is down")


@pytest.mark.parametrize("subjects,errors", [([], 0), ([REAPER], 1)])
def test_a_linear_outage_is_a_failure_only_when_there_is_something_to_close(subjects, errors):
    assert fh.close_quiet(True, linear=DownBoard(), quiet=lambda: subjects) == {"closed": 0, "errors": errors}


def test_a_closed_ticket_is_not_closed_again():
    key = fh.finding_key("useless-lines", REAPER)
    board = Board({key: {"linear_id": "i", "identifier": "ASK-1", "state_type": "completed", "team_id": "T"}})
    assert fh.close_quiet(True, linear=board, quiet=lambda: [REAPER]) == {"closed": 0, "errors": 0}
    assert board.updates == board.comments == []


class NoDoneBoard(Board):
    """A team whose states cannot be closed into: every close must be counted as failed."""

    def graphql(self, q, v=None):
        return {"team": {"states": {"nodes": []}}} if q == self.TEAM_STATES_QUERY else super().graphql(q, v)


@pytest.mark.parametrize("closer", CLOSERS)
def test_a_close_with_no_done_state_is_a_failed_close(closer, monkeypatch):
    key = {"close_recovered_launchd": fh.finding_key("launchd-failing", "com.x.job"),
           "close_recovered_sweep": fh.finding_key("sweep-degraded", "sweep-regressed-x"),
           "close_quiet": "fleet-health/useless-lines/x"}[closer]
    board = NoDoneBoard({key: {"linear_id": "i", "identifier": "ASK-1", "state_type": "unstarted", "team_id": "T"}})
    monkeypatch.setattr(fh, "sweep_passed", lambda *_a: True)
    got = {"close_recovered_launchd": lambda: fh.close_recovered_launchd(
               True, linear=board, verdicts={}, statuses={"com.x.job": "0"}, ran_clean=lambda _l: True),
           "close_recovered_sweep": lambda: fh.close_recovered_sweep(
               True, linear=board, log_block=lambda _r: "x",
               rows=[{"mode": "live", "failed_names": ["x"]}, {"mode": "live", "failed_names": []}]),
           "close_quiet": lambda: fh.close_quiet(True, linear=board, quiet=lambda: ["x"])}[closer]()
    assert got == {"closed": 0, "errors": 1} and board.updates == []


# --- the open tickets the rule would refuse ------------------------------------

ALERT_BODY = "Filed automatically by the fleet alert path.\n\n```\n{}\n```\n<!-- kipi-alert-fingerprint: ab -->"


def _open(ident, title, body=None, age=0, labels=(), state="unstarted", urls=(), comments=()):
    return {"identifier": ident, "title": title, "description": ALERT_BODY.format(title) if body is None else body,
            "createdAt": (NOW - dt.timedelta(days=age)).isoformat().replace("+00:00", "Z"), "state": {"type": state},
            "labels": {"nodes": [{"name": n} for n in labels]}, "attachments": {"nodes": [{"url": u} for u in urls]},
            "comments": {"nodes": [{"body": b, "user": {"name": u} if u else None} for u, b in comments]}}


L = TODAY["ASK-7919"]
CASES = [
    (_open("A-1", L), "cancel"),
    (_open("A-2", L, urls=["https://github.com/o/r/pull/7"]), "kept"),
    (_open("A-3", L), "kept"),  # in LANES
    (_open("A-4", L, state="started"), "kept"),
    (_open("A-5", L, comments=[("a person", "please keep this one")]), "kept"),
    (_open("A-6", L, comments=[("a person", "<!-- marker --> Still here"), ("Sana", "note"), (None, "bot")]), "cancel"),
    (_open("A-7", EXEMPT["main-red"]), None),
    (_open("A-8", "Extend base-red reading to the other verify.sh suites", body="Consumer: sana"), None),
    # A hold is no reason to cancel, however old: the rule is the only one asked.
    (_open("A-9", "Extend base-red reading", body="Consumer: sana", labels=["triage:held"], age=90), None),
    (_open("A-10", L, labels=["triage:held"]), "cancel"),
    # Triage gave it to the worker, which had no free lane yet: that is work.
    (_open("A-11", L, body=triage.promote_body(ALERT_BODY.format(L), "1. Do it.", "ab", "It is real.")), "kept"),
    # As Linear stores it: the script's name becomes a link (ASK-7955).
    (_open("A-12", L, body=triage.promote_body(ALERT_BODY.format(L), "1. Do it.", "", "").replace(
        "linear-alert-triage.py", "[linear-alert-triage.py](<http://linear-alert-triage.py>)")), "kept"),
    (_open("A-13", L, body=ALERT_BODY.format(f"{L} Promoted from a fleet alert by linear-alert-triage.py.")), "cancel"),
]


@pytest.mark.parametrize("issue,want", CASES, ids=[c[0]["identifier"] for c in CASES])
def test_cleanup_cancels_what_the_door_would_refuse_and_nothing_a_person_holds(issue, want):
    plan = ut.cleanup_plan([issue], {"A-3"}, gate, NOW)
    assert [k for k in ("cancel", "kept") if plan[k]] == ([want] if want else [])
    if want:
        assert plan[want][0]["cause"]


# Work written on purpose that is ABOUT alerts. The first reader matched the bare words, so the
# hand door refused these and the hourly cleanup would have canceled them (ASK-839 again).
ABOUT_ALERTS = [
    ("The worker skips spillover tickets", "is_fleet_alert() skips every body with `kipi-alert-fingerprint: <fp>`."),
    ("A sweep ticket stays open", "The ticket with `kipi-key: fleet-health/sweep-regressed/x` stayed open."),
    ("A sweep ticket stays open", "It holds <!-- kipi-key: stall-sweep/x --> in the middle of a line."),
    ("health: the /status endpoint returns 500", "Fix `chief/health.py`."),
    ("breaks: login on Safari", "Fix `site/login.js`."),
]


@pytest.mark.parametrize("title,text", ABOUT_ALERTS)
def test_a_work_ticket_about_alerts_is_not_an_alert(title, text):
    body = f"{text}\n\nConsumer: sana\nAction: changes the code path this names\n"
    assert gate.consumer_verdict(title, body, gate.HOOK_CALLER)["ok"]
    assert ut.cleanup_plan([_open("A-1", title, body=body, age=30)], set(), gate, NOW) == {"cancel": [], "kept": []}


# Real titles of the open board on 2026-12-24.
@pytest.mark.parametrize("title", [
    "chief-bot:triage.stuck:failure: triage.stuck: a failure report from a scheduled job",
    "stuck:handoff:stuck:job:com.learned.:unwatched_family: [stuck-work] com.learned. failed",
    "breaks:gate:ping-gate:chief:followups:default:no-action: a chief followups message",
    "health:chief.sweep: chief sweep was due Wed 07:05 PT",
])
def test_a_machine_key_in_the_title_still_marks_an_alert(title):
    assert gate.is_alert_ticket(title, "x")


@pytest.mark.parametrize("before", ["", 'the page has a 13" view and the "gate" is red. ', "log:\n```\nboom\n```\n"])
def test_a_signed_finding_the_door_files_is_not_canceled_by_the_cleanup(before, linear):
    line = f"[consulting] kipi-web/build.sh fails. {before}Found by ASK-7149 lane K2."
    assert a2l.file_alert(line, now=AT)[1].startswith("filed "), line
    ticket = linear.create_input
    assert ut.cleanup_plan([_held_for_months(ticket["title"], ticket["description"])], set(), gate, NOW)["cancel"] == []


def test_an_alert_with_a_line_break_is_one_line_of_the_log(linear, files):
    a2l.file_alert(TODAY["ASK-7926"] + "\nsecond line", now=AT)
    (raw,) = (files / "noise.log").read_text().splitlines()
    assert "second line" in raw and " :: " in raw


def test_a_missing_lanes_dir_is_no_lanes_and_an_unreadable_one_stops_the_cleanup(tmp_path, monkeypatch):
    lane = ut._module("lane_mark_al", "lane-mark.py")
    monkeypatch.setattr(ut, "_module", lambda *_a: lane)
    monkeypatch.setattr(lane, "lanes_dir", lambda: str(tmp_path / "none"))
    assert ut.live_lane_ids(NOW) == set()
    (tmp_path / "a-file").write_text("")
    monkeypatch.setattr(lane, "lanes_dir", lambda: str(tmp_path / "a-file"))
    with pytest.raises(NotADirectoryError):
        ut.live_lane_ids(NOW)


def test_cleanup_cancels_only_with_apply_and_leaves_a_row(monkeypatch):
    class Ln:
        def graphql(self, q, v):
            return {"issues": {"nodes": [CASES[0][0]], "pageInfo": {"hasNextPage": False}}}
    monkeypatch.setattr(ut, "producer_of", lambda line: "kipi-system:x.py")
    closed = []
    close = lambda t, why: closed.append((t, why)) or ""  # noqa: E731
    assert ut.cleanup(Ln(), set(), False, gate, close) == 0 and closed == [] and _rows() == []
    assert ut.cleanup(Ln(), set(), True, gate, close) == 0 and closed[0][0] == "A-1"
    assert gate.ALERT_RULE_ID in closed[0][1], "the cause goes in the comment"
    assert [(r["ticket"], r["action"]) for r in _rows()] == [("A-1", "canceled")]
    assert ut.cleanup(Ln(), set(), True, gate, lambda *_: "Linear said no") == 1


# --- a lesson he approved is work, not an alert (ASK-7217) ---------------------

LESSONS = {  # refused at 12:00 PT on 2026-12-23
    "dd7d0ca2": ("Lesson: Forcing git to add files that a repository's checkout rule excludes recovered 1,116...", ""),
    "ab0ad577": ("Lesson: Retrying a rate limited lookup with pacing recovered 21 of 23 stalled domain checks.", ""),
    "a7064e71": ("Lesson: Triage a backlog before trusting its size", "What he learned: Before estimating remaining work, have "
                 "the ticket count triaged into already done, stale, real and doable, or waiting on him."),
}


def _lesson(text, action="builds the change this lesson names"):
    return (f"{text}\n\n## Definition of Ready\n- Outcome: the builder names the change from recon\n"
            f"- Files: q-system/.q-system/scripts/exec_ticket_gate.py\n- Check: pytest\n\nConsumer: sana\nAction: {action}\n")


@pytest.mark.parametrize("key", sorted(LESSONS))
def test_an_approved_lesson_files_whatever_words_it_holds(key):
    title, text = LESSONS[key]
    assert gate.ensure(f"{title} [learned-lesson:{key}]", _lesson(text), defect=True, check_hint="pytest",
                       caller="chief:chief/linear.py")


def test_a_lesson_key_opens_no_other_door():
    title = LESSONS["a7064e71"][0] + " [learned-lesson:a7064e71]"
    with pytest.raises(gate.FounderRouteRefused):
        gate.ensure(title, _lesson("x", "waiting on Assaf to approve it"), caller="chief:chief/linear.py")
    for t in ("Mac ok (was warn)", "Mac ok (was warn) [learned-lesson:a7064e71]"):
        with pytest.raises(gate.PlanTicketRefused, match="not a failure"):
            gate.ensure(t, _lesson("x"), defect=True, caller="chief:chief/linear.py")

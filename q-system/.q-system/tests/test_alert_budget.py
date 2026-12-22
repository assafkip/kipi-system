#!/usr/bin/env python3
"""Pins the alert intake budget in alert-to-linear.py (ASK-3948).

The flood-day fixture below is the SHAPE of 2026-11-09, the worst non-spillover
day in the 30-day window captured 2026-11-28 (39 alert tickets, 31 detectors,
9 SECURITY). The detector names and message forms are copied from those
tickets; client names and paths are left out because this repo is public. The
one-detector flood is 2026-09-13's shape (114 alerts in a day, the 45-day max).

Everything runs against a tmp state dir and a stub Linear. Nothing here can
reach ~/.cache/kipi or the real board.
"""
# Holds memory note ticket-creation-is-the-backlog-problem (ASK-7149): a bot's filing is capped in code, not by an instruction.
import importlib.util
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ticket_decision_double import every_line_files  # noqa: E402

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
SCRIPT = os.environ.get("KIPI_ALERT_SCRIPT_UNDER_TEST",
                        os.path.join(SCRIPTS, "alert-to-linear.py"))


def _load():
    spec = importlib.util.spec_from_file_location("alert_to_linear_budget", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()

# A fixed local noon, so every alert of one test lands on one budget day.
NOON = 1795000000.0


class StubLinear:
    """Records every create and comment. Each create gets a fresh open issue."""

    def __init__(self, fail_creates=0):
        self.creates = []
        self.comments = []
        self.fail_creates = fail_creates
        self.labels_down = False

    def linear_api_key(self):
        return "stub"

    def graphql(self, query, variables):
        if "teams(" in query:
            return {"teams": {"nodes": [{"id": "team-1"}]}}
        # Keyed on what LABELS_QUERY really sends, as test_alert_to_linear.py
        # does. "issueLabels" matched no query, so every create here was
        # unlabeled and the suite stayed green (PR #934 review, finding 3).
        if "labels(first" in query:
            if self.labels_down:
                raise RuntimeError("stub labels outage")
            return {"team": {"labels": {"nodes": [
                {"id": "l1", "name": "owner:sana"},
                {"id": "l2", "name": "needs-triage"}]}}}
        if "projects(first" in query:
            return {"team": {"projects": {"nodes": [
                {"id": "p-kipi", "name": "kipi-system"}]}}}
        if "issueCreate" in query:
            if self.fail_creates:
                self.fail_creates -= 1
                raise RuntimeError("stub outage")
            self.creates.append(variables["input"])
            n = len(self.creates)
            return {"issueCreate": {"success": True, "issue": {
                "id": f"iss-{n}", "identifier": f"ASK-{900 + n}",
                "url": "https://linear.app/x"}}}
        if "issue(id" in query:
            return {"issue": {"id": variables["id"], "state": {"type": "backlog"}}}
        if "commentCreate" in query:
            self.comments.append(variables["input"])
            return {"commentCreate": {"success": True}}
        return {}


@pytest.fixture
def stub(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path))
    # This suite tests the intake budget and the digest, not RULE-2026-12-21-NOUNBUILDABLE: so every line
    # files here. The real decision runs in test_ticket_decision.py.
    every_line_files(monkeypatch, mod)
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    monkeypatch.setenv("KIPI_ALERT_LOCK_WAIT_SECONDS", "2")
    fake = StubLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    return fake


def own_tickets(fake):
    digest = getattr(mod, "DIGEST_TITLE", None)
    return [c for c in fake.creates if c["title"] != digest]


# 2026-11-09, by detector, in arrival order. Distinct wording per line so each
# is its own fingerprint, as it was on the board.
FLOOD_DAY = [
    "[/] carrier report UNREACHABLE: could not reach the sheet",
    "[kipi-system] worker: git fetch failed in the consulting checkout, the run did NO work",
    "[chief] Lifeguard: chief respond reports kb drift 13 (known 5, new 13)",
    "[/] D35: the usage pause is lifted (7 repos); dispatch resumes on its next tick.",
    "[kipi-system] worker: ASK-142 worktree does not hold PR #12's commits and has local work",
    "[kipi-system] converge ASK-142: stalled at 'REQUEST CHANGES', no code change in round 2",
    "[kipi-system] kipi usage-pacer: home account at 99% (stop 99%): log in to the other account",
    "[alice] Gate deadlock in alice: rule_gate deletes three rules files",
    "[alice] ASK-4159 escalation: the rule_gate tripwire loop also fires on the Stop hook",
    "[kipi-system] kipi worker: dispatch HALTED, the runner itself is unavailable",
    "[/] heartbeat: sweep HALTED, the runner itself is unavailable",
    "[kipi-system] launchd watchdog: 10 job issue(s) -- com.alice.account-sweep",
    "[consulting] launchd fleet: 5 job(s) reporting a nonzero last exit",
    "[/] Daily podcast failed: curation produced no valid candidates JSON",
    "[/] BLOCK daily-podcast: uncaught exit rc=1",
    "[chief] mailroom sort: degraded sources: gmail could not read (HTTP 403)",
    "[chief] chief client_ask: 8 of 8 projects gave no answer",
    "[chief] chief client_ask: degraded sources: slack could not read",
    "[/] kipi usage-pacer: other account at 12%, above the budget line",
    "[chief] Lifeguard: mailroom trash did not land by 08:00 (scheduled 07:00)",
    "[4p] huntkit sync BLOCKED: manifest names missing source file",
    "[consulting] 8 project update(s) posted. Not on track: Chief offTrack",
    "[/] Fleet learning: 10 new lesson(s), fleet updated from main",
    "[chief] Lifeguard: learned daily did not land by 08:20 (scheduled 07:20)",
    "[/] linear-triage-health: 385 unrouted (no project); 121 on a project no checkout backs",
    "[kipi-system] launchd watchdog: 16 job issue(s) -- com.alice.account-sweep and com.kipi.x",
    "[kipi-system] kipi dispatch: worktree reaper ran and dispatch is still short of room",
    "[ask-583] auto-commit could not commit in ask-583: 'chore: update session memory' was refused",
    "[/] delivery reconciler: podcast newest delivery marker is 30.1h old",
    "[chief] Lifeguard: mailroom brief did not land by 09:45 (scheduled 08:45)",
]
# Arrives LAST, after the budget is gone: the case the exemption exists for.
LATE_SECURITY = ("[4p-case-session] SECURITY: unsanctioned .claude/ change -- "
                 "1 modified, 0 added, 5 removed")
LATE_DISK = ("[tmp] disk-janitor: internal disk still at 9.0 GB free after cleanup "
             "(floor 20 GB); junk rules are exhausted")
LATE_SPILL = "spillover sp-0000abcd (major) from ASK-1: PR #1 review, nonblocking major: x"
# The other id form spillover-linear-check.py writes. Missing it budgeted 5
# worked tickets in the 30-day replay.
LATE_DEFER = ("spillover defer-prd-x-2026-11-09-finding-4 (major) from prd-x: "
              "deferred finding")


def run_day(messages, start=NOON):
    out = []
    for i, msg in enumerate(messages):
        out.append(mod.file_alert(msg, now=start + i))
    return out


def test_flood_day_files_at_most_the_global_budget(stub):
    results = run_day(FLOOD_DAY)
    assert all(code == 0 for code, _ in results), results
    # Red on main: 29 of the 30 became their own ticket (1 is held by the
    # sustained rule).
    assert len(own_tickets(stub)) == mod.BUDGET_GLOBAL_PER_DAY  # spent, not starved


def test_no_detector_gets_more_than_two_tickets_a_day(stub):
    run_day(FLOOD_DAY)
    per = {}
    for c in own_tickets(stub):
        body = c["description"].split("```\n", 1)[1].split("\n```", 1)[0]
        det = mod.alert_detector(body)
        per[det] = per.get(det, 0) + 1
    assert max(per.values()) <= 2, per


def test_every_over_budget_alert_lands_on_the_one_digest(stub):
    results = run_day(FLOOD_DAY)
    digests = [c for c in stub.creates if c["title"] == mod.DIGEST_TITLE]
    assert len(digests) == 1
    # The converge-stall line is held by the older sustained rule (ASK-2013)
    # before the budget is asked, so it is neither a ticket nor a digest line.
    held = [line for _, line in results if line.startswith("deferred")]
    assert len(held) == 1
    # The two launchd-watchdog lines differ only in their job list, so since
    # ASK-6972 they are one alert: the second counts on the first's ticket.
    repeats = [line for _, line in results if line.startswith("repeat #")]
    assert len(repeats) == 1, repeats
    # Every other alert is exactly one of: own ticket, the digest's opening
    # line, a comment on the digest, or a repeat on its own open ticket. None
    # is dropped.
    assert (len(own_tickets(stub)) + 1 + len(stub.comments) + len(repeats)
            == len(FLOOD_DAY) - len(held))


def test_a_digest_closed_as_duplicate_opens_a_fresh_digest(stub):
    """ASK-7845, review round 2: _digest read the 'duplicate' state type as open,
    so the day's over-budget alerts were commented onto a closed digest."""
    run_day(FLOOD_DAY)
    first = [n for n, c in enumerate(stub.creates, 1) if c["title"] == mod.DIGEST_TITLE]
    assert len(first) == 1
    closed_id = f"iss-{first[0]}"
    real = stub.graphql

    def graphql(query, variables):
        if "issue(id" in query and variables["id"] == closed_id:
            return {"issue": {"id": closed_id, "state": {"type": "duplicate"}}}
        return real(query, variables)
    stub.graphql = graphql
    code, line = mod.file_alert("[kipi-system] late-detector: a new condition today",
                                now=NOON + 500)
    digests = [c for c in stub.creates if c["title"] == mod.DIGEST_TITLE]
    assert code == 0 and len(digests) == 2, line


def test_exempt_classes_file_after_the_budget_is_gone(stub):
    run_day(FLOOD_DAY + [LATE_SECURITY, LATE_DISK, LATE_SPILL, LATE_DEFER])
    titles = [c["title"] for c in own_tickets(stub)]
    assert any("SECURITY" in t for t in titles), titles
    # RULE-2026-12-13-CONSUMER (ASK-7043): disk-low and spillover splits have
    # no consumer, so they are logged and never filed, budget or not.
    assert not any("disk-janitor" in t for t in titles), titles
    assert not any(t.startswith("spillover ") for t in titles), titles


def test_one_detector_flood_files_two(stub):
    # 2026-09-13 shape: one job, 60 distinct lines in one day.
    flood = [f"[kipi-system] launchd watchdog: com.kipi.job-{chr(97 + i % 26)}"
             f"{chr(97 + i // 26)} is down" for i in range(60)]
    run_day(flood)
    assert len(own_tickets(stub)) == 2


def test_a_failed_create_gives_its_slot_back(stub):
    stub.fail_creates = 3
    run_day(FLOOD_DAY[:3])            # three creates fail, nothing filed
    assert own_tickets(stub) == []
    run_day(FLOOD_DAY[3:] + [f"[/] late-{chr(97 + i)}: x" for i in range(5)],
            start=NOON + 100)
    assert len(own_tickets(stub)) == mod.BUDGET_GLOBAL_PER_DAY


def test_a_new_day_has_a_new_budget(stub):
    run_day(FLOOD_DAY)
    run_day([LATE_SECURITY.replace("5 removed", "6 removed and a sentinel"),
             "[/] brand-new detector: something broke"], start=NOON + 86400)
    assert any("brand-new" in c["title"] for c in own_tickets(stub))


def test_a_repeat_on_an_open_ticket_spends_nothing(stub):
    run_day([FLOOD_DAY[0]] * 20)
    assert len(own_tickets(stub)) == 1
    tally = mod._read_state(mod._budget_key(NOON))
    assert tally.get("global") == 1


def test_a_digested_shape_repeating_is_counted_not_commented(stub):
    run_day(FLOOD_DAY)
    before = len(stub.comments)
    run_day([FLOOD_DAY[-1]] * 5, start=NOON + 200)
    assert len(stub.comments) == before


def test_a_refused_alert_spends_no_global_slot(stub):
    # One detector refused 20 times must not use up the fleet's day: the
    # other detectors still get their tickets after it.
    noisy = [f"[kipi-system] launchd watchdog: com.kipi.job-{chr(97 + i)} is down"
             for i in range(20)]
    others = [f"[/] detector-{chr(97 + i)}: something broke"
              for i in range(mod.BUDGET_GLOBAL_PER_DAY - 2)]
    run_day(noisy + others)
    assert len(own_tickets(stub)) == mod.BUDGET_GLOBAL_PER_DAY


def test_one_detector_in_many_worktrees_is_one_detector(stub):
    # The `[instance]` prefix names a checkout. The same job firing from five
    # worktrees is one detector and gets 2 tickets, not 10.
    # Prefixes as the board shows them for disk-janitor: they differ in WORDS,
    # not only digits, so the digit strip alone does not collapse them.
    prefixes = ["[tmp]", "[/]", "[consulting]", "[kipi-system-ask-4948]",
                "[kipi-system]", "[chief]", "[alice]", "[ask-583]"]
    lines = [f"{p} reviewer: round {chr(97 + n)} of a stuck PR"
             for n, p in enumerate(prefixes)]
    run_day(lines)
    assert len(own_tickets(stub)) == 2


def _replay():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "replay_alert_sustained_rule.py")
    spec = importlib.util.spec_from_file_location("replay_budget", path)
    rep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rep)
    return rep


FIXTURE_30D = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "alert-tickets-30d.json")


def test_the_shipped_caps_hide_no_worked_ticket_in_30_days():
    """The ticket's own check: the real 30-day board, the production predicate.
    At most 1 worked ticket may land in the digest."""
    import json
    rep = _replay()
    with open(FIXTURE_30D, encoding="utf-8") as fh:
        payload = json.load(fh)
    assert len(rep.replay_flood(payload)["worked_lost"]) <= 1


def test_the_replay_can_fail_a_cap_that_hides_work():
    # Negative control: the plan's 10 a day digests 7 worked tickets.
    import json
    rep = _replay()
    with open(FIXTURE_30D, encoding="utf-8") as fh:
        payload = json.load(fh)
    assert len(rep.replay_flood(payload, cap=10)["worked_lost"]) > 1


def test_the_digest_is_labelled_and_routed(stub, monkeypatch):
    # Without a project the digest is unreachable by every checkout (ASK-839);
    # without the labels, the needs-triage query that is its reader misses it.
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "kipi-system")
    run_day(FLOOD_DAY)
    digest = [c for c in stub.creates if c["title"] == mod.DIGEST_TITLE][0]
    assert digest.get("projectId") == "p-kipi"
    assert sorted(digest.get("labelIds") or []) == ["l1", "l2"]


def test_an_unlabelled_digest_says_degraded(stub):
    stub.labels_down = True
    results = run_day(FLOOD_DAY)
    first_digest = [line for _, line in results if line.startswith("digested into")][0]
    assert "DEGRADED" in first_digest


def test_a_queued_alert_that_drains_onto_the_digest_leaves_the_queue(stub):
    stub.fail_creates = 1
    code, line = mod.file_alert("[/] queued-during-outage: it broke", now=NOON)
    assert code == mod.EXIT_FAILED and "queued for retry" in line
    run_day(FLOOD_DAY, start=NOON + 10)          # the budget is now spent
    out = mod.drain_queued_alerts(now=NOON + 500)
    assert out and out[0][0] is True, out
    assert "digested" in out[0][1]
    # Handled for good: a second drain finds nothing to retry.
    assert mod.drain_queued_alerts(now=NOON + 600) == []


def test_the_replay_exit_codes_separate_stale_from_fail():
    import subprocess
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(here, "replay_alert_sustained_rule.py")
    run = lambda *a: subprocess.run([sys.executable, "-I", script, *a],
                                    capture_output=True, text=True).returncode
    assert run("--rule", "flood") == 0                       # default payload: 30d
    assert run("--rule", "flood", "--cap", "10") == 1        # hides work
    assert run("--rule", "flood", "--payload",
               os.path.join(here, "alert-tickets-45d.json")) == 2   # stale


def test_every_digest_line_names_the_digest_ticket(stub):
    # pr-owner records the ticket the sink names, to send one alert per failed
    # write. A digested alert must name the digest, first time and again.
    results = run_day(FLOOD_DAY + [FLOOD_DAY[-1]])
    digest_lines = [line for _, line in results if line.startswith("digested")]
    assert digest_lines
    names = {mod.ticket_named(line) for line in digest_lines}
    assert len(names) == 1 and "" not in names, digest_lines
    # And the narrow regex the drain trusts still refuses them.
    assert not any(mod._FILED_LINE.match(line) for line in digest_lines)


# RULE-2026-12-16-LOUDCAP (ASK-7281). Founder, 2026-12-16, verbatim: "The cap needs to be
# loud. We shouldn't need a new agent to find it." On 2026-12-17 this exact alert (model_gate's
# own text) arrived after the day's 25 were spent and was folded into the digest ticket, so the
# shut critic was found by an agent hours later instead of by its ticket.
LATE_GATE = ("[ask-content-engine-1f824366] model gate (enforce): job critic.judge() "
             "at 400/400 calls today; calls refused")
# Report mode admits every call: nothing stopped, so it stays budgeted.
LATE_GATE_REPORT = ("[ask-content-engine-1f824366] model gate (report): job critic.judge() "
                    "at 400/400 calls today; admitted, report-only until 2026-10-10")


def test_a_model_gate_refusal_files_its_own_ticket_after_the_budget_is_gone(stub):
    run_day(FLOOD_DAY + [LATE_GATE])
    titles = [c["title"] for c in own_tickets(stub)]
    assert any("critic.judge() at 400/400" in t for t in titles), titles
    assert mod.budget_class(LATE_GATE) == "exempt"


def test_negative_control_a_report_mode_gate_line_stays_budgeted():
    assert mod.budget_class(LATE_GATE_REPORT) == "budgeted"


# PR #1266 review, minor 1: model_gate._ledger_error's enforce-mode line refuses EVERY job.
LATE_GATE_LEDGER = ("[ask-content-engine-1f824366] model gate: ledger unusable (OSError); "
                    "mode enforce, refusing calls until it is fixed")
LATE_GATE_LEDGER_REPORT = ("[ask-content-engine-1f824366] model gate: ledger unusable "
                           "(OSError); mode report, admitting calls until it is fixed")


def test_an_unusable_gate_ledger_that_refuses_calls_is_exempt():
    assert mod.budget_class(LATE_GATE_LEDGER) == "exempt"
    assert mod.budget_class(LATE_GATE_LEDGER_REPORT) == "budgeted"


# ---------------------------------------------------------------------------
# ASK-7789 intake lane: the queue-depth term. linear-triage-health.py writes the
# depth file; these tests write a fixture copy into the redirected state dir,
# which is where queue_depth_path() looks once _state_dir is not production.
import datetime as _dt  # noqa: E402
import json as _json  # noqa: E402

BUDGETED = "[kipi-system] late-detector: a new condition today"


def _depth(tmp_path, over: bool, age_h: float = 0.0, open_n: int = 401):
    ts = _dt.datetime.fromtimestamp(NOON - age_h * 3600, _dt.timezone.utc)
    path = tmp_path / "queue-depth.json"
    path.write_text(_json.dumps({
        "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "open_non_held": open_n,
        "line": 150, "over_line": over}), encoding="utf-8")
    return path


@pytest.fixture
def depth_env(stub, monkeypatch):
    monkeypatch.delenv("KIPI_QUEUE_DEPTH_FILE", raising=False)
    return stub


def test_over_the_line_a_budgeted_alert_digests_and_opens_no_ticket(depth_env, tmp_path):
    """Red on main: with the budget unspent, the alert filed its own ticket."""
    _depth(tmp_path, over=True)
    code, line = mod.file_alert(BUDGETED, now=NOON)
    assert code == 0 and line.startswith("digested into"), line
    assert "queue over the line: 401 open non-held, line 150" in line, line
    assert own_tickets(depth_env) == []
    tally = mod._read_state(mod._budget_key(NOON))
    assert int(tally.get("global", 0)) == 0, "a digested alert spent a slot"


def test_over_the_line_exempt_and_security_still_file(depth_env, tmp_path):
    _depth(tmp_path, over=True)
    code, line = mod.file_alert(LATE_SECURITY, now=NOON)
    assert code == 0 and line.startswith("filed "), line


def test_under_the_line_a_budgeted_alert_files(depth_env, tmp_path):
    """Kills the mutant that reads the file's presence instead of over_line."""
    _depth(tmp_path, over=False, open_n=120)
    code, line = mod.file_alert(BUDGETED, now=NOON)
    assert line.startswith("filed "), line


def test_a_stale_depth_file_is_ignored_and_says_so(depth_env, tmp_path, capsys):
    """Fail toward filing: a dead writer must not mute the fleet."""
    _depth(tmp_path, over=True, age_h=mod.QUEUE_DEPTH_MAX_AGE_HOURS + 1)
    code, line = mod.file_alert(BUDGETED, now=NOON)
    assert line.startswith("filed "), line
    assert "h old (limit 6h); judged on the day's budget only" in capsys.readouterr().err


def test_a_missing_depth_file_files_and_says_so(depth_env, capsys):
    code, line = mod.file_alert(BUDGETED, now=NOON)
    assert line.startswith("filed "), line
    assert "missing; judged on the day's budget only" in capsys.readouterr().err


def test_a_test_never_reads_the_live_depth_file(depth_env, tmp_path):
    assert mod.queue_depth_path() == str(tmp_path / "queue-depth.json")
    assert mod.queue_depth_path() != mod.QUEUE_DEPTH_FILE


def test_dry_run_over_the_line_names_the_digest_and_writes_nothing(
        depth_env, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(mod.time, "time", lambda: NOON)
    _depth(tmp_path, over=True)
    before = sorted(p.name for p in tmp_path.iterdir())
    assert mod.main(["alert-to-linear.py", "--dry-run", BUDGETED]) == 0
    out = capsys.readouterr().out
    assert "would digest, opens no ticket (queue over the line" in out, out
    assert depth_env.creates == [] and depth_env.comments == []
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_a_depth_stamp_from_the_future_is_ignored(depth_env, tmp_path):
    """A fixture clock or a skewed writer: unusable, so judged on the budget alone."""
    _depth(tmp_path, over=True, age_h=-1)
    code, line = mod.file_alert(BUDGETED, now=NOON)
    assert line.startswith("filed "), line


# --- THE QUEUE'S OWN ALARMS ARE EXEMPT (ASK-7789, 2026-12-21) ----------------
# Over the line every budgeted alert digests. The depth breach and the yield RED
# were budgeted, so the two lines that say the queue is out of hand went to the
# digest exactly when it was. The lines are built by the producers' own
# functions, so a reworded producer turns this red instead of drifting.
def _producer(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


_lth = _producer("lth_for_budget", "linear-triage-health.py")
_qtw = _producer("qtw_for_budget", "queue-throughput-watch.py")
_M = {"open_non_held": 401, "unrouted": 0, "needs_triage": 0, "oldest_triage_days": 0, "dormant": 0}
DEPTH_BREACH = _lth.build_alert_line(_M, _lth.breaches(_M), [], 14)
YIELD_RED = _qtw.escalation_line([{"stage": "yield"}])


@pytest.mark.parametrize("line", [DEPTH_BREACH, YIELD_RED], ids=["depth-breach", "yield-red"])
def test_over_the_line_the_queue_alarms_still_file(line, depth_env, tmp_path):
    """Red on main: both were class=budgeted and digested over the line."""
    _depth(tmp_path, over=True)
    assert mod.budget_class(line) == "exempt", line
    code, out = mod.file_alert(line, now=NOON)
    assert code == 0 and out.startswith("filed "), out


def test_over_the_line_a_non_work_alert_still_digests(depth_env, tmp_path):
    """The control: the exemption is the two queue alarms, not the whole detector."""
    _depth(tmp_path, over=True)
    other = _lth.build_alert_line({**_M, "open_non_held": 0, "unrouted": 40},
                                  _lth.breaches({**_M, "open_non_held": 0, "unrouted": 40}), [], 14)
    assert mod.budget_class(other) == "budgeted", other
    code, out = mod.file_alert(other, now=NOON)
    assert out.startswith("digested into"), out


def test_a_disk_level_is_not_exempt_any_more():
    """The dead disk entry is gone: no_consumer() refuses a disk level first
    (RULE-2026-12-21-NODISKTICKET), so the budget never saw one."""
    assert mod.budget_class(LATE_DISK) == "budgeted"


@pytest.mark.parametrize("line", [
    "[kipi-system] disk full on the fleet host",
    "[tmp] disk-janitor: internal disk still at 9.0 GB free after cleanup (floor 20 GB)",
], ids=["disk-full", "disk-floor"])
def test_every_dropped_disk_shape_is_refused_before_the_budget(line, stub):
    """PR #1407 review r1: the dropped alternation held "disk full" too. Both shapes
    meet the disk-low route (ticket-producers.json) in no_consumer() first, so the
    exempt list never saw them: they open no ticket, over the line or not."""
    assert "free disk is an environment condition" in mod.no_consumer(line)
    code, out = mod.file_alert(line, now=NOON)
    assert own_tickets(stub) == [] and "refused (no consumer" in out, out


# PR #1405 r5 (finding f from PR #1407's verifier): three widenings of the two
# queue-alarm exempt entries passed every test above. A3 "over the line" alone,
# A6 "open non-held" alone: this real line from ~/.config/kipi/converge-ASK-7200.log
# (2026-12-21) carries both words and is an ordinary converge alert, so it must
# stay budgeted.
CONVERGE_DIGEST_LINE = ("alert-to-linear: digested into ASK-7162 (queue over the line: 359 open non-held, "
                        "line 150): [kipi-system] converge ASK-7200: stopped, no PR after round 1 "
                        "[commit-refused] commit refused by verify, then ...")


def test_the_queue_words_alone_do_not_exempt():
    assert mod.budget_class(CONVERGE_DIGEST_LINE) == "budgeted"


def test_the_yield_exemption_names_its_producer():
    """A4, "the queue stopped shipping" alone: no real line in 14 days carries
    those words without the producer, so the pin is the entry itself. The words
    are exempt only after queue-throughput-watch's own name and ticket."""
    src = mod._BUDGET_EXEMPT.pattern
    assert r"|queue-throughput-watch \(ASK-7755\): the queue stopped shipping" in src
    assert "|the queue stopped shipping" not in src


# A REPEAT ON A LATER DAY LEAVES THE DIGEST (ASK-7789 intake lane, 2026-12-22).
# Real lines, copied from the digest tickets' comments and from PR 1429's
# fan-out fixtures (the 2026-12-18 and 12-19 sections), home paths shortened.
FANOUT_1218 = (
    "lessons-daily fan-out: kipi-update.sh did not update instance ASK_AI_consultant: "
    "ERROR: could not commit q-system sync; verify.sh FAILED (1/5): pytest:q-consult "
    "(3 selected); failing tests: "
    "pipeline/tests/test_whatsapp_alert.py::test_delivered_is_ok_and_the_argv_is_chiefs_enqueue "
    "pipeline/tests/test_kb_contract_census.py::test_planted_variants_are_red[writes-splat-of-stored-key] "
    "pipeline/tests/test_kb_contract_census.py::test_planted_variants_are_red[writes-bare-import-as]")
FANOUT_1219 = (
    "lessons-daily fan-out: kipi-update.sh did not update instance ASK_AI_consultant: "
    "ERROR: could not commit q-system sync; verify.sh FAILED (1/5): pytest:q-consult "
    "(3 selected); failing tests: "
    "pipeline/tests/test_whatsapp_alert.py::test_delivered_is_ok_and_the_argv_is_chiefs_enqueue "
    "pipeline/tests/test_kb_contract_census.py::test_every_allowlist_entry_exists "
    "pipeline/tests/test_kb_contract_census.py::test_the_tree_is_clean")
CRITICAL_STALL = ('critical-stall (ASK-7452): critical ticket ASK-7575 "Amber\'s social ping is a '
                  'code template that sends him to the wrong place" has had no consumer action')
STALL_CHECK = ("[stall-check] stall-check (ASK-3816): 6 item(s) older than p85 with no consumer "
               "action. Consumer: its opener; pr-owner.py (com.kipi.pr-owner) takes it at 48h. "
               "Full list: stall-check.out.log. Record an action with stall-check.py record, "
               "or file the missing consumer.")
STALL_SWEEP = ("[kipi-system] stall-sweep: assafkip/kipi-system PR #1312 review produced no "
               "verdict: the review run was killed before it wrote one, so no caller paged it. "
               "Next step: re-run its review (kipi review 1312 --repo <its checkout> --post).")
CODEX_BACK = ("[kipi-system] reviewer: codex is BACK (PR #682) -- kipi/reviewer-approved is an "
              "independent second opinion again.")
CODEX_DOWN = ("[kipi-wt-7759] reviewer: codex is not producing an independent review (PR #1420): "
              "it exited 1, so the Opus fallback filled the slot and the status is marked "
              "DEGRADED. kipi/codex-approved stops being a second lab's opinion until codex is back.")
DAY = 86400.0


def _over(tmp_path, now):
    """A fresh over-the-line depth stamp for the day `now` falls on."""
    return _depth(tmp_path, over=True, age_h=-(now - NOON) / 3600)


def test_the_fanout_line_is_one_shape_on_both_real_days():
    assert mod.fingerprint(FANOUT_1218) == mod.fingerprint(FANOUT_1219)


def test_a_job_failing_again_the_next_day_files_its_own_ticket(depth_env, tmp_path):
    """Red on main: the 12-19 firing digested again, so the sync failure of
    12-18..21 never reached a builder."""
    _over(tmp_path, NOON)
    code, out = mod.file_alert(FANOUT_1218, now=NOON)
    assert out.startswith("digested into"), out
    _over(tmp_path, NOON + DAY)
    code, out = mod.file_alert(FANOUT_1219, now=NOON + DAY)
    assert code == 0 and out.startswith("filed "), out
    assert len(own_tickets(depth_env)) == 1


def test_the_same_day_repeat_still_digests(depth_env, tmp_path):
    _over(tmp_path, NOON)
    mod.file_alert(FANOUT_1218, now=NOON)
    code, out = mod.file_alert(FANOUT_1219, now=NOON + 600)
    assert "again today, counted" in out, out
    assert own_tickets(depth_env) == []


def test_a_repeat_after_the_window_digests(depth_env, tmp_path):
    later = NOON + (mod.REPEAT_WINDOW_DAYS + 1) * DAY
    _over(tmp_path, NOON)
    mod.file_alert(FANOUT_1218, now=NOON)
    _over(tmp_path, later)
    code, out = mod.file_alert(FANOUT_1219, now=later)
    assert out.startswith("digested into"), out
    edge = NOON + mod.REPEAT_WINDOW_DAYS * DAY
    assert mod.persistent_repeat({"digested_day": mod._budget_day(NOON)}, FANOUT_1219, edge)


def test_the_repeat_window_ends_at_seven_days():
    """In days, not in REPEAT_WINDOW_DAYS: a test written in the constant passes
    whatever the constant is, so 7 changed to 8 survived."""
    first = {"digested_day": mod._budget_day(NOON)}
    assert mod.persistent_repeat(first, FANOUT_1219, NOON + 7 * DAY)
    assert mod.persistent_repeat(first, FANOUT_1219, NOON + 8 * DAY) == ""


def test_a_line_about_an_existing_ticket_stays_in_the_digest(depth_env, tmp_path):
    """47 of the 56 real repeats: the named ticket is already in the queue."""
    _over(tmp_path, NOON)
    mod.file_alert(CRITICAL_STALL, now=NOON)
    _over(tmp_path, NOON + DAY)
    code, out = mod.file_alert(CRITICAL_STALL, now=NOON + DAY)
    assert out.startswith("digested into"), out
    assert own_tickets(depth_env) == []


@pytest.mark.parametrize("line", [STALL_CHECK, STALL_SWEEP], ids=["provenance-id", "pr-number"])
def test_a_provenance_id_or_a_pr_is_not_a_ticket_subject(line):
    assert not mod.names_ticket_subject(line)
    assert mod.names_ticket_subject(CRITICAL_STALL)


def test_the_day_budget_still_bounds_repeats(depth_env, tmp_path):
    """Three repeating shapes of one detector on day 2: two file, one digests."""
    # One detector from three checkouts: the prefix keys the shape, not the detector.
    lines = [STALL_SWEEP.replace("[kipi-system]", p) for p in ("[kipi-system]", "[chief]", "[consulting]")]
    assert len({mod.fingerprint(x) for x in lines}) == 3
    assert len({mod.alert_detector(x) for x in lines}) == 1
    _over(tmp_path, NOON)
    for ln in lines:
        mod.file_alert(ln, now=NOON)
    _over(tmp_path, NOON + DAY)
    outs = [mod.file_alert(ln, now=NOON + DAY)[1] for ln in lines]
    assert [o.split(" ")[0] for o in outs] == ["filed", "filed", "digested"], outs


def test_dry_run_names_the_persistent_repeat(depth_env, tmp_path, capsys, monkeypatch):
    _over(tmp_path, NOON)
    mod.file_alert(FANOUT_1218, now=NOON)
    monkeypatch.setattr(mod.time, "time", lambda: NOON + DAY)
    _over(tmp_path, NOON + DAY)
    before = len(depth_env.creates)
    assert mod.main(["alert-to-linear.py", "--dry-run", FANOUT_1219]) == 0
    out = capsys.readouterr().out
    assert "would file its own ticket (persistent repeat: digested" in out, out
    assert len(depth_env.creates) == before


def test_the_second_reviewer_coming_back_is_not_a_failure(stub):
    """A recovery notice must not leave the digest as a ticket on day 2."""
    assert "second-reviewer-back" in mod.no_consumer(CODEX_BACK)
    # Control: the outage line ends in "until codex is back" and is not refused.
    assert mod.no_consumer(CODEX_DOWN) == ""


def test_an_unreadable_digest_day_is_not_a_repeat():
    """A state file written by another version, or by hand, must not file."""
    assert mod.persistent_repeat({"digested_day": "12/21"}, FANOUT_1219, NOON) == ""
    assert mod.persistent_repeat({}, FANOUT_1219, NOON) == ""

"""queue-throughput-watch.py (ASK-7755): RED when the queue stops shipping, named by stage.

Fixture lines copy the dispatcher's own say() text (kipi-dispatch.sh) with neutral
repo names. The real-log replay over 11-15..12-20 is run by hand (the log names client
repos, and this repo is public); its result is in the PR body.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "queue-throughput-watch.py"
spec = importlib.util.spec_from_file_location("qtw", SCRIPT)
qtw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qtw)

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)
DELIB = qtw.deliberate_checks()


def ts(hours_ago: float) -> str:
    return qtw.iso(NOW - timedelta(hours=hours_ago))


def events(lines):
    out = []
    for h, text in lines:
        out.append((qtw.parse_ts(ts(h)), text))
    return sorted(out)


CREDIT = ("API KEYS: every known key's credit read as exhausted; paused until the "
          "credit resets (file /x/fleet-plan-billing-until)")
NOTHING = "nothing ready (0 ready issue)"
REFUSED_HOOKS = ("preflight REFUSED repo_a (/tmp/repo_a); not entering it -- FAIL hooks: "
                 "hook parity with the skeleton is incomplete: events=Stop")
REFUSED_KILL = ("preflight REFUSED repo_b (/tmp/repo_b); not entering it -- FAIL kill-switch: "
                "/tmp/repo_b/.kipi-no-dispatch is present, this repo is off limits")


def merge(hours_ago, ticket="ask-101", repo="kipi-system", branch=None):
    return {"repo": repo, "number": 1, "branch": branch or f"sana/{ticket}", "mergedAt": ts(hours_ago)}


def test_zero_merges_in_6h_under_a_credit_pause_is_red_naming_credit():
    ev = events([(h, CREDIT) for h in range(0, 8)] + [(30, "dispatched ASK-101 (confirmed running)")])
    rep = qtw.evaluate(ev, qtw.worker_merges([merge(7)], ev), NOW, DELIB)
    assert rep["status"] == "RED"
    assert [r["item"] for r in rep["red"]] == ["global:credit"]
    assert rep["worker_merges"] == 0


def test_a_worker_merge_in_the_window_is_green_even_with_pause_lines():
    ev = events([(h, CREDIT) for h in range(0, 3)] + [(20, "dispatched ASK-101 (confirmed running)")])
    rep = qtw.evaluate(ev, qtw.worker_merges([merge(2)], ev), NOW, DELIB)
    assert rep["status"] == "GREEN", rep["red"]
    assert rep["worker_merges"] == 1


def test_an_idle_queue_with_nothing_ready_is_green():
    ev = events([(h, NOTHING) for h in range(0, 6)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert rep["status"] == "GREEN"


def test_no_dispatcher_line_in_the_window_is_red_dispatcher_silent():
    ev = events([(10, NOTHING)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert [r["item"] for r in rep["red"]] == ["global:dispatcher-silent"]


def test_dispatched_with_no_merge_is_red_after_dispatch():
    ev = events([(4, "dispatched ASK-102 (confirmed running)"), (1, NOTHING)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert [r["item"] for r in rep["red"]] == ["global:after-dispatch"]


def test_only_a_dispatched_bare_worker_branch_counts_as_a_worker_merge():
    ev = events([(20, "dispatched ASK-101 (confirmed running)")])
    prs = [merge(1, "ask-101"),                       # worker: counted
           merge(1, "ask-101", branch="sana/ask-101-fix"),  # session suffix
           merge(1, "ask-999")]                       # never dispatched
    assert [m["ticket"] for m in qtw.worker_merges(prs, ev)] == ["ASK-101"]


def test_a_repo_refused_on_hooks_for_6h_is_red_and_a_kill_switch_is_a_pause():
    lines = [(h / 4, REFUSED_HOOKS) for h in range(0, 30)]   # every 15 min for 7.25h
    lines += [(h / 4, REFUSED_KILL) for h in range(0, 30)]
    lines += [(1, "dispatched ASK-101 (confirmed running)")]
    ev = events(lines)
    rep = qtw.evaluate(ev, qtw.worker_merges([merge(0.5)], ev), NOW, DELIB)
    assert [r["item"] for r in rep["red"]] == ["repo:repo_a:hooks"]
    assert [p["repo"] for p in rep["pauses"]] == ["repo_b"]


def test_a_repo_entered_after_refusals_is_not_red():
    lines = [(h / 4 + 2, REFUSED_HOOKS) for h in range(0, 30)]
    lines += [(1, "entering repo_a (/tmp/repo_a) -- cleared preflight, gh scoped to its own remote"),
              (0.5, NOTHING)]
    rep = qtw.evaluate(events(lines), [], NOW, DELIB)
    assert rep["red"] == []


def _run(tmp_path, *extra, env_extra=None):
    log = tmp_path / "dispatch.log"
    # The live run reads the real clock, so these lines are timed from it.
    now = datetime.now(timezone.utc)
    log.write_text("".join(f"{qtw.iso(now - timedelta(hours=h))} {CREDIT}\n" for h in range(0, 8)))
    merges = tmp_path / "merges.json"
    merges.write_text("[]")
    wlog = tmp_path / "linear-worker.log"
    wlog.write_text("")
    env = dict(os.environ, KIPI_DISPATCH_LOG=str(log), KIPI_WORKER_LOG=str(wlog),
               KIPI_THROUGHPUT_STATE_DIR=str(tmp_path / "state"), **(env_extra or {}))
    return subprocess.run([sys.executable, str(SCRIPT), "run", "--merges", str(merges), *extra],
                          capture_output=True, text=True, env=env)


def test_a_dry_run_writes_a_receipt_and_never_consumes_the_escalation(tmp_path):
    # PR #1319 r1 major 2: a dry run that wrote state.json made the next --apply run
    # see its RED as old news and file nothing.
    first = _run(tmp_path)
    assert first.returncode == 1, first.stdout + first.stderr
    second = _run(tmp_path)
    rows = [json.loads(x) for x in (tmp_path / "state" / "receipts.jsonl").read_text().splitlines()]
    assert second.returncode == 1
    assert [r["new_red"] for r in rows] == [["global:credit"], ["global:credit"]]
    assert not (tmp_path / "state" / "state.json").exists()
    assert json.loads((tmp_path / "state" / "latest.json").read_text())["status"] == "RED"


def test_the_linear_line_names_stages_never_a_repo():
    # PR #1319 r1 blocker: dispatch.log names client repos.
    line = qtw.escalation_line([
        {"item": "repo:client_x:hooks", "stage": "preflight:hooks"},
        {"item": "repo:client_y:hooks", "stage": "preflight:hooks"},
        {"item": "global:credit", "stage": "credit"}])
    assert "client_x" not in line and "client_y" not in line
    assert "preflight:hooks in 2 repo(s)" in line and "credit. Repair: spend" in line


def test_apply_with_a_fixture_is_refused(tmp_path):
    assert _run(tmp_path, "--apply").returncode == 2


def test_run_under_pytest_without_a_state_dir_is_refused(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "KIPI_THROUGHPUT_STATE_DIR"}
    env["PYTEST_CURRENT_TEST"] = "x"
    env["KIPI_DISPATCH_LOG"] = str(tmp_path / "none.log")
    proc = subprocess.run([sys.executable, str(SCRIPT), "run"], capture_output=True, text=True, env=env)
    assert proc.returncode == 2
    assert "refused under pytest" in proc.stderr


# ---------------------------------------------------------------- yield (ASK-7755 reopen)
# The watcher said GREEN at 10:57 AM PT on 2026-12-21, 2h39m into a build outage where
# every run ended "no PR" or "NOT ATTEMPTED" (Bedrock refused each request). Merges
# from PRs approved BEFORE the outage kept the merge rule green. These lines copy the
# shapes converge.sh writes into linear-worker.log, with neutral ticket numbers.

def wline(minutes_ago: float, text: str) -> str:
    return f"{qtw.iso(NOW - timedelta(minutes=minutes_ago))} {text}\n"


def done_pr(n):
    return (f"converge[ASK-{n}] DONE exit-1: PR #{n} verdict 'APPROVE' after 1 round(s). "
            "Auto-merge is armed -- GitHub merges it once every required check is green.")


def no_pr(n):
    return (f"converge[ASK-{n}] STOP exit-7: no PR on sana/ask-{n} after round 1 (worker rc=0). "
            "Sana could not open one; see /x/linear-worker.log")


def not_attempted(n):
    return (f"converge[ASK-{n}] ASK-{n} was NOT ATTEMPTED: the runner itself was unavailable, "
            "which is a condition of the machine and not of this issue.")


def run_failed(n):
    """The shape converge.sh writes since ASK-7748: every no-PR STOP carries a Reason."""
    return (f"converge[ASK-{n}] STOP exit-7: no PR on sana/ask-{n} after round 1 (worker rc=1). "
            "Reason [run-failed]: the runner exited 1. Next: retry; see /x/linear-worker.log")


def braked(n):
    return (f"converge[ASK-{n}] ASK-{n} was NOT ATTEMPTED: the usage breaker is holding this bot, "
            "so the round did no work by design. No attempt is charged and nobody is paged")


def test_the_usage_brake_is_not_a_fault_and_not_a_run(tmp_path):
    # PR #1359 r2 major: the breaker files its own ticket; this must not page "runner down".
    lines = [wline(50 - i, braked(i)) for i in range(12)]
    ends = run_ends(tmp_path, lines)
    assert {e["cls"] for e in ends} == {"braked"}
    assert _yield_items(qtw.evaluate([], [], NOW, DELIB, ends=ends)) == []


def test_refusals_and_done_runs_are_not_counted_against_yield(tmp_path):
    lines = [wline(200 - i * 10, done_pr(100 + i)) for i in range(3)]
    lines += [wline(150 - i * 5, f"converge[ASK-{200 + i}] ASK-{200 + i} was REFUSED by the worker") for i in range(20)]
    rep = qtw.evaluate([], [], NOW, DELIB, ends=run_ends(tmp_path, lines))
    assert _yield_items(rep) == []


def test_the_current_no_pr_shape_is_a_named_fault_with_a_repair(tmp_path):
    ends = run_ends(tmp_path, [wline(5 - i, run_failed(i)) for i in range(3)])
    rep = qtw.evaluate([], [], NOW, DELIB, ends=ends)
    assert _yield_items(rep) == ["fault:run-failed"]
    assert "no named repair" not in qtw.escalation_line(
        [r for r in rep["red"] if r["item"] == "fault:run-failed"])


def _yield_items(rep):
    """The yield rules' items only (an empty dispatch fixture also reads dispatcher-silent)."""
    return [r["item"] for r in rep["red"] if r["item"] == "global:yield" or r["item"].startswith("fault:")]


def run_ends(tmp_path, lines):
    log = tmp_path / "linear-worker.log"
    log.write_text("".join(lines))
    return qtw.read_run_ends(str(log), NOW - timedelta(days=2))


def test_run_end_lines_are_classified(tmp_path):
    ends = run_ends(tmp_path, [
        wline(50, done_pr(1)), wline(40, no_pr(2)), wline(30, not_attempted(3)),
        wline(20, f"converge[ASK-4] DONE exit-0: ASK-4 verified already done by the worker (no diff, no PR)"),
        wline(10, f"converge[ASK-5] STOP exit-7: no PR on sana/ask-5 after round 1 (worker rc=0). "
                  "Reason [refused-spec]: refused by the worker"),
        wline(9, "converge[ASK-6] round 1/3 dispatching Sana")])
    assert [(e["ticket"], e["cls"]) for e in ends] == [
        ("ASK-1", "pr"), ("ASK-2", "no-pr"), ("ASK-3", "runner-unavailable"),
        ("ASK-4", "done-no-pr"), ("ASK-5", "refused")]


def test_a_refusal_and_its_stop_line_are_one_run(tmp_path):
    ends = run_ends(tmp_path, [
        wline(10, "converge[ASK-5] ASK-5 was REFUSED by the worker and left no PR."),
        wline(9.99, "converge[ASK-5] STOP exit-7: no PR on sana/ask-5 after round 1 (worker rc=0). "
                    "Reason [refused-spec]: refused")])
    assert len(ends) == 1


def test_fewer_than_3_pr_runs_of_the_last_10_is_red(tmp_path):
    lines = [wline(200 - i * 10, done_pr(100 + i)) for i in range(2)]
    lines += [wline(150 - i * 10, run_failed(200 + i)) for i in range(8)]
    ends = run_ends(tmp_path, lines)
    rep = qtw.evaluate([], [], NOW, DELIB, ends=ends)
    assert "global:yield" in [r["item"] for r in rep["red"]]
    assert rep["status"] == "RED"


def test_3_pr_runs_of_the_last_10_is_green_on_yield(tmp_path):
    lines = [wline(200 - i * 10, done_pr(100 + i)) for i in range(3)]
    lines += [wline(150 - i * 10, run_failed(200 + i)) for i in range(7)]
    rep = qtw.evaluate([], [], NOW, DELIB, ends=run_ends(tmp_path, lines))
    assert "global:yield" not in [r["item"] for r in rep["red"]]


def test_yield_needs_10_finished_runs(tmp_path):
    lines = [wline(100 - i * 10, run_failed(200 + i)) for i in range(9)]
    rep = qtw.evaluate([], [], NOW, DELIB, ends=run_ends(tmp_path, lines))
    assert "global:yield" not in [r["item"] for r in rep["red"]]


def test_one_fault_class_on_3_tickets_inside_an_hour_is_red(tmp_path):
    ends = run_ends(tmp_path, [wline(5, no_pr(1)), wline(4, no_pr(2)), wline(3, no_pr(3))])
    rep = qtw.evaluate([], [], NOW, DELIB, ends=ends)
    assert [r["item"] for r in rep["red"] if r["item"].startswith("fault:")] == ["fault:no-pr"]


def test_the_same_ticket_three_times_is_not_three_tickets(tmp_path):
    ends = run_ends(tmp_path, [wline(30, no_pr(1)), wline(20, no_pr(1)), wline(10, no_pr(2))])
    rep = qtw.evaluate([], [], NOW, DELIB, ends=ends)
    assert not [r for r in rep["red"] if r["item"].startswith("fault:")]


def test_faults_spread_over_more_than_an_hour_are_not_red(tmp_path):
    ends = run_ends(tmp_path, [wline(70, no_pr(1)), wline(30, no_pr(2)), wline(10, no_pr(3))])
    rep = qtw.evaluate([], [], NOW, DELIB, ends=ends)
    assert not [r for r in rep["red"] if r["item"].startswith("fault:")]


def test_refusals_are_not_a_fault_class(tmp_path):
    ends = run_ends(tmp_path, [
        wline(5 - i, f"converge[ASK-{i}] ASK-{i} was REFUSED by the worker") for i in range(3)])
    rep = qtw.evaluate([], [], NOW, DELIB, ends=ends)
    assert not [r for r in rep["red"] if r["item"].startswith("fault:")]


def test_the_outage_shape_goes_red_inside_its_first_hour(tmp_path):
    """2026-12-21 16:18-16:57 UTC, the first 40 minutes of the Bedrock outage, in order."""
    lines = [wline(45, done_pr(1)), wline(43, not_attempted(2)), wline(41, no_pr(3)),
             wline(40, no_pr(4)), wline(38, no_pr(5)), wline(37, no_pr(6))]
    rep = qtw.evaluate([], [], NOW, DELIB, ends=run_ends(tmp_path, lines))
    assert rep["status"] == "RED"
    assert "fault:no-pr" in [r["item"] for r in rep["red"]]


def test_a_red_is_merged_into_the_depth_file(tmp_path):
    depth = tmp_path / "queue-depth.json"
    depth.write_text(json.dumps({"ts": "2026-12-06T11:00:00Z", "open_non_held": 90, "breach_reasons": []}))
    qtw.record_depth({"status": "RED", "at": qtw.iso(NOW),
                      "red": [{"item": "fault:no-pr", "why": "no-pr on 3 tickets in 1h"}]}, str(depth))
    d = json.loads(depth.read_text())
    assert d["watch"] == "RED" and "no-pr on 3 tickets" in d["watch_reason"]
    assert d["open_non_held"] == 90 and d["ts"] == "2026-12-06T11:00:00Z"
    qtw.record_depth({"status": "GREEN", "at": qtw.iso(NOW), "red": []}, str(depth))
    assert json.loads(depth.read_text())["watch"] == "GREEN"


def test_run_under_pytest_without_a_worker_log_fixture_is_refused(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "KIPI_WORKER_LOG"}
    env.update(PYTEST_CURRENT_TEST="x", KIPI_DISPATCH_LOG=str(tmp_path / "none.log"),
               KIPI_THROUGHPUT_STATE_DIR=str(tmp_path / "state"))
    proc = subprocess.run([sys.executable, str(SCRIPT), "run"], capture_output=True, text=True, env=env)
    assert proc.returncode == 2 and "refused under pytest" in proc.stderr


def test_a_depth_write_that_fails_makes_the_run_incomplete(tmp_path):
    # PR #1359 r1 major: a failed write only warned, so a GREEN run hid a stale file.
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    incomplete = []
    qtw.publish_depth({"status": "GREEN", "at": qtw.iso(NOW), "red": []}, incomplete,
                      str(blocker / "queue-depth.json"))
    assert incomplete and "depth file not written" in incomplete[0]


def test_a_fault_class_with_no_table_entry_still_names_where_to_look():
    line = qtw.escalation_line([{"item": "fault:exit-9", "stage": "fault:exit-9"}])
    assert "linear-alert-triage.py" in line and "linear-worker.log" in line


# ---------------------------------------------------------------- one line per stop, and a repair (ASK-7974)
# The real run ends and worker merges of 2026-12-24, 05:52 to 16:00 UTC, tickets renumbered.
# "HHMMSS:ticket:class". The old alarm filed three tickets in this span: 07:53, 13:57, 15:59.
REAL_ENDS = """
051855:27:refused 052040:12:pr 052737:28:done-no-pr 052805:29:pr 052844:30:pr 053206:23:pr 053423:31:pr
053814:6:exit-5 054847:32:pr 063050:6:exit-5 063201:25:exit-5 063640:14:pr 063835:25:runner-unavailable
063842:33:runner-unavailable 064416:34:runner-unavailable 064454:3:runner-unavailable 064817:35:no-verdict
064843:36:done-no-pr 065906:37:run-failed 072937:34:exit-5 073217:38:pr 073353:39:pr 073401:35:exit-5
073524:25:exit-5 073710:37:run-failed 074338:40:refused 074412:6:exit-5 075145:3:runner-unavailable
075338:33:runner-unavailable 075450:41:runner-unavailable 075714:1:runner-unavailable 075744:42:no-verdict
080314:43:runner-unavailable 080348:37:runner-unavailable 080446:44:runner-unavailable
081033:45:runner-unavailable 081501:35:runner-unavailable 082212:45:pr 083526:42:pr 084202:44:unrecorded
084639:15:exit-5 085813:40:exit-5 090011:18:ci-red 090736:37:pr 091004:18:ci-red 091233:46:done-no-pr
091804:1:refused 091835:43:pr 092626:35:pr 093226:40:pr 093305:3:runner-unavailable 093949:11:exit-5
095012:25:pr 095614:47:done-no-pr 100129:48:pr 100913:49:done-no-pr 101425:50:pr 102702:37:pr
103853:51:done-no-pr 104159:8:runner-unavailable 104816:52:pr 104957:53:done-no-pr 105443:40:pr
105815:54:pr 110307:37:exit-5 113926:55:done-no-pr 114509:56:refused 115209:57:pr 115744:58:ci-red
115959:59:ci-red 120247:60:pr 120300:61:runner-unavailable 120911:62:run-failed 121019:58:ci-red
121212:11:exit-5 121545:60:exit-5 121640:59:ci-red 122247:57:pr 123301:11:exit-5 123532:63:refused
124419:11:exit-5 124436:64:exit-2 124952:60:pr 125030:65:done-no-pr 125104:66:exit-2 130359:60:exit-5
132100:67:exit-2 134138:68:done-no-pr 134853:69:done-no-pr 135122:70:done-no-pr 135825:71:pr
135907:62:exit-2 135922:72:exit-2 141357:11:pr 141650:73:runner-unavailable 142042:73:runner-unavailable
142221:74:no-verdict 142336:75:done-no-pr 143624:67:runner-unavailable 145022:61:exit-2
145355:76:done-no-pr 150021:72:exit-5 150050:62:exit-5 150152:77:done-no-pr 150323:66:exit-5
151620:78:exit-5 154422:61:pr
""".split()
REAL_MERGES = "0158 0224 0243 0353 0410 0433 0435 0532 0534 0549 0607 0706 0732 0733 0837 0842 0933 0934 1000 1001 1034 1406".split()
REAL_RUNS = "05:52:23 07:53:33 09:55:00 11:56:00 13:57:20 15:59:00".split()


def _at(clock: str) -> datetime:
    clock = clock.replace(":", "").ljust(6, "0")
    return datetime.strptime("20261224" + clock, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


class Alarm:
    """act() over a run of reports, with the job starts and the sent lines recorded."""

    def __init__(self, send_rc=0, start_rc=0):
        self.state, self.sent, self.started = {}, [], []
        self.send_rc, self.start_rc = send_rc, start_rc

    def _start(self, job):
        self.started.append(job)
        return self.start_rc

    def _send(self, line):
        self.sent.append(line)
        return self.send_rc

    def run(self, *red, merges=5, apply=True, incomplete=()):
        rows = [r if isinstance(r, dict) else {"item": r, "stage": r.removeprefix("global:"), "why": "w"}
                for r in red]
        report = {"red": rows, "worker_merges": merges, "at": "2026-12-24T00:00:00Z"}
        new = qtw.act(report, self.state, apply, list(incomplete), self._start, self._send)
        if new is not None:
            self.state = new
        return report


def test_the_three_real_alarms_are_two_stops_and_each_starts_the_cap_ladder():
    ends = [{"at": _at(c), "ticket": f"ASK-{t}", "cls": cls}
            for c, t, cls in (row.split(":") for row in REAL_ENDS)]
    merges = [{"repo": "kipi-system", "at": _at(c)} for c in REAL_MERGES]
    dispatched = [(_at(f"{h:02d}30"), "dispatched ASK-1 (confirmed running)") for h in range(0, 16)]
    alarm, said_at = Alarm(), []
    for clock in REAL_RUNS:
        rep = qtw.evaluate(dispatched, merges, _at(clock), DELIB, ends=ends)
        before = len(alarm.sent), len(alarm.started)
        alarm.run(*rep["red"], merges=rep["worker_merges"])
        if len(alarm.sent) > before[0]:
            said_at.append(clock)
        assert bool(rep["red"]) == (len(alarm.started) > before[1]), clock
    # 07:53 and 13:57 are two stops (GREEN at 09:55 and 11:56). 15:59 is the 13:57 stop,
    # still on: the old alarm filed it again when the fault class crossed its own bar.
    assert said_at == ["07:53:33", "13:57:20"]
    assert set(alarm.started) == {"com.kipi.cap-ladder"} and len(alarm.started) == 3
    for line in alarm.sent:
        assert "Started com.kipi.cap-ladder: cap-ladder.py" in line
        assert "stopped shipping at its normal rate (" in line, "merges landed, so it did not stop"


def test_a_new_cause_inside_one_stop_starts_its_repair_and_says_nothing():
    alarm = Alarm()
    alarm.run("fault:exit-5")
    alarm.run("fault:exit-5", "fault:ci-red")
    assert len(alarm.sent) == 1
    assert alarm.started == ["com.kipi.cap-ladder", "com.kipi.cap-ladder", "com.kipi.dispatch"]


def test_a_stop_is_said_again_only_after_the_queue_shipped():
    alarm = Alarm()
    for red in (["global:yield"], ["fault:no-pr"], ["global:yield"], [], ["global:yield"]):
        alarm.run(*red)
    assert len(alarm.sent) == 2


def test_a_slow_queue_that_stops_is_news_and_a_stop_that_eases_is_not():
    alarm = Alarm()
    alarm.run("global:yield")
    alarm.run("global:disk-floor", merges=0)
    alarm.run("global:yield")
    alarm.run("global:disk-floor", merges=0)
    assert len(alarm.sent) == 2
    assert "stopped shipping at its normal rate" in alarm.sent[0]
    assert "stopped shipping (0 worker merges in 6h)" in alarm.sent[1]


def test_a_refused_repo_is_its_own_stop_and_is_named_by_stage_only():
    alarm = Alarm()
    repo = {"item": "repo:client_x:hooks", "stage": "preflight:hooks", "why": "client_x refused on hooks for 7h"}
    alarm.run("global:yield")
    alarm.run("global:yield", repo)
    alarm.run("global:yield", repo)
    assert len(alarm.sent) == 2
    assert "preflight:hooks in 1 repo(s)" in alarm.sent[1] and "client_x" not in alarm.sent[1]


def test_the_state_file_from_before_the_level_holds_its_open_stop():
    alarm = Alarm()
    alarm.state = {"red_items": ["global:yield", "fault:exit-5"], "at": "2026-12-24T20:02:23Z"}
    alarm.run("global:yield")
    assert alarm.sent == []


def test_every_known_cause_starts_its_own_repair_and_the_job_exists():
    want = {"disk-floor": "com.kipi.disk-janitor-floor", "stale-checkout": "com.kipi.dispatch",
            "dispatcher-silent": "com.kipi.dispatch", "after-dispatch": "com.kipi.cap-ladder",
            "fault:exit-5": "com.kipi.cap-ladder", "fault:exit-2": "com.kipi.cap-ladder",
            "fault:ci-red": "com.kipi.dispatch", "fault:no-verdict": "com.kipi.dispatch"}
    assert qtw.REPAIR_JOB == want
    root = SCRIPT.parents[3]
    for stage, job in want.items():
        assert stage in qtw.REPAIR
        assert list(root.rglob(f"{job}.plist*")), job


def test_an_unknown_cause_names_sanas_triage_and_starts_nothing():
    alarm = Alarm()
    alarm.run("fault:never-seen")
    assert alarm.started == []
    assert "linear-alert-triage.py, Sana's triage" in alarm.sent[0]


def test_a_job_that_did_not_start_is_said_and_goes_to_triage():
    alarm = Alarm(start_rc=113)
    alarm.run("fault:exit-5")
    assert "com.kipi.cap-ladder did NOT start (rc 113), linear-alert-triage.py takes it" in alarm.sent[0]
    assert "Started" not in alarm.sent[0]


def test_a_dry_or_incomplete_run_starts_nothing_and_says_nothing():
    for kw in ({"apply": False}, {"incomplete": ["gh pr list x: rc 1"]}):
        alarm = Alarm()
        rep = alarm.run("fault:exit-5", **kw)
        assert (alarm.started, alarm.sent, alarm.state) == ([], [], {})
        assert rep["said"] == ["fault:exit-5"]


def test_a_line_that_did_not_land_is_said_again():
    alarm = Alarm(send_rc=3)
    alarm.run("fault:exit-5")
    alarm.run("fault:exit-5")
    assert len(alarm.sent) == 2 and alarm.state == {}


def test_yield_names_the_class_that_leads_and_a_tie_names_none():
    def stage(*classes):
        ends = [{"at": NOW - timedelta(minutes=100 - i), "ticket": f"ASK-{i}", "cls": c}
                for i, c in enumerate(classes)]
        return [r["stage"] for r in qtw.yield_red(ends, NOW) if r["item"] == "global:yield"]
    assert stage(*["pr"] * 2, *["exit-2"] * 5, *["ci-red"] * 3) == ["fault:exit-2"]
    assert stage(*["exit-2"] * 5, *["ci-red"] * 5) == ["yield"]


def test_a_red_ci_and_a_dead_review_are_two_classes(tmp_path):
    ends = run_ends(tmp_path, [
        wline(20, "converge[ASK-1] STOP exit-7: PR #1 was not reviewed because CI is red on 1d7b24b3d30d: "
                  "validate: PLAN_RESULT: failure. Fix CI; the next push gets a review."),
        wline(10, "converge[ASK-2] STOP exit-7: PR #2 has no verdict after round 1 -- the review died or "
                  "timed out. Re-run: kipi review 2 --issue ASK-2 --post")])
    assert [e["cls"] for e in ends] == ["ci-red", "no-verdict"]


def test_no_job_starts_from_a_test():
    assert qtw.start_job("com.kipi.does-not-exist") == 127

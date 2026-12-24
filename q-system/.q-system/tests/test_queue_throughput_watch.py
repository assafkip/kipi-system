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
PAUSED_HOME = ("home repo kipi-system (/tmp/home) is paused by .kipi-no-dispatch; "
               "not entering it -- PACER usage pause")
PACER_PAUSED = ("repo_c (/tmp/repo_c) is paused by the pacer's usage pause; "
                "the routed build bills Claude, not entering it")
CAP_SKIP = "skip: 5 converge run(s) live, cap 3"
NO_KEY = "API KEYS: no key (slot primary) -- nothing can run until that is fixed"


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


def test_a_kill_switch_pause_is_deliberate_and_never_red():
    # PR #1319 opus re-review major 2: these stops fell into global:after-dispatch.
    lines = [(h / 4, PAUSED_HOME) for h in range(0, 24)]
    lines += [(h / 4, REFUSED_KILL) for h in range(0, 24)]
    rep = qtw.evaluate(events(lines), [], NOW, DELIB)
    assert rep["red"] == [], rep["red"]
    assert rep["status"] == "GREEN"
    assert rep["stage_lines"]["kill-switch"] == 48
    assert [p["repo"] for p in rep["pauses"]] == ["kipi-system", "repo_b"]


def test_a_pacer_pause_is_also_a_deliberate_pause():
    ev = events([(h / 4, PACER_PAUSED) for h in range(0, 24)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert rep["red"] == [], rep["red"]
    assert rep["stage_lines"]["kill-switch"] == 24


def test_a_target_repo_pacer_pause_is_listed_with_its_repo():
    ev = events([(h / 4, PACER_PAUSED) for h in range(0, 24)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert rep["status"] == "GREEN"
    assert [p["repo"] for p in rep["pauses"]] == ["repo_c"]
    assert rep["pauses"][0]["check"] == "kill-switch"
    assert rep["repos"]["repo_c"]["check"] == "kill-switch"
    assert rep["repos"]["repo_c"]["refused_since"] is not None


def test_a_concurrency_cap_skip_names_capacity_not_after_dispatch():
    ev = events([(h / 4, CAP_SKIP) for h in range(0, 24)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert [r["item"] for r in rep["red"]] == ["global:concurrency-cap"]
    assert "stall-check" not in qtw.escalation_line(rep["red"])


def test_a_current_concurrency_cap_is_not_masked_by_an_older_nothing_ready():
    # PR #1515 review major 2: the capacity stop happened now; the idle line is 5h old.
    ev = events([(5, NOTHING), (1 / 60, CAP_SKIP)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert [r["item"] for r in rep["red"]] == ["global:concurrency-cap"]


def test_a_later_nothing_ready_supersedes_an_older_concurrency_cap():
    # The inverse: the queue drained after the capacity stop, so it is idle, not stalled.
    ev = events([(5, CAP_SKIP), (1 / 60, NOTHING)])
    rep = qtw.evaluate(ev, [], NOW, DELIB)
    assert rep["red"] == [], rep["red"]
    assert rep["status"] == "GREEN"


def test_a_missing_api_key_names_its_own_hard_stage():
    lines = [(h / 4, NO_KEY) for h in range(0, 24)] + [(1, NOTHING)]
    rep = qtw.evaluate(events(lines), [], NOW, DELIB)
    assert [r["item"] for r in rep["red"]] == ["global:api-key"]
    assert "fleet_api_key.py" in qtw.escalation_line(rep["red"])


def test_every_dispatcher_stage_has_a_named_repair():
    missing = [name for name, _, _ in qtw.STAGES if name not in qtw.REPAIR]
    assert missing == [], missing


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


def test_state_advances_only_on_a_live_complete_run_whose_filing_landed():
    red = [{"item": "global:credit"}]
    assert qtw.advance_state(red, True, [], 0) is True
    assert qtw.advance_state(red, True, [], 3) is False      # filing failed: retry next run
    assert qtw.advance_state(red, False, [], None) is False  # dry run
    assert qtw.advance_state([], False, [], None) is False   # a dry run never writes state
    assert qtw.advance_state(red, True, ["gh rc 1"], None) is False
    assert qtw.advance_state([], True, [], None) is True     # nothing new: remember GREEN


def test_an_incomplete_read_never_files():
    # PR #1319 r1 major 3: a failed gh read can hide the window's only merges.
    red = [{"item": "global:after-dispatch"}]
    assert qtw.should_file(red, True, ["gh pr list x: rc 1"]) is False
    assert qtw.should_file(red, True, []) is True
    assert qtw.should_file(red, False, []) is False


def test_the_linear_line_names_stages_never_a_repo():
    # PR #1319 r1 blocker: dispatch.log names client repos.
    line = qtw.escalation_line([
        {"item": "repo:client_x:hooks", "stage": "preflight:hooks"},
        {"item": "repo:client_y:hooks", "stage": "preflight:hooks"},
        {"item": "global:credit", "stage": "credit"}])
    assert "client_x" not in line and "client_y" not in line
    assert "preflight:hooks in 2 repo(s)" in line and "credit (" in line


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
    line = qtw.escalation_line([{"item": "fault:exit-5", "stage": "fault:exit-5"}])
    assert "no named repair" not in line and "linear-worker.log" in line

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
    env = dict(os.environ, KIPI_DISPATCH_LOG=str(log),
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

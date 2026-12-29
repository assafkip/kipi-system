#!/usr/bin/env python3
"""stall-check.py and triage-liveness.py, red/green on real captured output (ASK-3816).

RED FIRST. On main neither script exists, so every case here fails on behaviour.

FIXTURES ARE REAL. fixtures/stall-check/ is the slimmed output of
`stall-check.py run --dump-raw` against live gh and Linear on 2026-12-11 (titles and
descriptions never kept; CAPTURE.json says when), and the live alert-triage
heartbeat ledger from the same day: 6 starved passes in a row, queue 587. On that
capture PR ASK_AI_consultant#845 is open 21h, CONFLICTING, no commit since: the
exact stall the ticket was reopened for.

NEGATIVE SELF-TESTS. Each red case has its green twin on the same data: #845 with a
fresh recorded action is not listed; a stale action does not clear it; the
heartbeat ledger with one written decision on the last row is alive.

NEVER A LIVE PATH. Every run points KIPI_STALL_CHECK_STATE and KIPI_HEARTBEAT_DIR at
tmp_path, and --apply refuses under a fixture and under pytest (tested).
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import types

import pytest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
FIX = HERE / "fixtures" / "stall-check"
CHECK = SCRIPTS / "stall-check.py"
LIVE = SCRIPTS / "triage-liveness.py"
CAPTURED_AT = json.loads((FIX / "CAPTURE.json").read_text())["captured_at"]
PR845 = "assafkip/ASK_AI_consultant#845"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _env(tmp_path, **extra):
    env = dict(os.environ, KIPI_STALL_CHECK_STATE=str(tmp_path / "state"),
               KIPI_HEARTBEAT_DIR=str(tmp_path / "hb"), KIPI_STALL_CHECK_NOW=CAPTURED_AT,
               # The lanes dir too (PR #1103 review r1, minor 2): stall-check reads
               # markers now, and the founder's live lanes turned a green run red.
               KIPI_LANES_DIR=str(tmp_path / "lanes"),
               # The worker log too (ASK-7556): never the founder's live log. The
               # private result file follows the same seam (ASK-7920 review).
               KIPI_STALL_CHECK_WORKER_LOG=str(tmp_path / "worker.log"),
               KIPI_STALL_CHECK_WORKER_RESULTS=str(tmp_path / "worker-results.log"))
    env.pop("PYTEST_CURRENT_TEST", None)
    env.update(extra)
    return env


def _run(script, args, env):
    return subprocess.run([sys.executable, str(script), *args], capture_output=True,
                          text=True, env=env, timeout=60)


def _check(tmp_path, fixture=FIX, **extra):
    return _run(CHECK, ["run", "--fixture", str(fixture)], _env(tmp_path, **extra))


# --------------------------------------------------------------------------- stall-check

# Named literally, twice on purpose. verify_select.py maps a staged fixture to the
# test that spells its filename; built at runtime, they sent the commit door to the
# full suite. And *.jsonl is gitignored: the heartbeat capture was silently left
# out of the first commit, so this asserts every capture is a tracked file.
FIXTURE_FILES = (
    "CAPTURE.json",
    "assafkip__ASK_AI_consultant.merged.json",
    "assafkip__ASK_AI_consultant.open.json",
    "assafkip__kipi-system.merged.json",
    "assafkip__kipi-system.open.json",
    "linear.issues.json",
    "heartbeat.linear-alert-triage.txt",
)


def test_every_capture_is_present_and_tracked():
    for name in FIXTURE_FILES:
        assert (FIX / name).is_file(), name
        ignored = subprocess.run(["git", "check-ignore", "-q", str(FIX / name)],
                                 cwd=HERE, capture_output=True)
        assert ignored.returncode != 0, f"{name} is gitignored"


def test_real_capture_flags_the_conflicting_pr_with_its_opener(tmp_path):
    proc = _check(tmp_path)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "p85 assafkip/kipi-system: 2.9h" in proc.stdout
    assert "p85 assafkip/ASK_AI_consultant: 1.0h" in proc.stdout
    line = next(l for l in proc.stdout.splitlines() if PR845 in l)
    assert line.startswith("STALLED pr ")
    assert "[CONFLICTING branch sana/ask-6351]" in line
    # Under 48h pr-owner leaves it to the opener; the line must say so.
    assert "its opener" in line and "pr-owner.py" in line


def test_fresh_recorded_action_clears_the_item(tmp_path):
    rec = _run(CHECK, ["record", "--item", PR845, "--consumer", "sana",
                       "--action", "rebased onto main"], _env(tmp_path))
    assert rec.returncode == 0, rec.stderr
    proc = _check(tmp_path)
    assert PR845 not in proc.stdout


def test_stale_recorded_action_does_not_clear(tmp_path):
    # Recorded 9h before capture: past the bar (1.0h) and past two runs (8h).
    rec = _run(CHECK, ["record", "--item", PR845, "--consumer", "sana", "--action", "x"],
               _env(tmp_path, KIPI_STALL_CHECK_NOW="2026-12-11T08:00:00Z"))
    assert rec.returncode == 0
    assert PR845 in _check(tmp_path).stdout


def test_torn_ledger_line_is_skipped_not_fatal(tmp_path):
    _run(CHECK, ["record", "--item", PR845, "--consumer", "s", "--action", "x"],
         _env(tmp_path))
    with (tmp_path / "state" / "actions.jsonl").open("a") as fh:
        fh.write('{"item": "torn\n')
    proc = _check(tmp_path)
    assert proc.returncode in (0, 1) and PR845 not in proc.stdout


def test_under_three_merged_prs_is_incomplete_not_clean(tmp_path):
    fx = tmp_path / "fx"
    shutil.copytree(FIX, fx)
    for f in fx.glob("*.merged.json"):
        f.write_text(json.dumps(json.loads(f.read_text())[:2]))
    proc = _check(tmp_path, fixture=fx)
    assert proc.returncode == 9
    assert "fewer than 3 merged PRs" in proc.stderr


def test_apply_refused_with_fixture(tmp_path):
    proc = _run(CHECK, ["run", "--fixture", str(FIX), "--apply"], _env(tmp_path))
    assert proc.returncode == 2 and "refused" in proc.stderr


# --------------------------------------------------------------------------- ASK-7556

def _worker_log(runs, refusals=()):
    """10 run-result rows inside CAPTURED_AT's 4h window; check + WARN per refusal."""
    lines = []
    for n, pr in enumerate(runs):
        lines.append(f"2026-12-11T16:{n:02d}:00Z run-result ASK-{7000 + n} "
                     f"session=none pr={pr}")
    for n, check in enumerate(refusals):
        ts = f"2026-12-11T16:{30 + n:02d}:00Z"
        lines.append(f"🥊 {check}: refusing the commit")
        lines.append(f"{ts} WARN: ASK-{8000 + n}: the commit of the runner's edits was "
                     f"refused (see /tmp/linear-worker.log); edits left in /tmp/ASK-{8000 + n}")
    return "\n".join(lines) + "\n"


def _fixture_with_log(tmp_path, log_text, console_text=""):
    """The worker's private file carries its result and refusal rows. The
    console is tee'd output, so a build can print the same text there;
    stall-check must read only the private file (ASK-7920 review)."""
    fx = tmp_path / "fx"
    shutil.copytree(FIX, fx)
    (fx / "linear-worker-results.log").write_text(log_text)
    (fx / "linear-worker.log").write_text(log_text + console_text)
    return fx


def _mutant(old, new):
    src = CHECK.read_text()
    assert old in src
    ns = {"__name__": "stall_check_mutant", "__file__": str(CHECK)}
    exec(compile(src.replace(old, new, 1), str(CHECK), "exec"), ns)
    return ns


def test_consumer_fixture_prints_one_line_with_the_dominant_reason(tmp_path):
    log = _worker_log(["none"] * 8 + ["123", "124"], ["linear-identity"] * 6)
    proc = _check(tmp_path, fixture=_fixture_with_log(tmp_path, log))
    lines = [l for l in proc.stdout.splitlines() if "CONSUMER-FAILING" in l]
    assert len(lines) == 1, proc.stdout + proc.stderr
    assert "linear-identity" in lines[0] and "6" in lines[0], lines[0]
    assert proc.stdout.index("CONSUMER-FAILING") < proc.stdout.index("STALLED"), proc.stdout


def test_two_pr_none_in_ten_prints_no_consumer_line(tmp_path):
    log = _worker_log(["none"] * 2 + ["123"] * 8)
    proc = _check(tmp_path, fixture=_fixture_with_log(tmp_path, log))
    assert "CONSUMER-FAILING" not in proc.stdout, proc.stdout + proc.stderr


def test_consumer_only_dry_run_exits_red(tmp_path):
    # Review r2 major: an unattended dry run must distinguish detection from a
    # clean run even when the consumer is the only thing failing.
    fx = _fixture_with_log(tmp_path, _worker_log(["none"] * 8 + ["123", "124"]))
    for path in fx.glob("*.open.json"):
        path.write_text("[]")
    (fx / "linear.issues.json").write_text("[]")
    proc = _check(tmp_path, fixture=fx)
    assert "CONSUMER-FAILING" in proc.stdout, proc.stdout + proc.stderr
    assert "STALLED" not in proc.stdout, proc.stdout + proc.stderr
    assert proc.returncode == 1, proc.stdout + proc.stderr


def test_consumer_only_dry_run_exit_mutant(tmp_path, monkeypatch):
    fx = _fixture_with_log(tmp_path, _worker_log(["none"] * 8 + ["123", "124"]))
    for path in fx.glob("*.open.json"):
        path.write_text("[]")
    (fx / "linear.issues.json").write_text("[]")
    for key in ("KIPI_STALL_CHECK_STATE", "KIPI_HEARTBEAT_DIR", "KIPI_LANES_DIR"):
        monkeypatch.setenv(key, str(tmp_path / key))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", CAPTURED_AT)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    mut = _mutant("(stalled or failure or drifted) and not args.apply",
                  "stalled and not args.apply")
    args = types.SimpleNamespace(fixture=str(fx), apply=False, repo=None, dump_raw=None)
    assert mut["cmd_run"](args) == 0, "the consumer-only exit mutant survived"


def test_idle_and_verified_noops_are_not_consumer_failures(tmp_path):
    sc = _load("stall_check_idle_results", CHECK)
    log = tmp_path / "worker.log"
    log.write_text(
        "2026-12-11T16:00:00Z run-result none session=none pr=idle\n"
        "2026-12-11T16:01:00Z run-result ASK-7000 session=none pr=already-done\n"
        "2026-12-11T16:02:00Z run-result ASK-7001 session=none pr=refused-capability\n"
        "2026-12-11T16:03:00Z run-result ASK-7002 session=none pr=commit-refused\n"
        "2026-12-11T16:04:00Z run-result ASK-7003 session=none pr=123\n"
        "2026-12-11T16:05:00Z run-result ASK-7004 session=none pr=refused-scope\n"
        "2026-12-11T16:06:00Z run-result ASK-7005 session=none pr=env-halt\n")
    out = sc.read_worker_outcomes(log, sc._ts("2026-12-11T16:30:00Z"), log)
    # idle is a run of the worker but not a picked ticket: it counts toward the
    # activity floor, not the failure numerator. The key is absent at zero, so
    # the capability-declared exact-shape reader is unchanged.
    assert out == {"runs": 7, "pr_none": 1, "idle": 1, "refusals": 0, "checks": {}}, out
    assert sc.consumer_failure(out) is None


def test_idle_rows_do_not_enter_the_failure_ratio(tmp_path):
    sc = _load("stall_check_idle_ratio", CHECK)
    log = tmp_path / "worker.log"
    log.write_text(
        "".join(f"2026-12-11T16:{n:02d}:00Z run-result none session=none pr=idle\n"
                for n in range(8))
        + "".join(f"2026-12-11T16:{n + 8:02d}:00Z run-result ASK-{n} session=none "
                  f"pr={'none' if n < 7 else 100 + n}\n"
                  for n in range(12)))
    out = sc.read_worker_outcomes(log, sc._ts("2026-12-11T16:30:00Z"), log)
    assert out["runs"] == 20 and out["idle"] == 8 and out["pr_none"] == 7, out
    failure = sc.consumer_failure(out)
    assert failure["reason"] == "pr=none" and failure["reason_count"] == 7, failure
    assert failure["ticket_runs"] == 12, failure
    # One mutant for the denominator decision: putting idle back into the
    # failed share hides a worker that failed most tickets it picked.
    mut = _mutant('ticket_runs = runs - outcome.get("idle", 0)', "ticket_runs = runs")
    assert mut["consumer_failure"](out) is None, "the idle-denominator mutant survived"


def test_idle_rows_do_not_satisfy_the_activity_floor(tmp_path):
    sc = _load("stall_check_idle_floor", CHECK)
    log = tmp_path / "worker.log"
    # Nine dispatch ticks found no eligible ticket, then one picked ticket timed
    # out. One tolerated failure must not page on a window the idle ticks made
    # look busy (ASK-7920 review round 2).
    log.write_text(
        "2026-12-11T16:00:00Z run-result ASK-7000 session=none pr=timeout\n"
        + "".join(f"2026-12-11T16:{n + 1:02d}:00Z run-result none session=none pr=idle\n"
                  for n in range(9)))
    out = sc.read_worker_outcomes(log, sc._ts("2026-12-11T16:30:00Z"), log)
    assert out["runs"] == 10 and out["idle"] == 9 and out["pr_none"] == 1, out
    assert sc.consumer_failure(out) is None
    # One mutant for the floor decision: the idle rows satisfy the floor again.
    mut = _mutant("ticket_runs >= CONSUMER_MIN_RUNS", "runs >= CONSUMER_MIN_RUNS")
    assert mut["consumer_failure"](out)["reason"] == "pr=none", \
        "the idle-floor mutant survived"


def test_idle_classification_mutant_is_killed(tmp_path):
    sc = _load("stall_check_idle_mutant", CHECK)
    log = tmp_path / "worker.log"
    log.write_text(
        "2026-12-11T16:00:00Z run-result none session=none pr=idle\n"
        "2026-12-11T16:01:00Z run-result ASK-7000 session=none pr=already-done\n"
        "2026-12-11T16:02:00Z run-result ASK-7001 session=none pr=commit-refused\n")
    now = sc._ts("2026-12-11T16:30:00Z")
    assert sc.read_worker_outcomes(log, now, log)["idle"] == 1
    mut = _mutant('if result == "idle":', "if False:")
    assert mut["read_worker_outcomes"](log, now, log).get("idle", 0) == 0, \
        "the idle-is-not-counted mutant survived"


def test_run_results_and_refusals_come_from_the_private_file_not_the_console(tmp_path):
    sc = _load("stall_check_result_source", CHECK)
    console = tmp_path / "linear-worker.log"
    private = tmp_path / "linear-worker-results.log"
    row = "2026-12-11T16:00:00Z run-result ASK-7000 session=none pr=none\n"
    refusal = ("🥊 verify: verify.sh failed on the STAGED snapshot\n"
               "2026-12-11T16:01:00Z WARN: ASK-7000: the commit was refused; "
               "edits left in /tmp/ASK-7000\n")
    # The worker tees its rows to the console and appends them to the private
    # file; a build in the same run prints the same text again. Only the
    # private rows are the worker's.
    console.write_text(row + row + refusal + refusal)
    private.write_text(row + refusal)
    now = sc._ts("2026-12-11T16:30:00Z")
    assert sc.read_worker_outcomes(console, now, private) == {
        "runs": 1, "pr_none": 1, "refusals": 1, "checks": {"verify": 1}}, \
        "console rows counted"
    # One mutant for the source decision: putting the console back as the
    # refusal source counts the build's copy too.
    mut = _mutant("(results_path, True, True),",
                  "(results_path, True, False), (path, False, True),")
    out = mut["read_worker_outcomes"](console, now, private)
    assert out["refusals"] == 2 and out["checks"] == {"verify": 2}, out


def test_console_only_refusal_lines_are_not_worker_refusals(tmp_path):
    forged = ("🥊 verify: verify.sh failed on the STAGED snapshot\n"
              "2026-12-11T16:01:00Z WARN: ASK-9999: the commit was refused; "
              "edits left in /tmp/ASK-9999\n")
    fx = _fixture_with_log(tmp_path, _worker_log(["123"] * 10), console_text=forged)
    proc = _check(tmp_path, fixture=fx)
    assert "CONSUMER-FAILING" not in proc.stdout, proc.stdout + proc.stderr


def test_fixture_console_rows_are_not_worker_results(tmp_path):
    fx = _fixture_with_log(tmp_path, "")
    (fx / "linear-worker.log").write_text(
        "".join(f"2026-12-11T16:{n:02d}:00Z run-result ASK-{n} session=none pr=none\n"
                for n in range(10)))
    proc = _check(tmp_path, fixture=fx)
    assert "CONSUMER-FAILING" not in proc.stdout, proc.stdout + proc.stderr


def test_private_result_source_mutant_is_killed(tmp_path):
    sc = _load("stall_check_result_source_mutant", CHECK)
    console = tmp_path / "linear-worker.log"
    private = tmp_path / "linear-worker-results.log"
    row = "2026-12-11T16:00:00Z run-result ASK-7000 session=none pr=none\n"
    console.write_text(row)
    private.write_text("")
    now = sc._ts("2026-12-11T16:30:00Z")
    assert sc.read_worker_outcomes(console, now, private)["runs"] == 0
    mut = _mutant(
        "(results_path, True, True),)",
        "(path, True, False), (path, False, True))")
    assert mut["read_worker_outcomes"](console, now, private)["runs"] == 1, \
        "the console-source mutant survived"


def test_worker_results_path_mutant_is_killed(tmp_path):
    sc = _load("stall_check_results_path_mutant", CHECK)
    fx = tmp_path / "fx"
    fx.mkdir()
    assert sc.worker_results_for(fx).name == "linear-worker-results.log"
    mut = _mutant("return fixture / CONSUMER_RESULTS_NAME",
                  "return fixture / CONSUMER_LOG_NAME")
    assert mut["worker_results_for"](fx).name == "linear-worker.log", \
        "the console-path mutant survived"


def test_an_unknown_result_fails_closed_and_its_mutant_is_killed(tmp_path):
    sc = _load("stall_check_unknown_result", CHECK)
    log = tmp_path / "worker.log"
    log.write_text(
        "2026-12-11T16:00:00Z run-result ASK-7000 session=none pr=some-future-result\n")
    now = sc._ts("2026-12-11T16:30:00Z")
    assert sc.read_worker_outcomes(log, now, log)["pr_none"] == 1
    mut = _mutant("if not result.isdigit() and result not in NON_FAILURE_RESULTS:",
                  "if False:")
    assert mut["read_worker_outcomes"](log, now, log)["pr_none"] == 0, \
        "the unknown-result fail-closed mutant survived"


def test_consumer_ratio_boundaries_and_mutants():
    sc = _load("stall_check_consumer_ratio", CHECK)
    half = {"runs": 10, "pr_none": 5, "refusals": 0, "checks": {}}
    assert sc.consumer_failure(half) is None
    assert sc.consumer_failure(dict(half, pr_none=6))["reason"] == "pr=none"
    assert sc.consumer_failure({"runs": 9, "pr_none": 9, "refusals": 0,
                                "checks": {}}) is None
    # One mutant per decision point: exactly half, and the 10-run floor.
    over = _mutant('outcome["pr_none"] * 2 > ticket_runs',
                   'outcome["pr_none"] * 2 >= ticket_runs')
    assert over["consumer_failure"](half) is not None, "the 5-of-10 mutant survived"
    floor = _mutant("CONSUMER_MIN_RUNS = 10", "CONSUMER_MIN_RUNS = 9")
    assert floor["consumer_failure"]({"runs": 9, "pr_none": 9, "refusals": 0,
                                      "checks": {}}) is not None, "the 9-run mutant survived"


def test_refusal_majority_is_independent_and_needs_most_lines():
    sc = _load("stall_check_consumer_refusals", CHECK)
    split = {"runs": 10, "pr_none": 0, "refusals": 6,
             "checks": {"linear-identity": 3, "verify": 3}}
    assert sc.consumer_failure(split) is None
    majority = {"runs": 10, "pr_none": 0, "refusals": 6,
                "checks": {"linear-identity": 4, "verify": 2}}
    failure = sc.consumer_failure(majority)
    assert failure["reason"] == "linear-identity" and failure["reason_count"] == 4
    mut = _mutant("top_n * 2 > refusals", "top_n > 0")
    assert mut["consumer_failure"](split) is not None, "the any-check mutant survived"


def test_recovered_refusal_is_not_an_edits_left_in_line(tmp_path):
    # ASK-7777 rework: the worker logs "uncommitted edits await closeout" when
    # the commit is refused. A refusal that the rework pass repaired is a healthy
    # run; counting it filed a CRITICAL consumer alert on one refusal in 4h.
    sc = _load("stall_check_recovered_refusal", CHECK)
    log = tmp_path / "worker.log"
    now = sc._ts("2026-12-11T16:30:00Z")
    log.write_text(
        "2026-12-11T16:00:00Z run-result ASK-7000 session=none pr=123\n"
        "🥊 verify: verify.sh failed on the STAGED snapshot\n"
        "2026-12-11T16:00:01Z WARN: ASK-811: the commit of the runner's edits was "
        "refused (commit refused by verify; see /tmp/linear-worker.log); "
        "uncommitted edits await closeout in /tmp/ASK-811\n"
        "2026-12-11T16:00:02Z ASK-811: the worker committed the runner's edits: "
        "Ergo build edits, committed by the worker after one rework pass\n")
    out = sc.read_worker_outcomes(log, now, log)
    assert out["refusals"] == 0 and out["checks"] == {}, out
    assert sc.consumer_failure(out) is None

    log.write_text(
        "🥊 verify: verify.sh failed on the STAGED snapshot\n"
        "2026-12-11T16:00:01Z WARN: ASK-811: could not stash uncommitted edits "
        "after commit refused by verify; edits left in /tmp/ASK-811\n")
    out = sc.read_worker_outcomes(log, now, log)
    assert out["refusals"] == 1 and out["checks"] == {"verify": 1}, out
    assert sc.consumer_failure(out)["reason"] == "verify"


def _refused_for_good(sc, ident, why, minute=5):
    """The worker's own line, built from the mark it sources; tee writes it twice."""
    line = (f"2026-12-11T16:{minute:02d}:00Z {ident}: {sc.REFUSED_FINAL_MARK}: {why}; uncommitted "
            f"edits kept on refs/kipi/refused/{ident}/20261211T160500Z, tree is clean\n")
    return line + line


def test_final_refusals_are_counted_per_check_and_ticket(tmp_path):
    # ASK-7872: 34 builds were refused for good in 2 days and this reader saw 0,
    # because the worker wrote one phrase and the reader looked for another.
    sc = _load("stall_check_final_refusal", CHECK)
    now = sc._ts("2026-12-11T16:30:00Z")
    log = tmp_path / "linear-worker.log"
    twice = "commit refused by verify, then after one rework pass commit refused by pytest"

    log.write_text(_refused_for_good(sc, "ASK-1", twice) + _refused_for_good(sc, "ASK-1", twice, 6)
                   + _refused_for_good(sc, "ASK-2", "commit refused by pytest,verify"))
    out = sc.read_worker_outcomes(log, now)
    assert out["refused"] == {"pytest": 2, "verify": 1}, out
    assert sc.consumer_failure(out) is None, "two tickets are below the floor"

    with log.open("a") as fh:
        fh.write(_refused_for_good(sc, "ASK-3", "commit refused by pytest"))
    failure = sc.consumer_failure(sc.read_worker_outcomes(log, now))
    assert failure["reason"] == "pytest" and failure["reason_count"] == 3, failure
    assert "3 tickets had their commit refused for good by pytest" in sc.consumer_message(failure)

    log.write_text(_refused_for_good(
        sc, "ASK-4", "commit refused by a pre-commit hook (no lefthook summary)"))
    assert sc.read_worker_outcomes(log, now)["refused"] == {"a pre-commit hook": 1}

    later = sc._ts("2026-12-11T23:30:00Z")
    assert "refused" not in sc.read_worker_outcomes(log, later), "outside the window"


def test_the_refusal_mark_is_the_one_the_worker_writes():
    sc = _load("stall_check_mark", CHECK)
    worker = (CHECK.parent / "linear-worker.sh").read_text()
    assert '. "$SCRIPT_DIR/no-pr-reason-lib.sh"' in worker
    assert worker.count("$issue: $REFUSED_FINAL_MARK: $reason; ") == 2
    assert sc.REFUSED_FINAL_MARK not in worker, "a second hand-typed copy of the mark"


def test_pr_none_only_failure_is_not_attributed_to_a_minority_check():
    # Review r2 minor: a named check without a majority is not the reason.
    sc = _load("stall_check_consumer_reason", CHECK)
    outcome = {"runs": 10, "pr_none": 8, "refusals": 4, "checks": {"verify": 1}}
    failure = sc.consumer_failure(outcome)
    assert (failure["reason"], failure["reason_count"]) == ("pr=none", 8)
    assert sc.consumer_detail(failure) == "8 of 10 runs ended pr=none"
    mut = _mutant("if majority_bad else", "if top else")
    assert mut["consumer_failure"](outcome)["reason"] == "verify", \
        "the minority-check attribution mutant survived"


def test_consumer_alert_ratio_is_over_picked_ticket_runs():
    # Review round 2 minor: the alert prints the population the >50% decision
    # used, not the raw run-result rows with idle ticks mixed in.
    sc = _load("stall_check_consumer_alert_population", CHECK)
    outcome = {"runs": 30, "pr_none": 6, "idle": 20, "refusals": 0, "checks": {}}
    failure = sc.consumer_failure(outcome)
    assert sc.consumer_detail(failure) == "6 of 10 runs ended pr=none"
    assert failure["ticket_runs"] == 10, failure
    assert "6 of 30 runs" not in sc.consumer_message(failure)
    # One mutant for the reported denominator.
    mut = _mutant("failure['ticket_runs']", "failure['runs']")
    assert mut["consumer_detail"](failure) == "6 of 30 runs ended pr=none", \
        "the raw-runs denominator mutant survived"


def test_consumer_alert_dedupes_on_the_refusing_check(monkeypatch):
    sc = _load("stall_check_consumer_fp", CHECK)
    a2l = _load("alert_to_linear_consumer_fp", SCRIPTS / "alert-to-linear.py")
    sent = []

    class Done:
        returncode = 0

    monkeypatch.setattr(sc.subprocess, "run",
                        lambda argv, env=None: sent.append(argv[-1]) or Done())
    base = {"runs": 10, "pr_none": 8, "refusals": 6, "refusal_count": 6}
    sc.notify_consumer(dict(base, reason="linear-identity", reason_count=6))
    sc.notify_consumer(dict(base, runs=12, pr_none=10, refusals=9,
                            reason="linear-identity", reason_count=9))
    sc.notify_consumer(dict(base, refusals=2, reason="verify", reason_count=2))
    assert len(sent) == 3
    assert len({a2l.fingerprint(m) for m in sent}) == 2, sent


def test_p85_is_nearest_rank_and_needs_three():
    sc = _load("stall_check_p85", CHECK)
    assert sc.p85(list(range(1, 21))) == 17
    assert sc.p85([1.0, 2.0]) is None


def _merged(hours):
    return [{"createdAt": "2026-12-01T00:00:00Z",
             "mergedAt": f"2026-12-01T{h:02d}:00:00Z"} for h in hours]


def test_decide_commit_floor_and_branch_rules():
    sc = _load("stall_check_decide", CHECK)
    now = sc._ts("2026-12-11T12:00:00Z")
    pr_old = {"number": 1, "createdAt": "2026-12-11T00:00:00Z", "headRefName": "sana/ask-77",
              "commits": [{"committedDate": "2026-12-11T11:30:00Z"}]}
    pr_stuck = {"number": 2, "createdAt": "2026-12-11T00:00:00Z", "headRefName": "x",
                "commits": [{"committedDate": "2026-12-11T00:00:00Z"}]}
    repos = {"o/r": (_merged([1, 1, 2]), [pr_old, pr_stuck])}
    alert = "<!-- kipi-alert-fingerprint: z -->"
    issues = [
        {"identifier": "ASK-77", "createdAt": "2026-12-01T00:00:00Z",
         "startedAt": "2026-12-05T00:00:00Z", "state": {"type": "started"}},
        {"identifier": "ASK-78", "createdAt": "2026-12-01T00:00:00Z",
         "startedAt": "2026-12-05T00:00:00Z", "state": {"type": "started"}},
        {"identifier": "ASK-80", "createdAt": "2026-12-11T09:00:00Z", "description": alert,
         "state": {"type": "backlog"}, "labels": {"nodes": [{"name": "needs-triage"}]}},
        {"identifier": "ASK-81", "createdAt": "2026-12-09T00:00:00Z", "description": alert,
         "state": {"type": "backlog"}, "labels": {"nodes": [{"name": "needs-triage"}]}},
    ]
    stalled, bars = sc.decide(repos, issues, {}, now, {})
    got = {r["item"]: r for r in stalled}
    assert bars["o/r"] == 2.0
    assert "o/r#1" not in got            # commit 30m ago is an action
    assert "o/r#2" in got                # no commit in 12h is not
    assert "ASK-77" not in got           # its PR branch moved inside the bar
    assert "ASK-78" in got and got["ASK-78"]["consumer"] == sc.CONSUMER_STARTED
    assert "ASK-80" not in got           # 3h old alert, under two triage runs
    assert "ASK-81" in got and got["ASK-81"]["consumer"] == sc.CONSUMER_ALERT
    assert got["ASK-81"]["bar_h"] == 4


def test_notify_one_line_per_consumer_with_ids(monkeypatch):
    sc = _load("stall_check_notify", CHECK)
    sent = []

    class Done:
        returncode = 0

    monkeypatch.setattr(sc.subprocess, "run",
                        lambda argv, env=None: sent.append((argv[-1], env)) or Done())
    rows = [{"item": f"ASK-{n}", "consumer": sc.CONSUMER_ALERT} for n in range(20)]
    rows.append({"item": PR845, "consumer": sc.CONSUMER_PR})
    assert sc.notify(rows) == 0
    assert len(sent) == 2
    alert = next(m for m, _ in sent if sc.CONSUMER_ALERT in m)
    assert "ASK-14/" in alert and "ASK-15" not in alert and "(+5 more)" in alert
    assert all(env["KIPI_NOTIFY_LABEL"] == "stall-check" for _, env in sent)


def test_notify_counts_no_key_as_not_filed(monkeypatch):
    sc = _load("stall_check_notify_rc3", CHECK)

    class NoKey:
        returncode = 3

    monkeypatch.setattr(sc.subprocess, "run", lambda argv, env=None: NoKey())
    assert sc.notify([{"item": "ASK-1", "consumer": sc.CONSUMER_ALERT}]) == 1


def test_one_consumer_is_one_ticket_at_any_size(monkeypatch):
    """Review r1 major 3, pinned against alert-to-linear's REAL fingerprint()."""
    sc = _load("stall_check_fp", CHECK)
    a2l = _load("alert_to_linear_fp", SCRIPTS / "alert-to-linear.py")
    sent = []

    class Done:
        returncode = 0

    monkeypatch.setattr(sc.subprocess, "run",
                        lambda argv, env=None: sent.append(argv[-1]) or Done())
    for n in (1, 6, 7, 15, 16, 640):
        sc.notify([{"item": f"ASK-{i}", "consumer": sc.CONSUMER_STARTED} for i in range(n)])
    # Two young PRs in two repos with two branches: one consumer, one line.
    sc.notify([{"item": "o/a#1", "consumer": sc.CONSUMER_PR_YOUNG},
               {"item": "o/b#2", "consumer": sc.CONSUMER_PR_YOUNG}])
    sc.notify([{"item": "o/a#9", "consumer": sc.CONSUMER_PR_YOUNG}])
    work = {a2l.fingerprint(m) for m in sent if sc.CONSUMER_STARTED in m}
    young = {a2l.fingerprint(m) for m in sent if sc.CONSUMER_PR_YOUNG in m}
    assert len(work) == 1, sent
    assert len(young) == 1, sent
    assert work != young


def _apply_run(monkeypatch, tmp_path, notify_failures, drift=([], [])):
    sc = _load(f"stall_check_apply_{notify_failures}", CHECK)
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", CAPTURED_AT)
    monkeypatch.setenv("KIPI_STALL_CHECK_WORKER_LOG", str(tmp_path / "worker.log"))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sc, "read_repo", lambda repo, fx: _fixture_repo(repo))
    monkeypatch.setattr(sc, "read_issues", lambda fx: json.loads(
        (FIX / "linear.issues.json").read_text()))
    monkeypatch.setattr(sc, "notify", lambda rows: notify_failures)
    monkeypatch.setattr(sc, "schedule_drift", lambda apply: drift)
    return sc.main(["run", "--apply"])


def _fixture_repo(repo):
    slug = repo.replace("/", "__")
    return (json.loads((FIX / f"{slug}.merged.json").read_text()),
            json.loads((FIX / f"{slug}.open.json").read_text()))


def test_apply_exits_0_when_every_line_is_filed(monkeypatch, tmp_path):
    """Review r1 major 1: a filed run is a working run, or two watchdogs page on it."""
    assert _apply_run(monkeypatch, tmp_path, notify_failures=0) == 0


def test_apply_exits_9_when_a_line_could_not_be_filed(monkeypatch, tmp_path):
    assert _apply_run(monkeypatch, tmp_path, notify_failures=1) == 9


class _Health:
    """fleet-health's plist seams: one pinned, one shared and one disabled job all drifted."""

    def __init__(self, heals=True):
        self.heals, self.asked = heals, None

    def _disabled_labels(self):
        return {"com.kipi.off"}

    def plist_drift_findings(self):
        return [{"subject": s, "title": f"installed job drifted: {s}", "body": "x"}
                for s in ("com.kipi.pinned", "com.kipi.shared", "com.kipi.off")]

    def heal_plist_drift(self, found):
        self.asked = [f["subject"] for f in found]
        if self.heals:
            return [], self.asked
        return [dict(f, body="x\n\n## Not healed\nit was running") for f in found], []


def test_a_merged_schedule_nobody_installed_is_reinstalled_or_red():
    """ASK-7914: three plists changed on main while launchd kept the nightly ones."""
    sc, pins = _load("stall_check_schedule", CHECK), {"com.kipi.pinned", "com.kipi.off"}
    fh = _Health()
    lines, left = sc.schedule_drift(True, fh, pins)
    assert fh.asked == ["com.kipi.pinned"] and left == [] and "REINSTALLED com.kipi.pinned" in lines[0]
    fh = _Health()
    lines, left = sc.schedule_drift(False, fh, pins)
    assert fh.asked is None and left == ["com.kipi.pinned"], "a dry run reinstalls nothing"
    lines, left = sc.schedule_drift(True, _Health(heals=False), pins)
    assert left == ["com.kipi.pinned"] and "it was running" in lines[0]
    with pytest.raises(RuntimeError, match="refused under pytest"):
        sc.schedule_drift(True)


def test_a_schedule_that_stays_wrong_fails_the_run(monkeypatch, tmp_path):
    assert _apply_run(monkeypatch, tmp_path, 0, drift=(["SCHEDULE-DRIFT x"], ["x"])) == 9


def test_a_dry_run_schedule_read_failure_is_incomplete(monkeypatch, tmp_path, capsys):
    sc = _load("stall_check_schedule_unread", CHECK)
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", CAPTURED_AT)
    monkeypatch.setenv("KIPI_STALL_CHECK_WORKER_LOG", str(tmp_path / "worker.log"))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sc, "read_repo", lambda repo, fixture: ([], []))
    monkeypatch.setattr(sc, "read_issues", lambda fixture: [])
    monkeypatch.setattr(sc, "load_hold_table", lambda: {})
    monkeypatch.setattr(sc, "lane_holder", lambda: None)
    monkeypatch.setattr(sc, "decide", lambda *a, **k: ([], {"o/r": 1.0}))
    monkeypatch.setattr(sc, "worker_log_for", lambda fixture: None)
    monkeypatch.setattr(sc, "read_worker_outcomes", lambda *a: {})
    monkeypatch.setattr(sc, "consumer_failure", lambda _: None)

    def unread(apply):
        raise OSError("simulated plist read failure")

    monkeypatch.setattr(sc, "schedule_drift", unread)
    args = types.SimpleNamespace(fixture=None, apply=False, repo=["o/r"], dump_raw=None)
    assert sc.cmd_run(args) == sc.EXIT_INCOMPLETE
    assert "stall-check: 0 stalled, 1 incomplete read(s)" in capsys.readouterr().out


def test_a_dry_run_unrenderable_schedule_is_incomplete(monkeypatch, tmp_path, capsys):
    sc = _load("stall_check_schedule_unrenderable", CHECK)
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", CAPTURED_AT)
    monkeypatch.setenv("KIPI_STALL_CHECK_WORKER_LOG", str(tmp_path / "worker.log"))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sc, "read_repo", lambda repo, fixture: ([], []))
    monkeypatch.setattr(sc, "read_issues", lambda fixture: [])
    monkeypatch.setattr(sc, "load_hold_table", lambda: {})
    monkeypatch.setattr(sc, "lane_holder", lambda: None)
    monkeypatch.setattr(sc, "decide", lambda *a, **k: ([], {"o/r": 1.0}))
    monkeypatch.setattr(sc, "worker_log_for", lambda fixture: None)
    monkeypatch.setattr(sc, "read_worker_outcomes", lambda *a: {})
    monkeypatch.setattr(sc, "consumer_failure", lambda _: None)
    finding = sc._fleet_health()._unrenderable("com.kipi.pinned", "simulated render failure")

    class Health:
        def _disabled_labels(self):
            return set()

        def plist_drift_findings(self):
            return [finding]

        def heal_plist_drift(self, found):
            return found, []

    real_drift = sc.schedule_drift
    monkeypatch.setattr(sc, "schedule_drift",
                        lambda apply: real_drift(apply, Health(), {"com.kipi.pinned"}))
    args = types.SimpleNamespace(fixture=None, apply=False, repo=["o/r"], dump_raw=None)
    assert sc.cmd_run(args) == sc.EXIT_INCOMPLETE
    out = capsys.readouterr().out
    assert "stall-check: 0 stalled, 1 incomplete read(s)" in out
    assert "SCHEDULE-DRIFT com.kipi.pinned--unrenderable" in out


def test_recorded_action_survives_the_next_scheduled_run(tmp_path):
    """Review r1 minor 5: the remedy the filed line names must clear the next run."""
    rec = _run(CHECK, ["record", "--item", "ASK-6171", "--consumer", "sana",
                       "--action", "x"], _env(tmp_path, KIPI_STALL_CHECK_NOW=CAPTURED_AT))
    assert rec.returncode == 0
    later = "2026-12-11T21:21:04Z"   # one StartInterval (4h) after the record
    before = _check(tmp_path, KIPI_STALL_CHECK_NOW=later)
    assert "ASK-6171" not in before.stdout
    much_later = "2026-12-12T03:00:00Z"   # past two intervals: stale again
    assert "ASK-6171" in _check(tmp_path, KIPI_STALL_CHECK_NOW=much_later).stdout


@pytest.mark.parametrize("label", ["com.kipi.stall-check", "com.kipi.triage-liveness"])
def test_template_is_well_formed_xml(label):
    """validate went red on #1091: "--pinned" inside an XML comment is not well
    formed, and test_linear_alert_triage.py globs every alert-triage plist."""
    import plistlib
    plistlib.loads((SCRIPTS / f"{label}.plist").read_bytes())


def test_run_interval_matches_the_plist():
    sc = _load("stall_check_interval", CHECK)
    plist = (SCRIPTS / "com.kipi.stall-check.plist").read_text()
    m = re.search(r"<key>StartInterval</key><integer>(\d+)</integer>", plist)
    assert m and int(m.group(1)) == sc.RUN_INTERVAL_H * 3600


def _issue(ident, labels=(), alert=False, state="backlog", created="2026-12-01T00:00:00Z",
           due=None):
    return {"identifier": ident, "createdAt": created, "startedAt": created,
            "dueDate": due, "state": {"type": state},
            "description": "<!-- kipi-alert-fingerprint: z -->" if alert else "",
            "labels": {"nodes": [{"name": l} for l in labels]}}


def test_consumers_resolve_through_the_hold_table_in_reader_order():
    """Review r1 major 2, on the real hold-label-consumers.json."""
    sc = _load("stall_check_consumers", CHECK)
    table = sc.load_hold_table()
    assert table, "hold-label-consumers.json unreadable"
    since = sc._ts("2026-12-01T00:00:00Z")

    def who(issue):
        return sc.ticket_consumer(issue, table, since)

    # An In Progress alert is the alert lane's, with its two-run floor.
    assert who(_issue("A", ["owner:sana"], alert=True, state="started")) == \
        (sc.CONSUMER_ALERT, 4)
    assert who(_issue("B", ["owner:sana", "needs-scope"]))[0] == \
        "linear-dor-drafter.py (com.kipi.linear-dor)"
    assert who(_issue("C", ["owner:assaf"]))[0].startswith("none: owner:assaf")
    assert who(_issue("D", []))[0] == "linear-owner-sweep.py (com.kipi.linear-owner-sweep)"
    assert who(_issue("E", ["owner:sana"])) == (sc.CONSUMER_STARTED, 0.25)
    # Icebox: parked until its due date, so the floor runs to that date.
    name, floor = who(_issue("F", ["owner:sana", "icebox"], alert=True, due="2026-12-31"))
    assert name == sc.CONSUMER_ICEBOX and floor > 24 * 30


def test_blocked_capability_resolves_to_the_installed_nightly_consumer():
    """ASK-3960 shipped capability_block_expiry.py; the stall must name it."""
    sc = _load("stall_check_capability_consumer", CHECK)
    table = sc.load_hold_table()
    since = sc._ts("2026-12-01T00:00:00Z")
    name, floor = sc.ticket_consumer(
        _issue("G", ["owner:sana", "blocked:capability"]), table, since)
    assert name == "capability_block_expiry.py (com.kipi.capability-expiry)"
    # PR #1330 r1 major: a block with no probe waits ROUTE_AFTER_DAYS by design, so
    # the floor is that wait plus one nightly run, read from the consumer itself.
    expiry = _load("capability_expiry_route_days", CHECK.parent / "capability_block_expiry.py")
    assert floor == 24 * (expiry.ROUTE_AFTER_DAYS + 1)

    repos = {"o/r": (_merged([1, 1, 2]), [])}
    blocked = [_issue("ASK-1", ["owner:sana", "blocked:capability"])]
    # Day 10.5: inside the designed wait, the healthy consumer is not a stall.
    stalled, _ = sc.decide(repos, blocked, {}, sc._ts("2026-12-11T12:00:00Z"), table)
    assert stalled == []
    # Day 16.5: past the route and its nightly run, nothing moved it.
    stalled, _ = sc.decide(repos, blocked, {}, sc._ts("2026-12-17T12:00:00Z"), table)
    assert len(stalled) == 1
    assert stalled[0]["consumer"] == name


def test_an_outside_consumer_is_named_not_a_missing_ticket():
    sc = _load("stall_check_outside_consumer", CHECK)
    table = sc.load_hold_table()
    since = sc._ts("2026-12-01T00:00:00Z")
    issue = _issue("G", ["owner:sana", "needs-live-check"])
    assert sc.ticket_consumer(issue, table, since) == (
        "chief scripts/live_close_gate.py (com.chief.livegate)", 0)
    mut = _mutant('    outside = row.get("outside_consumer") or {}',
                  '    outside = {}')
    assert mut["ticket_consumer"](issue, table, since)[0].startswith(
        "none: needs-live-check has no consumer"), "the outside-row mutant survived"


def test_unreadable_table_never_guesses_the_worker(tmp_path):
    """Review r2 minor: no table means "unresolved" on the line, and exit 9."""
    sc = _load("stall_check_no_table", CHECK)
    since = sc._ts("2026-12-01T00:00:00Z")
    assert sc.ticket_consumer(_issue("X", ["owner:sana"]), None, since)[0] == \
        sc.CONSUMER_UNRESOLVED
    assert sc.load_hold_table(tmp_path / "absent.json") is None
    (tmp_path / "torn.json").write_text("{")
    assert sc.load_hold_table(tmp_path / "torn.json") is None


def test_icebox_is_not_stalled_before_its_due_date():
    sc = _load("stall_check_icebox", CHECK)
    now = sc._ts("2026-12-11T12:00:00Z")
    repos = {"o/r": (_merged([1, 1, 2]), [])}
    parked = _issue("ASK-1", ["owner:sana", "icebox"], due="2027-01-05")
    expired = _issue("ASK-2", ["owner:sana", "icebox"], due="2026-12-05")
    stalled, _ = sc.decide(repos, [parked, expired], {}, now, sc.load_hold_table())
    got = {r["item"] for r in stalled}
    assert "ASK-1" not in got and "ASK-2" in got


# --------------------------------------------------------------------------- liveness

def _ledger(tmp_path, rows=None):
    hb = tmp_path / "hb"
    hb.mkdir(parents=True, exist_ok=True)
    src = (FIX / "heartbeat.linear-alert-triage.txt").read_text().splitlines()
    if rows is not None:
        src = src + [json.dumps(r) for r in rows]
    (hb / "linear-alert-triage.jsonl").write_text("\n".join(src) + "\n")


def _live(tmp_path, now="2026-12-11T17:00:00Z", args=()):
    return _run(LIVE, list(args), _env(tmp_path, KIPI_LIVENESS_NOW=now))


def test_liveness_real_ledger_is_starved(tmp_path):
    _ledger(tmp_path)
    proc = _live(tmp_path)
    assert proc.returncode == 1 and "starved" in proc.stdout, proc.stdout + proc.stderr


def test_liveness_written_decision_is_alive(tmp_path):
    _ledger(tmp_path, [{"at": "2026-12-11T16:00:00Z", "done": 5, "in": 60,
                        "job": "linear-alert-triage", "queue": 500, "starved_streak": 0}])
    proc = _live(tmp_path)
    assert proc.returncode == 0 and "alive" in proc.stdout


def test_liveness_empty_queue_zero_done_is_alive(tmp_path):
    _ledger(tmp_path, [{"at": "2026-12-11T16:00:00Z", "done": 0, "in": 0,
                        "job": "linear-alert-triage", "queue": 0, "starved_streak": 0}])
    assert _live(tmp_path).returncode == 0


def test_liveness_stale_row_is_red(tmp_path):
    _ledger(tmp_path, [{"at": "2026-12-09T16:00:00Z", "done": 5, "in": 60,
                        "job": "linear-alert-triage", "queue": 500, "starved_streak": 0}])
    proc = _live(tmp_path)
    assert proc.returncode == 1 and "stale" in proc.stdout


def test_liveness_skipped_night_is_stale_at_the_next_check(tmp_path):
    """Review r1 major 4: last night's pass never ran, so the row is 25h old at 03:30."""
    _ledger(tmp_path, [{"at": "2026-12-10T10:30:20Z", "done": 60, "in": 60,
                        "job": "linear-alert-triage", "queue": 500, "starved_streak": 0}])
    proc = _live(tmp_path, now="2026-12-11T11:30:00Z")
    assert proc.returncode == 1 and "stale" in proc.stdout, proc.stdout


def _live_copy(tmp_path, notify_rc):
    """The script and heartbeat.py beside a fake slack-notify.sh. Never the live one."""
    d = tmp_path / "scripts"
    d.mkdir()
    shutil.copy(LIVE, d / LIVE.name)
    shutil.copy(SCRIPTS / "heartbeat.py", d / "heartbeat.py")
    (d / "slack-notify.sh").write_text(
        f'#!/bin/bash\necho "$1" >> "{tmp_path}/notified.txt"\nexit {notify_rc}\n')
    return d / LIVE.name


@pytest.mark.parametrize("notify_rc, want", [(0, 0), (1, 1), (3, 1)])
def test_liveness_apply_exits_0_only_when_filed(tmp_path, notify_rc, want):
    _ledger(tmp_path)
    script = _live_copy(tmp_path, notify_rc)
    proc = _run(script, ["--apply"], _env(tmp_path, KIPI_LIVENESS_NOW="2026-12-11T11:30:00Z"))
    assert proc.returncode == want, proc.stdout + proc.stderr
    sent = (tmp_path / "notified.txt").read_text()
    assert "starved" in sent and "com.kipi.linear-alert-triage" in sent


def test_liveness_missing_ledger_is_red(tmp_path):
    proc = _live(tmp_path)
    assert proc.returncode == 1 and "missing" in proc.stdout


def test_liveness_apply_refused_under_pytest(tmp_path):
    _ledger(tmp_path)
    env = _env(tmp_path, PYTEST_CURRENT_TEST="x", KIPI_LIVENESS_NOW="2026-12-11T17:00:00Z")
    proc = _run(LIVE, ["--apply"], env)
    assert proc.returncode == 2 and "refused" in proc.stderr


def _write_marker(lanes, ident, until):
    lanes.mkdir(parents=True, exist_ok=True)
    (lanes / f"{ident}.json").write_text(json.dumps(
        {"issue": ident, "agent": "sana", "since": "2026-12-11T08:00:00Z",
         "until": until}))


def test_a_live_lane_marker_is_a_consumer_action(tmp_path, monkeypatch):
    """ASK-6889 (sp-12faa257). 2026-12-11: three interactive lanes read stalled
    after the 1.6h p85 because decide() counted only a PR commit or a recorded
    row. A live lane marker is the lane saying "mine"; an expired one is not."""
    sc = _load("stall_check_lane", CHECK)
    lanes = tmp_path / "lanes"
    monkeypatch.setenv("KIPI_LANES_DIR", str(lanes))
    now = sc._ts("2026-12-11T12:00:00Z")
    _write_marker(lanes, "ASK-1", "2026-12-11T20:00:00Z")   # live
    _write_marker(lanes, "ASK-2", "2026-12-11T09:00:00Z")   # expired
    repos = {"o/r": (_merged([1, 1, 2]), [])}
    issues = [_issue(i, ["owner:sana"], state="started") for i in ("ASK-1", "ASK-2", "ASK-3")]
    stalled, _ = sc.decide(repos, issues, {}, now, sc.load_hold_table(),
                           lane=sc.lane_holder())
    got = {r["item"] for r in stalled}
    assert "ASK-1" not in got, "a live lane marker must clear the ticket"
    assert {"ASK-2", "ASK-3"} <= got, "an expired or absent marker must not"
    # Without the lane reader the live one is listed: the check can fail.
    stalled, _ = sc.decide(repos, issues, {}, now, sc.load_hold_table())
    assert "ASK-1" in {r["item"] for r in stalled}


def test_a_torn_or_expiry_less_marker_is_not_a_consumer_action(tmp_path, monkeypatch):
    """PR #1103 review r1, minor 1: only a LIVE answer clears a ticket."""
    sc = _load("stall_check_lane_torn", CHECK)
    lanes = tmp_path / "lanes"
    lanes.mkdir()
    monkeypatch.setenv("KIPI_LANES_DIR", str(lanes))
    (lanes / "ASK-1.json").write_text('{"issue":"ASK-1","until":"2099-')
    (lanes / "ASK-2.json").write_text('{"issue":"ASK-2","agent":"x"}')
    now = sc._ts("2026-12-11T12:00:00Z")
    repos = {"o/r": (_merged([1, 1, 2]), [])}
    issues = [_issue(i, ["owner:sana"], state="started") for i in ("ASK-1", "ASK-2")]
    stalled, _ = sc.decide(repos, issues, {}, now, sc.load_hold_table(),
                           lane=sc.lane_holder())
    assert {"ASK-1", "ASK-2"} <= {r["item"] for r in stalled}


# ---------------------------------------------------------------------------
# ASK-7757: a repeat escalates once, it never files a second time
# ---------------------------------------------------------------------------

@pytest.fixture
def open_issue_linear():
    """Loopback Linear: every issue(id:) read answers OPEN. Nothing reaches live."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    asked = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(body.get("variables") or {})
            out = json.dumps({"data": {"issue": {
                "id": "uuid-6900", "identifier": "ASK-6900", "url": "u",
                "state": {"type": "triage"}}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_port, asked
    srv.shutdown()


def _escalation_world(monkeypatch, tmp_path, port):
    """stall-check with every side effect captured under tmp_path.

    The fake run stands in for both doors: slack-notify.sh (a filing, which writes
    alert-to-linear's state file the way the real one does on "filed") and
    focus_add.py (the escalation). Its own fingerprint() names the state file, so
    the test breaks if stall-check and alert-to-linear disagree on "same finding"."""
    sc = _load("stall_check_escalate", CHECK)
    a2l = _load("alert_to_linear_escalate", SCRIPTS / "alert-to-linear.py")
    alert_state = tmp_path / "alert-state"
    alert_state.mkdir()
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("KIPI_ALERT_STATE_DIR", str(alert_state))
    monkeypatch.setenv("KIPI_CRITICAL_STALL_STATE", str(tmp_path / "cs-state"))
    monkeypatch.setenv("KIPI_FOCUS_ADD", str(tmp_path / "focus_add_stub.py"))
    monkeypatch.setenv("KIPI_LINEAR_API_URL", f"http://127.0.0.1:{port}/graphql")
    monkeypatch.setenv("KIPI_LINEAR_API_KEY", "fixture-key-not-a-secret")
    filed, critical = [], []

    class Rc:
        def __init__(self, rc):
            self.returncode = rc
            self.stdout = self.stderr = ""

    def fake_run(argv, env=None, **_kw):
        if argv[0] == "bash" and argv[1].endswith("slack-notify.sh"):
            msg = f"[{env['KIPI_NOTIFY_LABEL']}] {argv[-1]}"
            filed.append(msg)
            (alert_state / f"{a2l.fingerprint(msg)}.json").write_text(json.dumps(
                {"issue_id": "uuid-6900", "identifier": "ASK-6900", "count": 1}))
            return Rc(0)
        if argv[1].endswith("focus_add_stub.py"):
            critical.append(argv[2:])
            return Rc(0)
        raise AssertionError(f"unexpected subprocess {argv}")

    monkeypatch.setattr(sc.subprocess, "run", fake_run)
    return sc, filed, critical


def test_same_finding_twice_is_one_escalation_and_no_second_filing(
        monkeypatch, tmp_path, open_issue_linear, capsys):
    port, _ = open_issue_linear
    sc, filed, critical = _escalation_world(monkeypatch, tmp_path, port)
    rows = [{"item": "ASK-7183", "consumer": sc.CONSUMER_ALERT}]
    assert sc.notify(rows) == 0
    assert len(filed) == 1 and critical == []           # first sighting: filed
    # Second sighting, a different item list: same consumer, same finding.
    assert sc.notify(rows + [{"item": "ASK-7181", "consumer": sc.CONSUMER_ALERT}]) == 0
    assert len(filed) == 1, "the repeat was filed again"
    assert critical == [["kipi-system", "ASK-6900", critical[0][2]]], critical
    third = sc.notify(rows)
    assert third == 0 and len(filed) == 1 and len(critical) == 1, "third sighting acted"
    out = capsys.readouterr().out
    assert "repeat #" not in out
    assert out.count("ESCALATED ASK-6900") == 1 and "HELD ASK-6900" in out
    esc = (tmp_path / "cs-state" / "escalations.jsonl").read_text().splitlines()
    assert len(esc) == 1
    row = json.loads(esc[0])
    assert (row["ticket"], row["action"], row["source"]) == ("ASK-6900", "critical", "stall-check")


def test_a_closed_ticket_is_filed_fresh_not_escalated(monkeypatch, tmp_path, capsys):
    """Negative twin: with no OPEN prior ticket the line is filed, never escalated."""
    sc, filed, critical = _escalation_world(monkeypatch, tmp_path, 1)  # port 1: read fails
    rows = [{"item": "ASK-7183", "consumer": sc.CONSUMER_ALERT}]
    assert sc.notify(rows) == 0
    assert sc.notify(rows) == 0
    assert len(filed) == 2 and critical == []


def test_a_failed_escalation_files_nothing_and_counts_as_a_failure(
        monkeypatch, tmp_path, open_issue_linear):
    port, _ = open_issue_linear
    sc, filed, critical = _escalation_world(monkeypatch, tmp_path, port)
    rows = [{"item": "ASK-7183", "consumer": sc.CONSUMER_ALERT}]
    assert sc.notify(rows) == 0
    monkeypatch.setenv("KIPI_FOCUS_ADD", "")
    monkeypatch.setattr(sc.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("filed after a failed escalation")))
    assert sc.notify(rows) == 1
    assert not (tmp_path / "cs-state" / "escalations.jsonl").exists()

def test_a_paused_repos_old_prs_are_ready_not_stalled(tmp_path, monkeypatch, capsys):
    """pr-owner.py writes nothing in a paused project (ASK-3829), so it moves none of its PRs."""
    sc = _load("stall_check_paused_repo", CHECK)
    repo = "assafkip/kipi-system"
    monkeypatch.setattr(sc, "read_repo", lambda repo, fixture: ([], [{"number": 7}]))
    monkeypatch.setattr(sc, "slim_pr", lambda p: p)
    monkeypatch.setattr(sc, "read_issues", lambda fixture: [])
    monkeypatch.setattr(sc, "schedule_drift", lambda apply: ([], []))
    monkeypatch.setattr(sc, "read_worker_outcomes", lambda *a: {})
    monkeypatch.setattr(sc, "consumer_failure", lambda outcome: None)
    seen = []
    row = {"age_h": 9.0, "bar_h": 1.0, "consumer": "x", "note": ""}
    monkeypatch.setattr(sc, "decide", lambda repos, *a, **k: seen.append(repos) or (
        [{**row, "item": f"{repo}#7", "kind": "pr"}, {**row, "item": "ASK-3829", "kind": "in-progress"}], {}))
    monkeypatch.setenv("HOME", str(tmp_path))
    stop = tmp_path / ".local/state/kipi/dispatch/kipi-system/.kipi-no-dispatch"
    stop.parent.mkdir(parents=True)
    stop.write_text("not started")
    sc.main(["run", "--repo", repo])
    out = capsys.readouterr().out
    assert "1 open PR(s) wait for the project start" in out
    assert "STALLED pr" not in out and "STALLED in-progress ASK-3829" in out
    assert len(seen[-1][repo][1]) == 1   # decide() reads the PR's commit for its ticket
    stop.unlink()
    sc.main(["run", "--repo", repo])
    assert f"STALLED pr {repo}#7" in capsys.readouterr().out

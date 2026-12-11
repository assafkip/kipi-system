#!/usr/bin/env python3
"""stall-check.py and alert-triage-liveness.py, red/green on real captured output (ASK-3816).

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
import shutil
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
FIX = HERE / "fixtures" / "stall-check"
CHECK = SCRIPTS / "stall-check.py"
LIVE = SCRIPTS / "alert-triage-liveness.py"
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
               KIPI_HEARTBEAT_DIR=str(tmp_path / "hb"), KIPI_STALL_CHECK_NOW=CAPTURED_AT)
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
    assert "[CONFLICTING]" in line
    # Under 48h pr-owner leaves it to the opener; the line must say so.
    assert "its opener" in line and "pr-owner.py" in line


def test_fresh_recorded_action_clears_the_item(tmp_path):
    rec = _run(CHECK, ["record", "--item", PR845, "--consumer", "sana",
                       "--action", "rebased onto main"], _env(tmp_path))
    assert rec.returncode == 0, rec.stderr
    proc = _check(tmp_path)
    assert PR845 not in proc.stdout


def test_stale_recorded_action_does_not_clear(tmp_path):
    # Recorded 5h before capture; the consulting bar is 1.0h, so it is stale.
    rec = _run(CHECK, ["record", "--item", PR845, "--consumer", "sana", "--action", "x"],
               _env(tmp_path, KIPI_STALL_CHECK_NOW="2026-12-11T12:00:00Z"))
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
        {"identifier": "ASK-80", "createdAt": "2026-12-11T00:00:00Z", "description": alert,
         "state": {"type": "backlog"}, "labels": {"nodes": [{"name": "needs-triage"}]}},
        {"identifier": "ASK-81", "createdAt": "2026-12-09T00:00:00Z", "description": alert,
         "state": {"type": "backlog"}, "labels": {"nodes": [{"name": "needs-triage"}]}},
    ]
    stalled, bars = sc.decide(repos, issues, {}, now)
    got = {r["item"]: r for r in stalled}
    assert bars["o/r"] == 2.0
    assert "o/r#1" not in got            # commit 30m ago is an action
    assert "o/r#2" in got                # no commit in 12h is not
    assert "ASK-77" not in got           # its PR branch moved inside the bar
    assert "ASK-78" in got and got["ASK-78"]["consumer"] == sc.CONSUMER_STARTED
    assert "ASK-80" not in got           # 12h old alert, under the nightly floor
    assert "ASK-81" in got and got["ASK-81"]["consumer"] == sc.CONSUMER_ALERT
    assert got["ASK-81"]["bar_h"] == 24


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
    assert "ASK-14" in alert and "ASK-15" not in alert and "(+5 more)" in alert
    assert all(env["KIPI_NOTIFY_LABEL"] == "stall-check" for _, env in sent)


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


def test_liveness_missing_ledger_is_red(tmp_path):
    proc = _live(tmp_path)
    assert proc.returncode == 1 and "missing" in proc.stdout


def test_liveness_apply_refused_under_pytest(tmp_path):
    _ledger(tmp_path)
    env = _env(tmp_path, PYTEST_CURRENT_TEST="x", KIPI_LIVENESS_NOW="2026-12-11T17:00:00Z")
    proc = _run(LIVE, ["--apply"], env)
    assert proc.returncode == 2 and "refused" in proc.stderr

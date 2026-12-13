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
               KIPI_LANES_DIR=str(tmp_path / "lanes"))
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
    stalled, bars = sc.decide(repos, issues, {}, now, {})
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


def _apply_run(monkeypatch, tmp_path, notify_failures):
    sc = _load(f"stall_check_apply_{notify_failures}", CHECK)
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", CAPTURED_AT)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(sc, "read_repo", lambda repo, fx: _fixture_repo(repo))
    monkeypatch.setattr(sc, "read_issues", lambda fx: json.loads(
        (FIX / "linear.issues.json").read_text()))
    monkeypatch.setattr(sc, "notify", lambda rows: notify_failures)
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

    # An In Progress alert is the alert lane's, with its 24h floor.
    assert who(_issue("A", ["owner:sana"], alert=True, state="started")) == \
        (sc.CONSUMER_ALERT, 24)
    assert who(_issue("B", ["owner:sana", "needs-scope"]))[0] == \
        "linear-dor-drafter.py (com.kipi.linear-dor)"
    assert who(_issue("C", ["owner:assaf"]))[0].startswith("none: owner:assaf")
    assert who(_issue("D", []))[0] == "linear-owner-sweep.py (com.kipi.linear-owner-sweep)"
    assert who(_issue("E", ["owner:sana"])) == (sc.CONSUMER_STARTED, 0.25)
    # Icebox: parked until its due date, so the floor runs to that date.
    name, floor = who(_issue("F", ["owner:sana", "icebox"], alert=True, due="2026-12-31"))
    assert name == sc.CONSUMER_ICEBOX and floor > 24 * 30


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

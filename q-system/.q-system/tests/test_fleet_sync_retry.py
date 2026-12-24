#!/usr/bin/env python3
"""The fleet sync tries again the same day (ASK-7405). Every repo here is made in tmp_path."""
import datetime as dt
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fleet-sync-retry.py"
spec = importlib.util.spec_from_file_location("fleet_sync_retry", SCRIPT)
fsr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fsr)

NOON = dt.datetime(2026, 12, 23, 12, 0).astimezone()


def git(repo, *args, when=""):
    env = {"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1"}
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True, env=env)


def commit(repo, text, when="", plugin=""):
    f = repo / "q-system" / ".q-system" / "scripts" / "tool.py"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    (f.parent / "same.py").write_text("equal in every version\n")   # one equal file is not a version
    p = repo / "plugins" / "kipi-core" / "hook.py"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(plugin or text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", text, when=when)


@pytest.fixture
def fleet(tmp_path):
    """main moved at 06:00 (old), 07:00 (today's version) and 11:00; two projects hold the old one."""
    src = tmp_path / "src"
    names = ("alpha", "beta")
    for d in (src, *(tmp_path / n for n in names)):
        d.mkdir()
        git(d, "init", "-q", "-b", "main")
    (src / "kipi-update.sh").write_text("# updater\n")
    for text, hour in (("old", "06"), ("today", "07"), ("newer", "11")):
        commit(src, text, NOON.replace(hour=int(hour)).isoformat())
    for n in names:
        commit(tmp_path / n, "old")
    reg = tmp_path / "instance-registry.json"
    reg.write_text(json.dumps({"instances": [{"name": n, "path": str(tmp_path / n), "subtree_prefix": "q-system"}
                                             for n in names]}))

    class Fleet:
        daily, delivered, unblock_says, clock = 0, True, "", None

        def look(self, now=NOON):
            p = fsr.Pass(src, reg, tmp_path, tmp_path / "state" / "state.json", now)

            def update(name):
                self.calls.append(name)
                if name in self.answers:
                    return self.answers[name]
                commit(tmp_path / name, "newer")
                return "ok"
            p.update, p.daily_seconds = update, lambda: self.daily
            p.todays_commit = lambda: fsr.git(src, "rev-list", "-1", f"--before={fsr.day_start(now).isoformat()}", "HEAD")
            p.unblock = lambda name: self.cleared.append(name) or self.unblock_says
            p.hand_over = lambda name, why: self.handed.append((name, why)) or self.delivered
            p.reset_streak = lambda: self.resets.append(1)
            p.clock = self.clock or p.clock
            self.p = p
            return p.run()
    f = Fleet()
    f.calls, f.handed, f.cleared, f.resets = [], [], [], []
    f.answers = {}          # name -> the updater's output; a missing name copies "newer"
    f.root, f.src = tmp_path, src
    return f


def failed(name, why):
    return (f"--- {name} (subtree) ---\n  ERROR: {why}\n=== Summary ===\n"
            f"  NOT UPDATED (still on their previous skeleton version):\n    - {name} (/x)\n")


def test_a_missed_day_is_copied_and_then_left_alone(fleet):
    assert "copied now: alpha, beta" in fleet.look()
    assert fleet.calls == ["alpha", "beta"] and fleet.resets == [1]
    fleet.look()
    assert fleet.calls == ["alpha", "beta"] and fleet.resets == [1], "a fleet that has it is not copied again"


def test_todays_eight_oclock_version_is_enough_and_yesterdays_is_not(fleet):
    commit(fleet.root / "alpha", "today")
    fleet.look()
    assert fleet.calls == ["beta"]


def test_success_is_the_projects_files_not_the_updaters_word(fleet):
    fleet.answers["alpha"] = "--- alpha (subtree) ---\n  OK (already up to date)\n"
    said = fleet.look()
    assert "1 of 2 have" in said and "alpha: failed, 1x" in said and fleet.resets == []


def test_half_a_sync_is_not_current(fleet):
    (fleet.root / "alpha" / ".gitignore").write_text("plugins/\n")   # tracked and old: ignoring it excuses nothing
    commit(fleet.root / "alpha", "newer", plugin="old")
    fleet.look()
    assert fleet.calls == ["alpha", "beta"]


def test_a_file_the_project_ignores_is_not_asked_for(fleet):
    (fleet.src / "plugins" / "note.bak").write_text("x")
    commit(fleet.src, "newest")
    for name, rule in (("alpha", "*.bak\n"), ("beta", "*.log\n")):
        (fleet.root / name / ".gitignore").write_text(rule)
        commit(fleet.root / name, "newest")
    fleet.look(NOON + dt.timedelta(days=400))
    assert fleet.calls == ["beta"]


def test_a_reason_for_all_projects_is_handed_over_once_a_pass(fleet):
    fleet.answers = {n: "ERROR: a file in the source is not on main\n" for n in ("alpha", "beta")}
    fleet.delivered = False
    for _ in range(4):
        fleet.look()
    assert len(fleet.handed) == 2, "one on the third pass, one on the fourth"


def test_no_project_starts_when_the_daily_run_is_near(fleet):
    commit(fleet.src, "newer", (NOON - dt.timedelta(days=1)).replace(hour=7, minute=30).isoformat())
    seen = iter([NOON.replace(hour=6, minute=50), NOON.replace(hour=6, minute=55), NOON.replace(hour=7, minute=5)])
    fleet.clock = lambda: next(seen)
    assert "copied now: alpha" in fleet.look(NOON.replace(hour=6, minute=50))
    assert fleet.calls == ["alpha"]
    assert fsr.QUIET_BEFORE_MIN * 60 > fsr.UPDATE_TIMEOUT_S


def test_a_clearing_that_did_not_run_is_said(fleet):
    fleet.answers["alpha"] = failed("alpha", "BLOCKED by updater exhaust")
    fleet.unblock_says = "unrecognized arguments: --registry"
    for _ in range(3):
        fleet.look()
    assert "did not clear it: unrecognized arguments" in fleet.handed[0][1]


FAKE_LINEAR = """
class LinearAPIError(Exception): pass
ISSUE_FOR_CLOSE_Q, ISSUE_UPDATE, said, moves = "q", "u", [], []
def graphql(q, v):
    if q == "q": return {"issue": {"id": "1", "state": {"type": "completed"}}}
    moves.append(v); return {"issueUpdate": {"success": %s}}
def _state_id(issue, kind, name): return "todo"
def _comment(issue_id, body):
    open(%r, "a").write("comment "); return True
"""


@pytest.mark.parametrize("moved,critical,comments", [(True, True, 1), (False, True, 0), (True, False, 0)])
def test_a_hand_over_that_fails_half_way_leaves_no_comment(tmp_path, monkeypatch, moved, critical, comments):
    log = tmp_path / "log"
    (tmp_path / "linear-sync.py").write_text(FAKE_LINEAR % (moved, str(log)))
    monkeypatch.setattr(fsr, "HERE", tmp_path)
    monkeypatch.setattr(fsr, "mark_critical", lambda: critical)
    assert fsr.hand_over("alpha", "why") is bool(comments)
    assert (log.read_text().split() if log.exists() else []) == ["comment"] * comments


def test_the_scripts_it_calls_take_the_flags_it_passes(monkeypatch):
    """A replaced effect cannot see this: --registry was passed to two scripts that refused it."""
    asked = []

    class Ran:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(fsr.subprocess, "run", lambda cmd, **k: asked.append(cmd) or Ran())
    fsr.clear_leftovers("/src", "/reg.json", "alpha")
    root = SCRIPT.parents[3]
    unblock, updater = (root / "fleet-unblock.py").read_text(), (root / "kipi-update.sh").read_text()
    flags = [x for x in asked[0] if x.startswith("--")]
    assert flags and all(f'"{x}"' in unblock for x in flags), flags
    used = set(re.findall(r'"(--[a-z-]+)"', SCRIPT.read_text().split("def run_updater")[1].split("def ")[0]))
    assert used == {"--only", "--registry"} and all(f"    {x})" in updater for x in used), used


def test_the_updaters_result_line_is_the_reason(fleet):
    fleet.answers["alpha"] = "--- alpha (subtree) ---\n  OK\n  RESULT beta: failed: other\n  RESULT alpha: failed: 3 file(s) differ\n"
    assert "alpha: failed, 1x 3 file(s) differ" in fleet.look()


@pytest.mark.parametrize("marks,tried", [({"absent": "on the other Mac"}, False), ({}, True)])
def test_a_path_that_is_gone_is_left_alone_only_with_a_mark(fleet, marks, tried):
    reg = fleet.root / "instance-registry.json"
    rows = json.loads(reg.read_text())
    rows["instances"].append({"name": "gone", "path": str(fleet.root / "gone"), **marks})
    reg.write_text(json.dumps(rows))
    fleet.answers["gone"] = failed("gone", "path does not exist")
    fleet.look()
    assert ("gone" in fleet.calls) is tried


def test_one_that_fails_holds_no_other_and_is_tried_alone(fleet):
    fleet.answers["alpha"] = failed("alpha", "its own check is red")
    fleet.look()
    assert fleet.calls == ["alpha", "beta"]
    del fleet.answers["alpha"]
    assert "2 of 2 have" in fleet.look()
    assert fleet.calls == ["alpha", "beta", "alpha"] and fleet.resets == [1]


def test_the_same_reason_three_times_goes_to_the_ticket_once(fleet):
    fleet.answers["alpha"] = failed("alpha", "red after 12s at abcdef1234")
    fleet.look()
    fleet.answers["alpha"] = failed("alpha", "red after 14s at 9876fedcba")
    fleet.look()
    assert fleet.handed == []
    fleet.look()
    assert [n for n, _ in fleet.handed] == ["alpha"] and "red after" in fleet.handed[0][1]
    n = fleet.calls.count("alpha")
    said = fleet.look()
    assert fleet.calls.count("alpha") == n == 3 and len(fleet.handed) == 1 and "on ASK-6137" in said


def test_a_new_reason_starts_the_count_again(fleet):
    for why in ("one", "one", "two", "two"):
        fleet.answers["alpha"] = failed("alpha", why)
        fleet.look()
    assert fleet.handed == []


def test_a_held_project_is_tried_again_when_something_changed(fleet):
    fleet.answers["alpha"] = failed("alpha", "red")
    for _ in range(4):
        fleet.look()
    assert fleet.calls.count("alpha") == 3
    commit(fleet.root / "alpha", "old, and fixed")
    fleet.look()
    assert fleet.calls.count("alpha") == 4 and len(fleet.handed) == 1
    fleet.look(NOON + dt.timedelta(days=1))
    assert fleet.calls.count("alpha") == 5, "a new day's version is one more try"


def test_a_hand_over_that_was_not_delivered_is_sent_again(fleet):
    fleet.answers["alpha"], fleet.delivered = failed("alpha", "red"), False
    for _ in range(3):
        fleet.look()
    assert fleet.p.undelivered and len(fleet.handed) == 1
    fleet.delivered = True
    fleet.look()
    assert not fleet.p.undelivered and len(fleet.handed) == 2 and fleet.calls.count("alpha") == 3


def test_the_updaters_own_leftovers_are_cleared_before_anybody_is_asked(fleet):
    fleet.answers["alpha"] = "=== Reach ===\n  alpha: BLOCKED by updater exhaust\nABORT: nothing to run\n"
    fleet.look()
    fleet.look()
    assert fleet.cleared == []
    fleet.look()
    assert fleet.cleared == ["alpha"] and fleet.calls.count("alpha") == 4 and len(fleet.handed) == 1


def test_a_run_that_ends_before_any_project_is_not_repeated_for_each(fleet):
    fleet.answers["alpha"] = fleet.answers["beta"] = "ERROR: a file in the source is not on main\n"
    fleet.look()
    assert fleet.calls == ["alpha"]
    for _ in range(3):
        fleet.look()
    assert fleet.calls == ["alpha"] * 3 and [n for n, _ in fleet.handed] == [fsr.FLEET]


def test_another_updater_is_waited_for_and_not_counted(fleet):
    fleet.answers["alpha"] = f"ERROR: {fsr.BUSY} this skeleton checkout right now\n"
    for _ in range(4):
        assert "alpha: busy" in fleet.look()
    assert fleet.calls == ["alpha"] * 4 and fleet.handed == []


def test_it_stays_out_of_the_daily_runs_way(fleet):
    fleet.daily = 60
    assert fleet.look().startswith("waiting") and fleet.handed == []
    fleet.daily = 0
    assert fleet.look(NOON.replace(hour=7, minute=40)).startswith("waiting")
    assert fleet.calls == []
    fleet.look(NOON.replace(hour=8, minute=30))
    assert fleet.calls == ["alpha", "beta"], "a daily run that never started is made up for"


def test_a_daily_run_that_hangs_is_handed_over_once_and_never_run_beside(fleet):
    fleet.daily = fsr.DAILY_HUNG_S
    for _ in range(2):
        assert fleet.look().startswith("waiting")
    assert fleet.calls == [] and [n for n, _ in fleet.handed] == [fsr.DAILY_JOB]


@pytest.mark.parametrize("etime,want", [("04:05", 245), ("05:00:00", 18000), ("1-00:00:01", 86401), ("00:00", 1), ("", 0)])
def test_the_daily_runs_age_is_read_from_ps(monkeypatch, etime, want):
    monkeypatch.setattr(fsr.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 0, stdout='{\n\t"PID" = 42;\n}' if cmd[0] == "launchctl" else etime + "\n"))
    assert fsr.daily_job_seconds() == want


def test_a_source_or_registry_it_cannot_read_is_an_error(fleet):
    (fleet.root / "instance-registry.json").write_text('{"instances": []}')
    with pytest.raises(ValueError):
        fleet.look()


def test_the_updater_is_asked_for_one_project_and_ended_when_it_hangs(tmp_path, monkeypatch):
    up = tmp_path / "kipi-update.sh"
    up.write_text('echo "args: $*"\n')
    assert fsr.run_updater(tmp_path, "/reg.json", "alpha").strip() == "args: --only alpha --registry /reg.json"
    up.write_text("sleep 60 & wait\n")
    monkeypatch.setattr(fsr, "UPDATE_TIMEOUT_S", 1)
    assert "was ended" in fsr.run_updater(tmp_path, "/reg.json", "alpha")

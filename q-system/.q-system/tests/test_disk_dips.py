"""disk_dips.py (ASK-7562): a dip keeps its minute, and a day with holes never reads as a good day.

Every record here goes to a temp folder; the live record is never opened.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "disk_dips.py")


@pytest.fixture
def d(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("disk_dips_t", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "STATE", str(tmp_path))
    return m


NOW = 1_800_000_000.0


def minutes(d, frees, skip=(), **more):
    """One reading a minute, the last one just before NOW."""
    for i, free in enumerate(frees):
        if i not in skip:
            d.append("free.jsonl", {"t": NOW - 60 * (len(frees) - i) + 1, "free": free, "swap": 4.0, "n": 12, "gap": 5.0, **more})


def test_lowest_names_the_reading_and_its_time(d, capsys):
    frees = [8.0] * 120
    frees[60] = 5.4
    minutes(d, frees)
    assert d.lowest(2, NOW) == 0
    out = capsys.readouterr().out
    assert "5.4 GB at " + d.stamp(NOW - 60 * 60 + 1) in out and "100%" in out


def test_a_reading_under_the_stop_fails_the_day(d, capsys):
    frees = [8.0] * 120
    frees[60] = 4.9
    minutes(d, frees)
    assert d.lowest(2, NOW) == 1
    assert "1 minutes under 5 GB" in capsys.readouterr().out


def test_a_record_with_holes_proves_nothing(d, capsys):
    minutes(d, [8.0] * 120, skip=range(20, 40))
    assert d.lowest(2, NOW) == 2
    assert "NOT PROVEN" in capsys.readouterr().out


@pytest.mark.parametrize("row,want", [
    ({"n": 1, "gap": 60.0}, 2), ({"n": 6, "gap": 30.0}, 2), ({"n": 6, "gap": 15.0}, 0)])
def test_a_minute_with_a_long_blind_spot_proves_nothing(d, row, want):
    """One reading a minute once read as 100% cover and a pass (PR 1733, first read)."""
    minutes(d, [8.0] * 120, **row)
    assert d.lowest(2, NOW) == want


@pytest.mark.parametrize("n,want", [(1, 2), (7, 2), (8, 0)])
def test_a_row_without_a_gap_needs_its_readings(d, tmp_path, n, want):
    for i in range(120):
        d.append("free.jsonl", {"t": NOW - 60 * (120 - i) + 1, "free": 8.0, "n": n})
    assert d.lowest(2, NOW) == want


def test_no_record_is_said_and_is_not_a_pass(d, capsys):
    assert d.lowest(24, NOW) == 2
    assert "NO READING" in capsys.readouterr().out


def test_a_line_cut_off_by_a_full_disk_is_skipped(d, tmp_path):
    minutes(d, [8.0] * 60)
    with open(tmp_path / "free.jsonl", "a") as fh:
        fh.write('{"t": 18000')
    assert d.lowest(1, NOW) == 0


def run_watch(d, monkeypatch, frees, slow=0):
    """watch() on made-up readings, 5 seconds apart, without sleeping. slow: seconds one look takes."""
    clock = {"t": NOW}
    feed = iter(frees)
    monkeypatch.setattr(d, "machine", lambda: {"free": next(feed), "swap": 4.0, "swap_files": 6.0})

    def look(jobs, now):
        clock["t"] += slow
        big = 900 if now - NOW > 100 else 100
        return {"programs": {"builder": [big, 1]}, "jobs": {"com.job": [big, 1]}, "largest": [
            {"mb": big, "resident_mb": 1, "pid": 7, "program": "builder", "job": "com.job", "age": "1", "parent_gone": False,
             "command": "builder"}]}
    monkeypatch.setattr(d, "look", look)
    d.watch((len(frees) - 1) * 5 / 60.0, clock=lambda: clock["t"], sleep=lambda s: clock.__setitem__("t", clock["t"] + s))


def test_a_dip_keeps_the_minute_before_and_after(d, monkeypatch, tmp_path, capsys):
    run_watch(d, monkeypatch, [8.0] * 24 + [6.8] * 24)
    dips = [json.loads(line) for line in open(tmp_path / "dips.jsonl")]
    assert len(dips) == 1
    times = [s["t"] for s in dips[0]["samples"]]
    assert dips[0]["t"] - times[0] >= 55 and times[-1] - dips[0]["t"] >= 55
    assert dips[0]["low"] == 6.8
    d.dips(1, NOW + 240)
    out = capsys.readouterr().out
    assert "free 8.0 -> 6.8 GB" in out and "programs grew: builder +800 MB" in out and "jobs grew: com.job +800 MB" in out


def low_records(tmp_path):
    return [json.loads(line)["low"] for line in open(tmp_path / "dips.jsonl")]


def test_an_hour_under_the_floor_is_one_dip(d, monkeypatch, tmp_path):
    run_watch(d, monkeypatch, [4.5] * 720)
    assert low_records(tmp_path) == [4.5]


def test_a_fall_while_it_is_low_is_still_a_dip(d, monkeypatch, tmp_path):
    run_watch(d, monkeypatch, [4.5] * 60 + [3.4] * 60)
    assert low_records(tmp_path) == [4.5, 3.4]


def test_a_swing_around_the_floor_is_one_dip_and_a_new_low_after_it_ended_another(d, monkeypatch, tmp_path):
    run_watch(d, monkeypatch, [4.9, 5.1] * 60 + [5.6] * 30 + [4.8] * 30)
    assert low_records(tmp_path) == [4.9, 4.8]


def test_a_slow_fall_above_the_stop_is_no_dip(d, monkeypatch, tmp_path):
    run_watch(d, monkeypatch, [8.0 - 0.02 * i for i in range(60)])
    assert not (tmp_path / "dips.jsonl").exists()


def test_every_minute_leaves_its_lowest_reading(d, monkeypatch, tmp_path):
    run_watch(d, monkeypatch, [8.0] * 5 + [7.5] + [8.0] * 30)
    rows = [json.loads(line) for line in open(tmp_path / "free.jsonl")]
    assert rows[0]["free"] == 7.5 and len(rows) >= 3


def test_a_slow_sampler_does_not_pass_the_day(d, monkeypatch):
    run_watch(d, monkeypatch, [8.0] * 1441, slow=55)
    assert d.lowest(2, NOW + 7200) == 2


def test_a_sampler_on_time_passes(d, monkeypatch):
    run_watch(d, monkeypatch, [8.0] * 1441)
    assert d.lowest(2, NOW + 7200) == 0


def test_a_large_process_is_written_down_once(d, monkeypatch, tmp_path):
    run_watch(d, monkeypatch, [8.0] * 40)
    rows = [json.loads(line) for line in open(tmp_path / "big.jsonl")]
    assert [(r["pid"], r["mb"]) for r in rows] == [(7, 900)]


def test_a_process_keeps_its_job_when_its_parent_ends(d, monkeypatch):
    monkeypatch.setattr(d, "labels", lambda: {10: "com.kipi.dispatch"})
    jobs = d.Jobs()
    rows = {1: (0, 0, "", "/sbin/launchd"), 10: (1, 0, "", "bash dispatch.sh"),
            11: (10, 0, "", "opencode run --dir /x/worktrees/ask-77 a")}
    jobs.update(rows, NOW)
    left = {1: rows[1], 11: (1, 0, "", rows[11][3])}
    assert jobs.update(left, NOW + 5)[11] == "com.kipi.dispatch > ask-77"
    assert d.Jobs().update(left, NOW)[11].startswith("no job: opencode")   # the first look alone cannot know


def test_a_job_started_between_two_lists_gets_its_name(d, monkeypatch):
    asked = []
    monkeypatch.setattr(d, "labels", lambda: asked.append(1) or ({10: "com.a"} if len(asked) == 1 else {10: "com.a", 20: "com.b"}))
    jobs = d.Jobs()
    rows = {1: (0, 0, "", "/sbin/launchd"), 10: (1, 0, "", "bash a.sh")}
    jobs.update(rows, NOW)
    rows.update({20: (1, 0, "", "bash b.sh"), 21: (20, 0, "", "run /x/worktrees/ask-77"), 30: (1, 0, "", "bash c.sh")})
    assert jobs.update(rows, NOW + 5)[20] == "no job: b.sh"
    got = jobs.update(rows, NOW + 30)
    assert (got[20], got[21], got[30]) == ("com.b", "com.b > ask-77", "no job: c.sh")
    jobs.update(rows, NOW + 60)
    assert len(asked) == 2      # a program with no job is looked up once, not at every look


@pytest.mark.parametrize("cmd,want", [
    ("/Users/x/Library/Application Support/Claude/claude-code/a/claude.app/Contents/MacOS/claude --args-from-env", "claude"),
    ("claude -p --model m You are", "claude"),
    ("/bin/bash /Users/x/projects/claude-tools/run.sh", "run.sh"),     # the old count called this a claude
    ("npm exec @supabase/mcp-server-supabase@latest", "mcp server"),
    ("/opt/x/Python.app/Contents/MacOS/Python -m pytest -q", "pytest"),
])
def test_program_names(d, cmd, want):
    assert d.program(cmd) == want


def test_the_real_reading_of_this_machine(tmp_path):
    r = subprocess.run([sys.executable, SCRIPT, "watch", "--minutes", "0.01"], capture_output=True, text=True, timeout=90,
                       env=dict(os.environ, KIPI_DISK_DIPS_DIR=str(tmp_path)))
    assert r.returncode == 0, r.stderr
    row = json.loads(open(tmp_path / "free.jsonl").readline())
    assert row["free"] > 0
    if sys.platform == "darwin":
        assert row["cache_min"] > 0 and row["level"] > 0 and "swap" in row

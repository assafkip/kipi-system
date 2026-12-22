#!/usr/bin/env python3
"""The disk lines name memory when memory is the cause (ASK-7790).

On 2026-12-21 free disk fell 11.2 GB to 8.6 GB in twenty minutes while the
reaper and the janitor found nothing to delete: macOS swap had grown to 17 GB
(swapfile13 to swapfile16) and fseventsd held 15 GB. Every disk line named
worktrees. memory_cause.py is the one line the dispatcher, the reaper and the
janitor now print beside their floor line. The readings below are that day's.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")

SWAP = "vm.swapusage: total = 17408.00M  used = 17059.00M  free = 349.00M  (encrypted)\n"
TOP = """Processes: 712 total, 4 running, 708 sleeping, 4120 threads
Load Avg: 30.12, 29.80, 27.41
SharedLibs: 290M resident, 56M data, 51M linkedit.
PhysMem: 15G used (2463M wired, 4686M compressor), 174M unused.

PID    COMMAND          MEM   USER
107    fseventsd        15G   root
76974  qdrant           1490M assafkipnis
6543   Claude Helper (R 1166M assafkipnis
"""
LINE = "swap 17.1 GB used of 17.4 GB; largest memory holder fseventsd 15 GB (pid 107, root)"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


mc = _load("memory_cause_t", os.path.join(SCRIPTS, "memory_cause.py"))


@pytest.fixture
def reading(tmp_path, monkeypatch):
    (tmp_path / "swap.txt").write_text(SWAP)
    (tmp_path / "top.txt").write_text(TOP)
    monkeypatch.setenv("KIPI_MEMORY_CAUSE_FIXTURE", str(tmp_path))
    return tmp_path


def test_the_2026_12_21_reading_gives_the_cause_line():
    assert mc.cause_line(SWAP, TOP) == LINE


def test_a_command_with_spaces_and_a_unit_suffix_parse():
    top = "PID COMMAND MEM USER\n6543   Claude Helper (R 1166M+ assafkipnis\n"
    assert mc.holder_part(top) == "largest memory holder Claude Helper (R 1.2 GB (pid 6543, assafkipnis)"


@pytest.mark.parametrize("swap,top", [("garbage", "garbage"), ("", ""), ("", "x")])
def test_garbage_gives_the_could_not_read_line(swap, top):
    assert mc.cause_line(swap, top) == mc.COULD_NOT_READ


def test_swap_read_but_no_holder_says_which_part_failed():
    assert mc.cause_line(SWAP, "junk") == "swap 17.1 GB used of 17.4 GB; " + mc.HOLDER_COULD_NOT_READ


def test_no_sysctl_or_top_on_the_box_never_raises(monkeypatch):
    """CI is Linux: vm.swapusage does not exist there."""
    monkeypatch.delenv("KIPI_MEMORY_CAUSE_FIXTURE", raising=False)

    def gone(*a, **k):
        raise FileNotFoundError("sysctl")
    monkeypatch.setattr(mc.subprocess, "run", gone)
    assert mc.cause_line() == mc.COULD_NOT_READ


def test_the_cli_prints_one_line_and_exits_0(reading):
    r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "memory_cause.py")],
                       capture_output=True, text=True, env=dict(os.environ), timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == LINE, (r.stdout, r.stderr)


def test_the_reaper_alarm_line_names_the_cause(reading, capsys):
    reaper = _load("worktree_reaper_mc", os.path.join(SCRIPTS, "worktree-reaper.py"))
    reaper.alarm({"alarm_below_gb": 10}, 4.9, [], [])
    out = capsys.readouterr().out
    assert f"worktree-reaper: ALARM free=4.9GB floor=10GB; {LINE}" in out, out


class _Ctx:
    run_id = "ab12cd34"

    def __init__(self):
        self.rows = []

    def log(self, rule, path, action, **kw):
        self.rows.append((action, kw.get("reason", "")))


def test_the_janitor_hard_floor_line_names_the_cause(reading, capsys):
    dj = _load("disk_janitor_mc", os.path.join(SCRIPTS, "disk_janitor.py"))
    ctx = _Ctx()
    assert dj.hard_floor(ctx, 1.5)
    assert ctx.rows and ctx.rows[0][1].endswith("; " + LINE), ctx.rows


def test_the_janitor_floor_state_carries_the_cause(reading, tmp_path, monkeypatch):
    dj = _load("disk_janitor_mc2", os.path.join(SCRIPTS, "disk_janitor.py"))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("JANITOR_HOME", str(home))
    monkeypatch.setattr(dj, "free_gb", lambda path: 4.9)
    monkeypatch.setattr(dj, "run_janitor", lambda *a, **k: 0)
    dj.floor_check(argparse.Namespace(floor_gb=5.0), [])
    with open(dj._floor_state_path(str(home))) as fh:
        state = json.load(fh)
    assert state.get("memory_cause") == LINE, state

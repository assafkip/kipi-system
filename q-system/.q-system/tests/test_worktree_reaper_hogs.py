#!/usr/bin/env python3
"""Pins the hog sweep in worktree-reaper.py (ASK-5858).

Scar: 9 orphaned `while :; do :; done` loops ran 18h with ppid 1 and pushed load
to 280 on 10 cores. The decision is tested on an injected process list. The one
real fixture is a loop this test spawns, offered to the sweep ALONE with a sleep
bystander, so no real process outside the test can be signalled. Both are killed
in the finally block.
"""
import importlib.util
import os
import subprocess
import time

REAPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts",
                      "worktree-reaper.py")
spec = importlib.util.spec_from_file_location("worktree_reaper_hogs", REAPER)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

H = 3600
LOOP = "zsh -c for i in 1 2; do (while :; do :; done) & done; python3 t.py"
SNAP = "/bin/zsh -c source /Users/x/.claude/shell-snapshots/snapshot-zsh-1.sh && eval work"


def _p(pid, ppid, age_s, cpu, command):
    return {"pid": pid, "ppid": ppid, "age_s": age_s, "cpu": cpu, "command": command}


def test_orphan_requires_ppid_1():
    assert mod.hog_verdict(_p(10, 1, 60, 57, LOOP))
    assert mod.hog_verdict(_p(11, 4242, 60, 57, LOOP)) is None


def test_snapshot_needs_age_over_2h_and_cpu_over_30():
    assert mod.hog_verdict(_p(12, 1, 3 * H, 50, SNAP))
    assert mod.hog_verdict(_p(13, 1, 1 * H, 50, SNAP)) is None
    assert mod.hog_verdict(_p(14, 1, 3 * H, 10, SNAP)) is None


def test_fleet_processes_are_never_hogs():
    for cmd in ("claude -p do the thing", "/usr/local/bin/codex exec x",
                "/bin/zsh kipi-dispatch-pinned.sh", "python3 linear-worker.py",
                "claude -p while :; do :; done"):
        assert mod.hog_verdict(_p(15, 1, 20 * H, 99, cmd)) is None, cmd


def test_dry_run_signals_nothing_and_never_self():
    sent = []
    procs = [_p(10, 1, 60, 57, "sh -c while :; do :; done"),
             _p(os.getpid(), 1, 60, 57, "pytest while :; do :; done")]
    hits = mod.reap_hogs(False, procs=procs, kill=lambda *a: sent.append(a))
    assert [h["pid"] for h in hits] == [10] and sent == []
    mod.reap_hogs(True, procs=procs, kill=lambda *a: sent.append(a),
                  alive=lambda pid: False)
    assert [s[0] for s in sent] == [10]


def test_term_ignored_gets_kill():
    sent = []
    mod.reap_hogs(True, procs=[_p(10, 1, 60, 57, "sh -c while :; do :; done")],
                  kill=lambda pid, sig: sent.append(sig), alive=lambda pid: True,
                  wait_s=0.2)
    assert [int(s) for s in sent] == [15, 9]


def test_real_orphan_loop_killed_and_bystander_kept():
    out = subprocess.run(
        ["sh", "-c", "sh -c 'while :; do :; done' >/dev/null 2>&1 & echo $!"],
        capture_output=True, text=True, check=True)
    loop_pid = int(out.stdout.strip())
    bystander = subprocess.Popen(["sleep", "300"])
    try:
        deadline = time.time() + 5
        row, rows = None, []
        while time.time() < deadline and row is None:
            rows = mod.process_list()
            row = next((r for r in rows if r["pid"] == loop_pid and r["ppid"] == 1), None)
            time.sleep(0.1)
        assert row is not None, "fixture loop was not reparented to 1"
        offered = [row] + [r for r in rows if r["pid"] == bystander.pid]
        hits = mod.reap_hogs(True, procs=offered)
        assert [h["pid"] for h in hits] == [loop_pid]
        time.sleep(0.3)
        stat = subprocess.run(["ps", "-o", "stat=", "-p", str(loop_pid)],
                              capture_output=True, text=True).stdout.strip()
        assert stat == "" or stat.startswith("Z")
        assert bystander.poll() is None
    finally:
        for pid in (loop_pid, bystander.pid):
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass
        bystander.wait()

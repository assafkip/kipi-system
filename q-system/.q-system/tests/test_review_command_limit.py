"""review-command-limit.py ends a reviewer's long command, and only that (ASK-7973).

Real processes, started here as the CLI starts them: a run, below it a program, below that each
command as a shell in its own process group.
"""
import importlib.util
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review-command-limit.py"
spec = importlib.util.spec_from_file_location("review_command_limit", SCRIPT)
rcl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rcl)

# The run starts each argument as a command, says the numbers, and stays alive like the CLI.
RUN = ("import subprocess, sys, time\n"
       "ps = [subprocess.Popen(['/bin/bash', '-c', c], start_new_session=True) for c in sys.argv[1:]]\n"
       "print(*[p.pid for p in ps], flush=True)\n"
       "[p.wait() for p in ps]\n"
       "time.sleep(60)\n")


def alive(pid: int) -> bool:
    out = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    return bool(out.strip()) and "Z" not in out


def until(is_so, seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if is_so():
            return True
        time.sleep(0.1)
    return False


@pytest.fixture
def start():
    runs = []

    def go(*commands):
        run = subprocess.Popen([sys.executable, "-c", RUN, *commands], stdout=subprocess.PIPE, text=True,
                               start_new_session=True)
        pids = [int(x) for x in run.stdout.readline().split()]
        runs.append((run, pids))
        return run, pids

    yield go
    for run, pids in runs:
        for pid in [run.pid, *pids]:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        run.wait()


def test_the_age_of_a_process_is_read_in_all_three_forms():
    assert [rcl.seconds_of(x) for x in ("00:07", "03:01", "01:00:02", "2-00:00:01")] == [7, 181, 3602, 172801]


def test_only_the_outermost_old_shell_that_leads_its_group_is_a_command():
    rows = {10: (1, 10, 999, "bash"),    # the run
            11: (10, 10, 999, "claude"),
            20: (11, 20, 200, "zsh"),    # a command, too long
            21: (20, 20, 199, "python3"),
            22: (21, 22, 198, "bash"),   # a test's own shell in its own group
            30: (11, 30, 100, "zsh"),    # a command, young
            40: (11, 10, 999, "bash"),   # a shell in the run's group: the CLI's own
            50: (11, 50, 999, "caffeinate"),
            51: (11, 51, 999, "sh"),     # a plugin's server
            60: (1, 60, 999, "zsh")}     # another session
    assert rcl.too_long(rows, 10, 180) == [20]


def test_a_lone_command_counts_although_its_shell_is_gone():
    rows = {10: (1, 10, 999, "bash"), 11: (10, 10, 999, "claude"),
            20: (11, 20, 300, "Python"),       # `bash -c "python3 -m pytest x"`: the shell became it
            30: (11, 30, 300, "caffeinate"),   # the CLI's own, started again and again
            40: (11, 40, 300, "sh"),           # a command, `sh -c`
            50: (11, 50, 950, "node")}         # a plugin's server, as old as the reader
    assert rcl.too_long(rows, 10, 180) == [20, 40]


def test_a_real_lone_command_is_found(start):
    run, (pid,) = start("sleep 300")
    assert until(lambda: rcl.table()[pid][3] == "sleep" and rcl.table()[pid][2] > 1)
    rows = rcl.table()
    rows[run.pid] = (*rows[run.pid][:2], 500, rows[run.pid][3])   # the reader started long before it
    assert rcl.too_long(rows, run.pid, 1) == [pid]


def test_a_long_command_ends_with_its_children_and_the_run_goes_on(start, tmp_path):
    child = tmp_path / "child"
    run, (long, short) = start(f"trap '' TERM; sleep 300 & echo $! > {child}; wait; sleep 300", "sleep 300")
    other, (foreign,) = start("sleep 300")
    assert until(lambda: child.exists() and child.read_text().strip())
    kid = int(child.read_text())
    assert until(lambda: rcl.table()[long][2] > 2)
    rows = rcl.table()
    rows[short] = (*rows[short][:2], 0, rows[short][3])   # this one is young
    assert rcl.too_long(rows, run.pid, 1) == [long]
    rcl.end(rows, long, grace=0.5)
    assert until(lambda: not alive(long) and not alive(kid))
    assert alive(short) and run.poll() is None and alive(foreign) and other.poll() is None


def test_a_number_that_now_belongs_to_another_program_is_left_alone(start):
    _, (pid,) = start("sleep 300; true")
    rows = rcl.table()
    rows[pid] = (*rows[pid][:2], rows[pid][2] + 500, rows[pid][3])   # the one that was seen was older
    rcl.end({pid: rows[pid]}, pid, grace=0)
    assert alive(pid)


def test_the_script_ends_a_command_says_so_and_ends_with_the_run(start):
    run, (pid,) = start("sleep 300; true")
    watch = subprocess.Popen([sys.executable, str(SCRIPT), str(run.pid), "--seconds", "2", "--every", "0.2"],
                             stderr=subprocess.PIPE, text=True)
    try:
        assert until(lambda: not alive(pid)) and watch.poll() is None
        run.kill()
        run.wait()
        _, err = watch.communicate(timeout=20)
    finally:
        watch.kill()
    assert watch.returncode == 0
    assert err.count("ended a command of the reviewer") == 1 and f"pid {pid}" in err

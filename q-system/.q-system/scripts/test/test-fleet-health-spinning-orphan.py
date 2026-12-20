#!/usr/bin/env python3
"""ASK-7424: the daily spinning-orphan check, exercised for real.

Run: python3 test-fleet-health-spinning-orphan.py   (exit 0 = pass)

The real-process case starts `python -c "while True: pass"` in a detached
session, injects the clock so its age reads past 6 h, and lets the real
SIGTERM path kill it. The /System case uses an injected process row, because a
real system binary cannot be made to look disposable; dropping the path
exclusion must make that case fail.
"""

import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HEALTH = Path(__file__).resolve().parents[1] / "fleet-health-daily.py"
_spec = importlib.util.spec_from_file_location("fh_spinning", HEALTH)
fh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fh)

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")
    else:
        print(f"  ok: {name}")


def _gone(pid):
    for _ in range(100):
        res = subprocess.run(["ps", "-p", str(pid), "-o", "stat="],
                             capture_output=True, text=True)
        stat = (res.stdout or "").strip()
        if res.returncode != 0 or not stat or stat.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


def _orphan_loop(pidfile):
    code = (
        "import os,sys\n"
        "pid=os.fork()\n"
        "if pid:\n"
        "    os.waitpid(pid,0)\n"
        "    os._exit(0)\n"
        "pid2=os.fork()\n"
        "if pid2:\n"
        "    os._exit(0)\n"
        "open(sys.argv[1],'w').write(str(os.getpid()))\n"
        "os.execv(sys.executable,[sys.executable,'-c','while True: pass'])\n"
    )
    launcher = subprocess.Popen([sys.executable, "-c", code, str(pidfile)],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                start_new_session=True)
    launcher.wait(timeout=10)
    for _ in range(100):
        if pidfile.exists() and pidfile.read_text().strip():
            return int(pidfile.read_text().strip()), launcher.pid
        time.sleep(0.05)
    try:
        os.killpg(launcher.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    raise RuntimeError("detached busy loop never wrote its pid")


def _row(pid, exe, command, start_s, cpu, cpu_second=None):
    row = {"pid": pid, "ppid": 1, "exe": exe, "command": command,
           "start_s": start_s, "cpu": cpu}
    if cpu_second is not None:
        row["cpu_second"] = cpu_second
    return row


with tempfile.TemporaryDirectory() as _td:
    _tmp = Path(_td)
    _pid = None
    _pgid = None
    try:
        _pid, _pgid = _orphan_loop(_tmp / "pid")
        _notify_log = _tmp / "notify.log"
        _fake_notify = _tmp / "slack-notify.sh"
        _fake_notify.write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >> "{_notify_log}"\n')
        _saved_notify = fh.NOTIFY
        fh.NOTIFY = _fake_notify
        _now = time.time()
        _proc = _row(_pid, sys.executable,
                     f"{sys.executable} -c 'while True: pass'", _now, 99.0)
        try:
            _found = fh.check_spinning_orphans(
                procs=[_proc], now=_now + 7 * 3600, apply=True, sample_s=0,
                sleep=lambda _s: None, cpu_reader=lambda _pid2: 99.0)
        finally:
            fh.NOTIFY = _saved_notify
        check("the detached busy loop is found", len(_found), 1)
        check("it is stopped", _found[0]["stopped"] if _found else None, True)
        check("the process is gone", _gone(_pid), True)
        _lines = _notify_log.read_text().splitlines() if _notify_log.exists() else []
        check("exactly one notify line is written", len(_lines), 1)
        _line = _lines[0] if _lines else ""
        for _needle in (f"pid={_pid}", "while True: pass", "hours=7.0",
                        "cpu=99%", "action=stopped"):
            check(f"the notify line names {_needle}", _needle in _line, True)
    finally:
        if _pid is not None:
            try:
                os.kill(_pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

# --- a /System process is reported, never stopped --------------------------
_now = time.time()
_system = _row(424242, "/System/Library/Frameworks/Python.framework/Python",
               "/System/Library/Frameworks/Python.framework/Python -c 'while True: pass'",
               _now - 7 * 3600, 80.0, cpu_second=100.0)
_kills = []
_notes = []
_found = fh.check_spinning_orphans(
    procs=[_system], now=_now, apply=True, sample_s=0, sleep=lambda _s: None,
    cpu_reader=lambda _p: 100.0, kill=lambda pid, sig: _kills.append((pid, sig)),
    alive=lambda _pid: True, wait_s=0, notify=_notes.append)
check("the /System process is reported", len(_found), 1)
check("it is marked excluded", _found[0]["excluded"] if _found else None, True)
check("it is not stopped", _found[0]["stopped"] if _found else None, False)
check("no signal is sent to it", _kills, [])
check("one line is still written", len(_notes), 1)

# --- the remaining decision points, each with a negative control ------------
_now = time.time()
_base = dict(pid=5150, ppid=1, exe="/opt/homebrew/bin/tool",
             command="/opt/homebrew/bin/tool --spin", start_s=_now - 7 * 3600,
             cpu=90.0)
check("a process not parented to launchd is not reported",
      fh.check_spinning_orphans(procs=[{**_base, "ppid": 2, "cpu_second": 90.0}],
                               now=_now, apply=True, sample_s=0,
                               sleep=lambda _s: None, notify=lambda _l: None), [])
check("a process under 6 h is not reported",
      fh.check_spinning_orphans(
          procs=[{**_base, "start_s": _now - 5 * 3600, "cpu_second": 90.0}],
          now=_now, apply=True, sample_s=0, sleep=lambda _s: None,
          notify=lambda _l: None), [])
check("exactly 50% average is not over 50",
      fh.check_spinning_orphans(
          procs=[{**_base, "cpu": 40.0, "cpu_second": 60.0}], now=_now,
          apply=True, sample_s=0, sleep=lambda _s: None,
          notify=lambda _l: None), [])
_avg = fh.check_spinning_orphans(
    procs=[{**_base, "cpu": 80.0}], now=_now, apply=True, sample_s=0,
    sleep=lambda _s: None, cpu_reader=lambda _p: 40.0,
    notify=lambda _l: None)
check("the average uses both samples (80 and 40)",
      _avg[0]["cpu"] if _avg else None, 60.0)

_kills = []
_daemon = {**_base, "pid": 5151, "command": "/opt/homebrew/bin/tool --serve",
           "cpu_second": 90.0}
_daemon_found = fh.check_spinning_orphans(
    procs=[_daemon], now=_now, apply=True, sample_s=0, sleep=lambda _s: None,
    kill=lambda pid, sig: _kills.append((pid, sig)), alive=lambda _pid: False,
    notify=lambda _l: None)
check("a non-disposable hot process is reported, not stopped",
      (_daemon_found[0]["action"] if _daemon_found else None,
       _daemon_found[0]["stopped"] if _daemon_found else None, _kills),
      ("reported", False, []))

_kills = []
_worktree = {**_base, "pid": 5152,
             "exe": "/Users/x/.config/kipi/worktrees/ask-1/bin/tool",
             "command": "/Users/x/.config/kipi/worktrees/ask-1/bin/tool --spin",
             "cpu_second": 90.0}
_wt_found = fh.check_spinning_orphans(
    procs=[_worktree], now=_now, apply=True, sample_s=0,
    sleep=lambda _s: None, kill=lambda pid, sig: _kills.append((pid, sig)),
    alive=lambda _pid: False, notify=lambda _l: None)
check("a worktree executable is disposable", _wt_found[0]["stopped"] if _wt_found else None, True)
check("it receives SIGTERM", [s for _p, s in _kills], [signal.SIGTERM])

_signals = []
_clock = [0.0]
fh._terminate_process(5153, kill=lambda _p, sig: _signals.append(sig),
                      alive=lambda _p: True,
                      sleep=lambda s: _clock.__setitem__(0, _clock[0] + s),
                      wait_s=10, clock=lambda: _clock[0])
check("TERM is followed by KILL when the process will not die",
      _signals, [signal.SIGTERM, signal.SIGKILL])
check("the KILL waits the full grace period", _clock[0] >= 10.0, True)

_sleeps = []
_notes = []
_two = [_row(5154, "/opt/homebrew/bin/python3", "python3 -c 'while True: pass'",
             _now - 7 * 3600, 90.0, cpu_second=90.0),
        _row(5155, "/opt/homebrew/bin/python3", "python3 -c 'while True: pass'",
             _now - 7 * 3600, 80.0, cpu_second=100.0)]
fh.check_spinning_orphans(procs=_two, now=_now, apply=True, sample_s=60,
                          sleep=_sleeps.append, kill=lambda _p, _s: None,
                          alive=lambda _p: False, notify=_notes.append)
check("two samples are taken 60 s apart for the whole candidate set",
      _sleeps, [60])
check("two processes still produce one notify line", len(_notes), 1)
check("the one line names both pids",
      ("5154" in _notes[0] if _notes else False,
       "5155" in _notes[0] if _notes else False), (True, True))

if failures:
    print("FAIL:")
    for line in failures:
        print(f"  - {line}")
    sys.exit(1)
print("PASS: spinning-orphan check holds")
sys.exit(0)
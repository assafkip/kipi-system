"""Stopping leftovers is start-checked, guarded, logged and contained (ASK-7424)."""
import argparse
import json
import os
import pwd
import signal
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock
import pytest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import _load  # noqa: E402
m = _load("janitor_leftover_stop", os.path.join(os.path.dirname(__file__), "..", "scripts", "disk_janitor.py"))
CODE = ("import signal, sys, time\n"
        "signal.signal(signal.SIGTERM, [signal.SIG_DFL, signal.SIG_IGN][int(sys.argv[2])])\n"
        "open(sys.argv[1], 'w').close()\ntime.sleep(60)\n")
KILL = os.kill      # conftest.py sets monkeypatch up first, so a replaced os.kill is still there at the clean-up


def born(pid):
    return next((x["start"] for x in m._leftover_rows() or [] if x["pid"] == pid), None)


@pytest.fixture
def program(tmp_path):
    children = []
    def start(ignore=False):
        ready = tmp_path / ("ready-%d" % len(children))
        child = subprocess.Popen([sys.executable, "-c", CODE, str(ready), str(int(ignore))], cwd=tmp_path)
        children.append(child)
        deadline = time.monotonic() + 8
        while not ready.exists():
            assert time.monotonic() < deadline and child.poll() is None
            time.sleep(0.02)
        assert isinstance(start := born(child.pid), int)
        return child, start
    yield start
    for child in children:
        if child.poll() is None:
            KILL(child.pid, signal.SIGKILL)
        child.wait(timeout=8)


def rows(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()] if Path(path).exists() else []


def item(pid, start, stop=True):
    return dict(pid=pid, start=start, age_h=2.0, mb=4.0, what="script /private/tmp/x/a.py", stop=stop, why="orphaned")


def test_stop_leftovers_signals_and_rechecks_start(program, monkeypatch):
    (plain, plain_start), (stubborn, stubborn_start) = program(), program(True)
    items = [item(plain.pid, plain_start), item(stubborn.pid, stubborn_start)]
    assert m.stop_leftovers(items, wait_s=1) == {plain.pid: "SIGTERM", stubborn.pid: "SIGKILL"}
    child, start = program(True)
    assert m.stop_leftovers([item(child.pid, start - 60)], wait_s=0) == {child.pid: "gone"} and child.poll() is None
    monkeypatch.setattr(m, "_leftover_state", mock.Mock(side_effect=["same", "gone"]))
    monkeypatch.setattr(m.os, "kill", kill := mock.Mock())
    assert m.stop_leftovers([item(child.pid, start)], wait_s=0) == {child.pid: "SIGTERM"}
    kill.assert_called_once_with(child.pid, signal.SIGTERM)
    monkeypatch.setattr(m, "_leftover_state", mock.Mock(return_value="same"))
    kill.side_effect = [None, ProcessLookupError(), None, None, ProcessLookupError(), PermissionError()]
    assert m.stop_leftovers([item(child.pid, start)], wait_s=0) == {child.pid: "SIGTERM"}
    assert m.stop_leftovers([item(child.pid, start)], wait_s=0)[child.pid] == "unknown: still there after SIGKILL"
    assert m.stop_leftovers([item(child.pid, start)], wait_s=0) == {child.pid: "gone"}
    assert m.stop_leftovers([item(child.pid, start)], wait_s=0)[child.pid].startswith("error:")
    assert m.stop_leftovers([item(child.pid, None)], wait_s=0) == {child.pid: "unknown: its start cannot be read"}


def test_clear_leftovers_end_to_end(program, tmp_path, monkeypatch):
    child, start = program()
    home, kept = str(tmp_path), item(99999999, 1, False)
    monkeypatch.setenv("JANITOR_LEFTOVER_PIDS", str(child.pid))
    monkeypatch.setattr(m, "leftover_programs", mock.Mock(side_effect=[[item(child.pid, start), kept], [kept]]))
    m.clear_leftovers(home, wait_s=1)
    assert child.wait(timeout=8) == -signal.SIGTERM
    log = rows(m._log_path(home))
    assert len(log) == 1 and {k: log[0][k] for k in ("rule", "action", "path", "pid", "signal", "reason")} == dict(
        rule="leftover-program", action="stopped", path=kept["what"], pid=child.pid, signal="SIGTERM",
        reason="orphaned")
    listed = os.path.join(m._kipi_dir(home), "disk-janitor-last-leftovers.log")
    assert [(x["pid"], x["action"]) for x in rows(listed)] == [(kept["pid"], "listed")]
    m.clear_leftovers(home, wait_s=0)
    assert len(rows(m._log_path(home))) == 1 and len(rows(listed)) == 1


@pytest.mark.parametrize("real,now", [(False, False), (True, True)])
def test_clear_leftovers_guard_returns_before_reading(tmp_path, monkeypatch, real, now):
    if now:
        monkeypatch.setenv("JANITOR_NOW", "1")
    monkeypatch.delenv("JANITOR_LEFTOVER_PIDS", raising=False)
    monkeypatch.setattr(m, "leftover_programs", found := mock.Mock())
    monkeypatch.setattr(m, "_append_json", written := mock.Mock())
    m.clear_leftovers(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir) if real else str(tmp_path))
    assert found.call_count == written.call_count == 0


@pytest.mark.parametrize("case", ["keep", "off", "broken", "unknown", "gone", "other"])
def test_clear_leftovers_never_signals(program, tmp_path, monkeypatch, case):
    (child, start), home = program(), str(tmp_path)
    if case in ("off", "broken"):
        config = tmp_path / ".config" / "kipi"
        config.mkdir(parents=True)
        (config / "disk-janitor.json").write_text("{" if case == "broken" else '{"leftovers_apply": false}')
    found = None if case == "unknown" else [item(child.pid, start - 60 if case == "gone" else start, case != "keep")]
    monkeypatch.setenv("JANITOR_LEFTOVER_PIDS", "99999999" if case == "other" else str(child.pid))
    monkeypatch.setattr(m, "leftover_programs", mock.Mock(return_value=found))
    monkeypatch.setattr(m.os, "kill", kill := mock.Mock())
    m.clear_leftovers(home, wait_s=0)
    assert child.poll() is None and all(not call.args[1] for call in kill.call_args_list)
    assert rows(m._log_path(home)) == []
    listed = rows(os.path.join(m._kipi_dir(home), "disk-janitor-last-leftovers.log"))
    assert [x["action"] for x in listed] == ["unknown" if case == "unknown" else "listed"]


@pytest.mark.parametrize("out,alive,wanted", [(None, [True, True], "unknown"), (None, [False], "gone"),
                                              (None, [True, False], "gone"), ("Z ...", [True], "gone"),
                                              ("garbage", [True, True], "unknown")])
def test_leftover_state_rows(monkeypatch, out, alive, wanted):
    monkeypatch.setattr(m, "_pid_alive", mock.Mock(side_effect=alive))
    monkeypatch.setattr(m, "_leftover_run", mock.Mock(return_value=out))
    assert m._leftover_state(123, 1) == wanted


@pytest.mark.parametrize("reads", [0, 1])
def test_clear_leftovers_failed_ps(program, tmp_path, monkeypatch, capsys, reads):
    child, start, home = *program(True), str(tmp_path)
    monkeypatch.setenv("JANITOR_LEFTOVER_PIDS", str(child.pid))
    monkeypatch.setattr(m, "leftover_programs", mock.Mock(return_value=[item(child.pid, start)]))
    out = m._leftover_run("ps", "-p", str(child.pid), "-o", "stat=,lstart=")
    monkeypatch.setattr(m, "_leftover_run", mock.Mock(side_effect=([out] if reads else []) + [None, None]))
    monkeypatch.setattr(m.os, "kill", kill := mock.Mock(wraps=KILL))
    m.clear_leftovers(home, wait_s=0.01)
    wanted = "unknown: not read after SIGTERM" if reads else "unknown: its start cannot be read"
    assert [(x["action"], x["signal"]) for x in rows(m._log_path(home))] == [("unknown", wanted)]
    assert [c.args[1] for c in kill.call_args_list if c.args[1]] == [signal.SIGTERM] * reads
    assert child.poll() is None and "stopped" not in capsys.readouterr().out


def test_only_programs_without_a_parent_are_judged(monkeypatch):
    base = dict(pid=4242, ppid=1, uid=os.getuid(), rss_kb=2048, start=1, command="/bin/bash /tmp/x/a.sh --key SECRET123")
    other = [dict(ppid=5), dict(uid=-1), dict(pid=os.getpid()), dict(command=""), dict(start=m._now() - 60),
             dict(command="/usr/libexec/x"), dict(command="/tmp/F.app/F")]
    seen = [dict(rows=[base] + [dict(base, **x) for x in other]), None]
    monkeypatch.setattr(m, "_leftover_facts", mock.Mock(side_effect=seen))
    monkeypatch.setattr(m, "_leftover_verdict", lambda row, facts, home, look: (True, "script /tmp/x/a.py", "orphaned"))
    found = m.leftover_programs("/Users/x")
    assert [(x["pid"], x["start"], x["mb"], x["stop"]) for x in found] == [(4242, 1, 2.0, True)]
    assert "SECRET123" not in repr(found) and m.leftover_programs("/Users/x") is None


def test_floor_check_contains_leftover_faults(tmp_path, monkeypatch):
    home = os.path.realpath(str(tmp_path))
    monkeypatch.setenv("JANITOR_HOME", home)
    monkeypatch.setenv("JANITOR_FREE_GB", "100")
    monkeypatch.setattr(m, "clear_leftovers", mock.Mock(side_effect=ValueError("boom")))
    args = argparse.Namespace(floor_gb=5.0)
    assert m.floor_check(args, []) == 0
    log = rows(m._log_path(home))
    assert len(log) == 1 and log[0]["action"] == "error" and "boom" in log[0]["reason"]
    monkeypatch.setattr(m, "clear_leftovers", seen := mock.Mock())
    assert m.floor_check(args, []) == 0 and seen.call_args_list == [mock.call(home)]

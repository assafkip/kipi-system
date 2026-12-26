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
        assert isinstance(born := m._leftover_start(child.pid), int)
        return child, born
    yield start
    for child in children:
        if child.poll() is None:
            KILL(child.pid, signal.SIGKILL)
        child.wait(timeout=8)


def rows(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()] if Path(path).exists() else []


def item(pid, start, stop=True):
    return dict(pid=pid, start=start, age_h=2.0, mb=4.0, what="script /private/tmp/x/a.py",
                say="stop" if stop else "keep", stop=stop, why="orphaned" if stop else "keep it")


def test_stop_leftovers_signals_and_rechecks_start(program, monkeypatch):
    (plain, plain_start), (stubborn, stubborn_start) = program(), program(True)
    items = [item(plain.pid, plain_start), item(stubborn.pid, stubborn_start)]
    assert m.stop_leftovers(items, wait_s=1) == {plain.pid: "SIGTERM", stubborn.pid: "SIGKILL"}
    child, start = program(True)
    assert m.stop_leftovers([item(child.pid, start - 60)], wait_s=0) == {child.pid: "gone"}
    assert m._leftover_start(child.pid) == start
    monkeypatch.setattr(m, "_leftover_start", mock.Mock(side_effect=[start, start + 60]))
    monkeypatch.setattr(m.os, "kill", kill := mock.Mock())
    m.stop_leftovers([item(child.pid, start)], wait_s=0)
    kill.assert_called_once_with(child.pid, signal.SIGTERM)
    monkeypatch.setattr(m, "_leftover_start", mock.Mock(return_value=start))
    kill.side_effect = [None, ProcessLookupError()]
    assert m.stop_leftovers([item(child.pid, start)], wait_s=0) == {child.pid: "SIGTERM"}


@pytest.mark.parametrize("error,wanted", [(ProcessLookupError(), "gone"), (PermissionError(), "error:")])
def test_stop_leftovers_signal_errors(program, monkeypatch, error, wanted):
    child, start = program()
    monkeypatch.setattr(m, "_leftover_start", mock.Mock(return_value=start))
    monkeypatch.setattr(m.os, "kill", kill := mock.Mock(side_effect=error))
    got = m.stop_leftovers([item(child.pid, start)], wait_s=0)[child.pid]
    assert (got == wanted or wanted == "error:" and got.startswith(wanted)) and kill.call_count == 1


def test_clear_leftovers_end_to_end(program, tmp_path, monkeypatch):
    child, start = program()
    home, kept = str(tmp_path), item(99999999, 1, False)
    monkeypatch.setenv("JANITOR_LEFTOVER_PIDS", str(child.pid))
    monkeypatch.setattr(m, "leftover_programs", mock.Mock(side_effect=[[item(child.pid, start), kept], [kept]]))
    m.clear_leftovers(home, wait_s=1)
    assert m._leftover_start(child.pid) is None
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


@pytest.mark.parametrize("case", ["keep", "off", "unknown", "gone", "other"])
def test_clear_leftovers_never_signals(program, tmp_path, monkeypatch, case):
    (child, start), home = program(), str(tmp_path)
    if case == "off":
        config = tmp_path / ".config" / "kipi"
        config.mkdir(parents=True)
        (config / "disk-janitor.json").write_text('{"leftovers_apply": false}')
    found = None if case == "unknown" else [item(child.pid, start - 60 if case == "gone" else start, case != "keep")]
    monkeypatch.setenv("JANITOR_LEFTOVER_PIDS", "99999999" if case == "other" else str(child.pid))
    monkeypatch.setattr(m, "leftover_programs", mock.Mock(return_value=found))
    monkeypatch.setattr(m.os, "kill", kill := mock.Mock())
    m.clear_leftovers(home, wait_s=0)
    assert child.poll() is None and all(not call.args[1] for call in kill.call_args_list)
    assert rows(m._log_path(home)) == []
    listed = rows(os.path.join(m._kipi_dir(home), "disk-janitor-last-leftovers.log"))
    assert [x["action"] for x in listed] == ["unknown" if case == "unknown" else "listed"]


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

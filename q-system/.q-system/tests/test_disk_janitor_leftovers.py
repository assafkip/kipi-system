"""disk_janitor.py --leftovers: what a run of ours left behind, and what has to stay (ASK-7424)."""
import os
import sys
from unittest import mock
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import _load  # noqa: E402

m = _load("janitor_leftovers", os.path.join(os.path.dirname(__file__), "..", "scripts", "disk_janitor.py"))
NOW, PID = 2000000000, 4242
SERVER = "/private/var/folders/aa/bb/T/tmp.X/server.py"
UNTIL = "9999-01-01T00:00:00Z"
BASE = "CLAUDECODE=1"
NOT_TEMP = "its file is not in a temp, scratch, review or worktree folder"


def row(command="python3 " + SERVER, pid=PID, **changes):
    return dict(dict(pid=pid, ppid=1, uid=os.getuid(), rss_kb=2048, start=NOW - 7200, command=command), **changes)


def facts(**changes):
    return dict(dict(rows=[row("/usr/bin/codex", 999)], jobs=set(), plists="", sessions={"open-session"},
                     lanes=[("ASK-100", "/lane/open")]), **changes)


CASES = [
    ("python3 " + SERVER, {}, {}, BASE, True, ""),
    ('/opt/homebrew/Python.app/Contents/MacOS/Python -c "while True: pass"', {}, {}, BASE, True, ""),
    ('/opt/homebrew/bin/bash -c "sleep 9"', {}, {}, BASE, True, ""),
    ("/Users/x/.config/kipi/review-trees/a/b", {}, {}, BASE, True, ""),
    ("python3 worker.py", {}, {}, BASE, True, ""),
    ("python3 worker.py", {"lanes": [("ASK-7", "/Users/x/.local/state/kipi/wt/t")]}, {}, BASE, False, "lane ASK-7 is open"),
    ("/Users/x/.local/state/kipi/wt/t/.venv/bin/python -m pkg", {}, {}, BASE, True, ""),
    ("python3 " + SERVER, {"jobs": {PID}}, {}, BASE, False, "a launchd job"),
    ("python3 -Wignore::DeprecationWarning /opt/svc/daemon.py", {}, {}, BASE, False, NOT_TEMP),
    ("bash -o pipefail /opt/svc/daemon.sh", {}, {}, BASE, False, NOT_TEMP),
    ("python3 " + SERVER, {}, {"start": NOW - 100}, BASE, False, "younger than an hour"),
    ("python3 " + SERVER, {"plists": SERVER}, {}, BASE, False, "a launchd plist names it"),
    ('bash -c "/private/var/folders/aa/bb/T/F.app/Contents/MacOS/F"', {}, {}, BASE, False, "it names an app"),
    ("python3 " + SERVER, {}, {}, BASE + " open-session", False, "its session is open"),
    ("python3 " + SERVER, {}, {}, BASE + " CLAUDE_PID=776 OPENCODE_PID=777", False, "its run still works"),
    ("python3 " + SERVER, {}, {}, BASE + " CODEX_SESSION=1", False, "a Codex session is open"),
    ("python3 " + SERVER, {}, {}, BASE + " ask-100,", False, "lane ASK-100 is open"),
    ("python3 " + SERVER, {"rows": [row("worker --pid 4242", 1000)]}, {}, BASE, False, "another program names it"),
    ("python3 " + SERVER, {}, {}, "", False, "its owner cannot be read"),
    ("python3 " + SERVER, {}, {}, "OTHER=1", False, "no run of ours started it"),
    ("Python -P -m chief.telegram_in --chat x", {}, {}, BASE, False, NOT_TEMP),
    ("python3 /opt/svc/daemon.py -c settings.json", {}, {}, BASE, False, NOT_TEMP),
    ("/private/var/folders/aa/bb/T/AppTranslocation/U/d/F.app/Contents/MacOS/F", {}, {}, BASE, False, NOT_TEMP),
]


@pytest.mark.parametrize("command,fc,rc,env,stop,why", CASES)
def test_verdict(command, fc, rc, env, stop, why):
    look = lambda pid, text: (env, ["/Users/x/.local/state/kipi/wt/t"])  # noqa: E731
    with mock.patch.object(m, "_now", return_value=NOW), mock.patch.object(m, "_pid_alive", lambda pid: pid == 777):
        got = m._leftover_verdict(row(command, **rc), facts(**fc), "/Users/x", look)
    assert got[0] is stop
    assert got[2] == ("its parent is gone, its run has ended, 2.0 h old" if stop else why)
    assert command != "Python -P -m chief.telegram_in --chat x" or got[1] == "module chief.telegram_in"
    assert command != "python3 worker.py" or got[1] == "script /Users/x/.local/state/kipi/wt/t/worker.py"
    assert not command.endswith(" -m pkg") or got[1] == "program " + command.split()[0]


def test_only_a_living_session_and_an_open_lane_count(tmp_path, monkeypatch):
    live = os.getpid()
    monkeypatch.setattr(m, "_pid_alive", lambda pid: pid == live)
    assert m._leftover_sessions(str(tmp_path)) is None
    folder = tmp_path / ".claude" / "sessions"
    folder.mkdir(parents=True)
    sid = "12345678-1234-1234-1234-123456789abc"
    (folder / ("%d.json" % live)).write_text(m.json.dumps(dict(pid=live, sessionId=sid)))
    (folder / "dead.json").write_text(m.json.dumps(dict(pid=999999, sessionId="dead-session")))
    assert m._leftover_sessions(str(tmp_path)) == {sid, m.short_session_id(sid)}
    (folder / ("%d.json" % live)).write_text("{")
    assert m._leftover_sessions(str(tmp_path)) is None
    (tmp_path / ".git").mkdir()
    folder = tmp_path / ".config" / "kipi" / "lanes"
    folder.mkdir(parents=True)
    (folder / "open.json").write_text(m.json.dumps(dict(issue="open", until=UNTIL, worktree=str(tmp_path))))
    (folder / "expired.json").write_text(m.json.dumps(dict(issue="expired", until="1970-01-01T00:00:00Z")))
    (folder / "ended.json").write_text(m.json.dumps(dict(issue="ended", until=UNTIL, ended="2026-12-26")))
    (folder / "null.json").write_text(m.json.dumps(dict(issue="null", until=UNTIL, ended=None, worktree="/w")))
    assert sorted(m._leftover_lanes(str(tmp_path))) == [("null", "/w"), ("open", "")]


def test_what_ps_and_lsof_say(monkeypatch):
    command = "python3 " + SERVER
    said = {"-E": command + " TOKEN=SECRET123", "-axww": "garbage\n 7 1 501 64 Thu Dec 24 05:08:25 2026 " + command,
            "-a": "n/tmp/x\nfcwd\nn/work\n"}
    monkeypatch.setattr(m, "_leftover_run", lambda *args: said[args[1]])
    assert m._leftover_look(1, command) == ("TOKEN=SECRET123", ["/work", "/tmp/x"])
    assert m._leftover_look(1, "another program")[0] == ""
    assert m._leftover_rows() == [dict(pid=7, ppid=1, uid=501, rss_kb=64, start=1798088905, command=command)]


def test_the_list_names_leftovers_and_no_argument(monkeypatch, capsys):
    rows = [row("/Library/P.app/Contents/MacOS/Python " + SERVER + " token=SECRET123"), row(pid=1001, ppid=7),
            row(pid=1002, uid=os.getuid() + 1), row(pid=1003, start=NOW - 100), row("/usr/libexec/x", pid=1004)]
    monkeypatch.setattr(m, "_now", lambda: NOW)
    monkeypatch.setattr(m, "_leftover_facts", lambda home: facts(rows=rows))
    monkeypatch.setattr(m, "_leftover_look", lambda pid, command: (BASE, []))
    found = m.leftover_programs("/Users/x")
    assert [(item["pid"], item["stop"]) for item in found] == [(PID, True)]
    assert "SECRET123" not in repr(found)
    assert m.main(["--leftovers"]) == 0
    output = capsys.readouterr().out
    assert len(output.splitlines()) == 1 and "SECRET123" not in output
    monkeypatch.setattr(m, "_leftover_facts", lambda home: None)
    pytest.raises(SystemExit, m.main, ["--leftovers"])

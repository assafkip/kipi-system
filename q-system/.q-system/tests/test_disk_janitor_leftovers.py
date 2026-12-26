"""The verdict for a program left behind by a run (ASK-7424)."""
import os
import sys
from unittest import mock
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import _load  # noqa: E402

m = _load("janitor_leftovers", os.path.join(os.path.dirname(__file__), "..", "scripts", "disk_janitor.py"))
NOW, PID, UNTIL = 2000000000, 4242, "9999-01-01T00:00:00Z"
SERVER = "/private/var/folders/aa/bb/T/tmp.X/server.py"
BASE, P = "CLAUDECODE=1", "python3 " + SERVER
NOT_TEMP = "its file is not in a temp, scratch, review or worktree folder"


def row(command=P, pid=PID, **changes):
    return dict(dict(pid=pid, ppid=1, uid=os.getuid(), rss_kb=2048, start=NOW - 7200, command=command), **changes)


def facts(**changes):
    return dict(dict(rows=[row("/usr/bin/codex", 999)], jobs=set(), plists="", sessions={"open-session"},
                     lanes=[("ASK-100", "/lane/open")]), **changes)
CASES = [
    ('/opt/homebrew/Python.app/Contents/MacOS/Python -c "while True: pass"', {}, {}, BASE, True, ""),
    ("/Users/x/.local/state/kipi/wt/t/.venv/bin/python -m pkg", {}, {}, BASE, True, ""),
    ("bash -o pipefail /opt/svc/daemon.sh", {}, {}, BASE, False, NOT_TEMP),
    (P, {}, {}, BASE + " CLAUDE_PID=777 OPENCODE_PID=776", False, "its run still works"),
    (P, {}, {}, BASE + " ask-100,", False, "lane ASK-100 is open"),
    ("/Users/x/.config/kipi/review-trees/a/b", {}, {}, BASE, True, ""),
    (P, {}, {}, "", False, "its owner cannot be read"),
    (P, {"lanes": [("ASK-7", "/Users/x/.local/state/kipi/wt/t")]}, {}, BASE, False, "lane ASK-7 is open"),
    (P, {"jobs": {PID}}, {}, BASE, False, "a launchd job"),
    (P, {}, {"start": NOW - 100}, BASE, False, "younger than an hour"),
    (P, {"plists": SERVER}, {}, BASE, False, "a launchd plist names it"),
    ('bash -c "/private/var/folders/aa/bb/T/F.app/Contents/MacOS/F"', {}, {}, BASE, False, "it names an app"),
    (P, {}, {}, BASE + " open-session", False, "its session is open"),
    (P, {}, {}, BASE + " CODEX_SESSION=1", False, "a Codex session is open"),
    (P, {"rows": [row("worker --pid 4242", 1000)]}, {}, BASE, False, "another program names it"),
    ("Python -P -m chief.telegram_in --chat x", {}, {}, BASE, False, NOT_TEMP),
    ("python3 -Wignore::DeprecationWarning /opt/svc/daemon.py -c settings.json", {}, {}, BASE, False, NOT_TEMP),
    ("/private/var/folders/aa/bb/T/AppTranslocation/U/d/F.app/Contents/MacOS/F", {}, {}, BASE, False, NOT_TEMP),
    ('python3 -c "while True: pass"', {"rows": []}, {}, "CODEX_SANDBOX=seatbelt", True, ""),
    ("python3 /var/folders/aa/bb/T/tmp.X/server.py", {"rows": []}, {},
     "CODEX_COMPANION=1 CODEX_HOME=/ KIPI_X=x OPENCODE_CONFIG_CONTENT=x", False, "no run of ours started it"),
    ("python3 worker.py", {}, {}, "OPENCODE=1 OPENCODE_PID=776", True, ""),
    ("python3 /tmp/claude-501/s/1/server.py", {}, {}, "CLAUDE_PID=776 OPENCODE_PID=777", False, "its run still works"),
    ("python3 /private/tmp/claude-501/s/1/server.py", {}, {}, "", True, ""),
    ("python3 /Users/x/.config/kipi/review-scratch/run.Ab1/s.py", {}, {}, BASE, True, ""),
    ("python3 /Users/x/projects/p/.claude/worktrees/agent-1/s.py", {}, {}, BASE, True, ""),
    ("python3 /Users/x/.cache/sana-work/a/s.py", {}, {}, BASE, True, ""),
    (P, {}, {}, "TMPDIR=/private/var/folders/aa/bb/T//opencode/build-776.Ab1/kimi-box.x", True, ""),
    (P, {}, {}, "TMPDIR=/private/var/folders/aa/bb/T//opencode/build-777.Ab1/kimi-box.x", False,
     "its run still works"),
    (P, {}, {}, "TMPDIR=/Users/x/.config/kipi/review-scratch/run.Ab1/kimi-box.x", True, ""),
    (P, {}, {}, "XPC_SERVICE_NAME=com.kipi.a", False, "no run of ours started it"),
]


@pytest.mark.parametrize("command,fc,rc,env,stop,why", CASES)
def test_verdict(command, fc, rc, env, stop, why):
    look = lambda pid, text: (env, ["/Users/x/.local/state/kipi/wt/t"])  # noqa: E731
    with mock.patch.object(m, "_now", return_value=NOW), mock.patch.object(m, "_pid_alive", lambda pid: pid == 777):
        got = m._leftover_verdict(row(command, **rc), facts(**fc), "/Users/x", look)
    assert (got[0], got[2]) == (stop, why or "its parent is gone, its run has ended, 2.0 h old")


def test_sessions_and_lanes(tmp_path, monkeypatch):
    live = os.getpid()
    monkeypatch.setattr(m, "_pid_alive", lambda pid: pid == live)
    pytest.raises(OSError, m._leftover_sessions, str(tmp_path))
    folder = tmp_path / ".claude" / "sessions"
    folder.mkdir(parents=True)
    sid = "12345678-1234-1234-1234-123456789abc"
    (folder / ("%d.json" % live)).write_text(m.json.dumps(dict(pid=live, sessionId=sid)))
    (folder / "dead.json").write_text(m.json.dumps(dict(pid=999999, sessionId="dead-session")))
    (folder / "776.json").write_text("{")
    assert m._leftover_sessions(str(tmp_path)) == {sid, m.short_session_id(sid)}
    (folder / ("%d.json" % live)).write_text("{")
    pytest.raises(ValueError, m._leftover_sessions, str(tmp_path))
    pytest.raises(OSError, m._leftover_lanes, str(tmp_path))
    (tmp_path / ".git").mkdir()
    folder = tmp_path / ".config" / "kipi" / "lanes"
    folder.mkdir(parents=True)
    (folder / "ignored").write_text("{")
    (folder / "gone.json").symlink_to(folder / "absent")
    (folder / "open.json").write_text(m.json.dumps(dict(issue="open", until=UNTIL, worktree=str(tmp_path))))
    (folder / "expired.json").write_text(m.json.dumps(dict(issue="expired", until="1970-01-01T00:00:00Z")))
    (folder / "ended.json").write_text(m.json.dumps(dict(issue="ended", ended="2026-12-26")))
    (folder / "null.json").write_text(m.json.dumps(dict(issue="null", until=UNTIL, ended=None, worktree=None)))
    assert sorted(m._leftover_lanes(str(tmp_path))) == [("null", ""), ("open", "")]
    for text, error in (("{", ValueError), ("{}", KeyError)):
        (folder / "bad.json").write_text(text)
        pytest.raises(error, m._leftover_lanes, str(tmp_path))
    (folder / "bad.json").unlink()
    (folder / "folder.json").mkdir()
    pytest.raises(OSError, m._leftover_lanes, str(tmp_path))


def test_reads_and_facts(monkeypatch, tmp_path):
    said = {"-E": P + " TOKEN=SECRET123", "-axww": "garbage\n\n 7 1 501 64 Thu Dec 24 05:08:25 2026 " + P,
            "-a": "n/tmp/x\nfcwd\nn/work\n"}
    monkeypatch.setattr(m, "_leftover_run", lambda *args: said[args[1]])
    assert m._leftover_look(1, P) == ("TOKEN=SECRET123", ["/work", "/tmp/x", "/work"])
    garbage = dict(pid=0, ppid=0, uid=-1, rss_kb=0, start=0, command="garbage")
    assert m._leftover_rows() == [garbage, dict(pid=7, ppid=1, uid=501, rss_kb=64, start=1798088905, command=P)]
    command = "python3 /private/tmp/claude-501/s/1/server.py"
    monkeypatch.setattr(m, "_now", lambda: NOW)
    for ps, lsof in ((None, ""), ("other", "fcwd\nn/work\n"), ("same", None), ("same", "n/tmp/x\n")):
        said = {"-E": command if ps == "same" else ps, "-a": lsof}
        monkeypatch.setattr(m, "_leftover_run", lambda *args: said[args[1]])
        assert m._leftover_look(PID, command) == (None, None)
    got = m._leftover_verdict(row(command), facts(rows=[]), "/Users/x", m._leftover_look)
    assert (got[0], got[2]) == (False, "its owner cannot be read")
    monkeypatch.setattr(m, "_leftover_rows", lambda: [])
    monkeypatch.setattr(m, "_leftover_run", lambda *args: "9 0 worker")
    monkeypatch.setattr(m, "_leftover_sessions", lambda home: set())
    monkeypatch.setattr(m, "_leftover_lanes", lambda home: [])
    monkeypatch.setattr(m, "_leftover_texts", lambda *args: [])
    assert m._leftover_facts(str(tmp_path))["jobs"] == {9}
    monkeypatch.setattr(m, "_leftover_sessions", mock.Mock(side_effect=ValueError))
    assert m._leftover_facts(str(tmp_path)) is None


def test_review_run_lives(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "_pid_alive", lambda pid: pid == 777)
    folder = tmp_path / "review-scratch" / "run.Ab1"
    folder.mkdir(parents=True)
    text = "TMPDIR=%s/kimi-box.x" % folder
    marker = folder / ".review-pid"
    assert m._leftover_run_lives(text) is True
    for value, wanted in (("777", True), ("776", False), ("bad", True)):
        marker.write_text(value)
        assert m._leftover_run_lives(text) is wanted
    with mock.patch.object(m.Path, "read_text", side_effect=PermissionError()):
        assert m._leftover_run_lives(text) is True
    ctx = tmp_path / "review-scratch" / "ctx.Z9"
    ctx.mkdir()
    assert m._leftover_run_lives("TMPDIR=%s/kimi-box.x" % ctx) is True
    assert m._leftover_run_lives("/x/opencode/build-776.A /x/opencode/build-777.B") is True
    assert m._leftover_run_lives("no run folder") is None

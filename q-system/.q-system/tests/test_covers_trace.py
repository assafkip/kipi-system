"""covers-trace.py turns a file trace into a test's `covers`, and says when one is not true (ASK-7719)."""
import importlib.util
import subprocess
import time
from collections import Counter
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "covers-trace.py"
_spec = importlib.util.spec_from_file_location("covers_trace_cli", SCRIPT)
reads = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reads)

FILES = {"a/one.py", "a/two.py", "b/x.json", "b/y.json", "b/z.json", "top.sh"}
KINDS = Counter((str(Path(p).parent), Path(p).suffix) for p in FILES)


def _row(*opened, rc=0, to=False):
    return {"rc": rc, "to": to, "s": 1, "open": list(opened)}


def test_covers_are_the_files_opened_and_a_folder_read_whole():
    globs, why = reads.verdict(_row("a/one.py", "b/x.json", "b/y.json", "b/z.json", "b", "not/tracked"), FILES, KINDS)
    assert (globs, why) == (["a/one.py", "b/*.json"], None)
    # Read in part, a folder is named file by file: a glob would claim a file it never opened.
    assert reads.verdict(_row("b/x.json", "b/y.json"), FILES, KINDS)[0] == ["b/x.json", "b/y.json"]


def test_a_trace_that_proves_nothing_keeps_the_test_on_every_change(monkeypatch):
    monkeypatch.setattr(reads, "MAX_GLOBS", 1)
    for row, word in ((None, "no complete"), (_row("a/one.py", rc=1), "no complete"),
                      (_row("a/one.py", to=True), "no complete"),
                      (_row("a/one.py", ".git/objects/pack/p.pack"), "through git"),
                      (_row("a/one.py", ".git/index"), "through git"),
                      (_row("not/tracked"), "no file"),
                      (_row("a/one.py", "a/two.py", "top.sh"), "more than 1")):
        globs, why = reads.verdict(row, FILES, KINDS)
        assert globs is None and word in why, (row, why)


def test_a_git_read_that_decides_nothing_says_so_by_hand():
    row = _row("a/one.py", ".git/index")
    assert reads.verdict(row, FILES, KINDS, "the script under test asks git where it is")[0] == ["a/one.py"]


class _Picker:
    """The two questions `check` asks the real picker."""
    covers_matches = staticmethod(lambda glob, path: glob == path)
    mention_index = staticmethod(lambda declared: None)
    tests_mentioning = staticmethod(lambda path, declared, index: {"t.py"} if path == "a/two.py" else set())
    read_declared = staticmethod(lambda root: ({"t.py": ""}, {}, {}))
    read_code = staticmethod(lambda root: ({}, set()))
    name_index = staticmethod(lambda texts: None)
    executable_text = staticmethod(str)
    is_code = staticmethod(lambda path: path.endswith(".py"))
    callers_tests = staticmethod(lambda path, live, names, covers: set(covers) if path == "a/part.py" else set())


def test_covers_that_miss_an_opened_file_are_red_by_name(monkeypatch, capsys):
    monkeypatch.setattr(reads, "load", lambda name: _Picker)
    monkeypatch.setattr(reads, "tracked", lambda: FILES | {"t.py", "a/part.py"})
    monkeypatch.setattr(reads, "scanning", lambda cs: {"t.py": ["a/one.py"], "always.py": None})
    # a/two.py is picked by its name in the test, so covers need not say it.
    assert reads.check({"t.py": _row("t.py", "a/one.py", "a/two.py")}) == 0
    # a/part.py is used by a file t.py covers: the picker's step out reaches it.
    assert reads.check({"t.py": _row("a/one.py", "a/part.py")}) == 0
    assert reads.check({"t.py": _row("a/one.py", "top.sh")}) == 1
    assert "top.sh" in capsys.readouterr().out
    # `always` on a test whose trace gives covers: counted, and red past the limit.
    rows = {"t.py": _row("a/one.py"), "always.py": _row("top.sh")}
    assert reads.check(rows) == 0
    monkeypatch.setattr(reads, "MAX_LEFT", 0)
    assert reads.check(rows) == 1
    # A git read nobody gave a reason for.
    monkeypatch.setattr(reads, "scanning", lambda cs: {"t.py": ["a/one.py"]})
    assert reads.check({"t.py": _row("a/one.py", ".git/index")}) == 1
    assert "through git" in capsys.readouterr().out
    # A missing trace is not a pass, nor is the trace of a red run.
    assert reads.check({"t.py": _row("a/one.py", rc=1)}) == 1
    assert reads.check({}) == 1
    assert "NOT PROVEN" in capsys.readouterr().out


def test_the_trace_ends_when_the_test_does(tmp_path):
    """A strace that waits, as the real one does, for the process the test left behind."""
    fake = tmp_path / "strace"
    fake.write_text('#!/bin/bash\nwhile [ "$1" != sh ]; do shift; done\n'
                    'trap "echo flushed > ' + str(tmp_path / "raw") + '; exit 0" TERM\n"$@"\nsleep 60 & wait\n')
    fake.chmod(0o755)
    rc = tmp_path / "rc"
    rc.write_text("")
    start = time.monotonic()
    got = subprocess.run(["bash", "-c", reads.UNTIL_THE_TEST_ENDS, "trace", str(fake), str(tmp_path / "raw"),
                          str(rc), "bash", "-c", "exit 7"], timeout=50)
    assert got.returncode == 7, "the test's own result, not strace's"
    assert time.monotonic() - start < 40
    assert (tmp_path / "raw").read_text() == "flushed\n"


def test_the_raw_trace_is_read_as_strace_writes_it(tmp_path, monkeypatch):
    monkeypatch.setattr(reads, "ROOT", tmp_path)
    raw = tmp_path / "t.raw"
    raw.write_text("\n".join([
        f'12 openat(AT_FDCWD<{tmp_path}/a>, "one.py", O_RDONLY) = 3<{tmp_path}/a/one.py>',
        f'12 openat(5<{tmp_path}/b>, "x.json", O_RDONLY|O_CLOEXEC) = 4<{tmp_path}/b/x.json>',
        f'13 execve("{tmp_path}/top.sh", ["top.sh"], 0x7ffd /* 9 vars */) = 0',
        f'13 openat(AT_FDCWD<{tmp_path}>, "gone.py", O_RDONLY) = -1 ENOENT (No such file or directory)',
        '13 openat(AT_FDCWD</tmp>, "/etc/hosts", O_RDONLY) = 3</etc/hosts>']))
    assert reads.opened(raw) == ["a/one.py", "b/x.json", "top.sh"]

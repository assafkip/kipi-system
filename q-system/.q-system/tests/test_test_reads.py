"""test-reads.py turns a file trace into a test's `covers`, and says when one is not true (ASK-7719)."""
import importlib.util
from collections import Counter
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "test-reads.py"
_spec = importlib.util.spec_from_file_location("test_reads_cli", SCRIPT)
reads = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reads)

FILES = {"a/one.py", "a/two.py", "b/x.json", "b/y.json", "b/z.json", "top.sh"}
KINDS = Counter((str(Path(p).parent), Path(p).suffix) for p in FILES)


def _row(*opened, rc=0, to=False):
    return {"rc": rc, "to": to, "s": 1, "open": list(opened)}


def test_covers_are_the_files_opened_and_a_folder_read_whole():
    globs, why = reads.verdict(_row("a/one.py", "b/x.json", "b/y.json", "b/z.json", "b", "not/tracked"), FILES, KINDS)
    assert (globs, why) == (["a/one.py", "b/*.json"], None)


def test_a_trace_that_proves_nothing_keeps_the_test_on_every_change(monkeypatch):
    monkeypatch.setattr(reads, "MAX_FILES", 2)
    for row, word in ((None, "no complete"), (_row("a/one.py", rc=1), "no complete"),
                      (_row("a/one.py", to=True), "no complete"),
                      (_row("a/one.py", ".git/objects/pack/p.pack"), "through git"),
                      (_row("a/one.py", ".git/index"), "through git"),
                      (_row("not/tracked"), "no file"),
                      (_row("a/one.py", "a/two.py", "top.sh"), "more than 2")):
        globs, why = reads.verdict(row, FILES, KINDS)
        assert globs is None and word in why, (row, why)


class _Picker:
    """The two questions `check` asks the real picker."""
    covers_matches = staticmethod(lambda glob, path: glob == path)
    mention_index = staticmethod(lambda declared: None)
    tests_mentioning = staticmethod(lambda path, declared, index: {"t.py"} if path == "a/two.py" else set())
    read_declared = staticmethod(lambda root: ({"t.py": ""}, {}, {}))


def test_covers_that_miss_an_opened_file_are_red_by_name(monkeypatch, capsys):
    monkeypatch.setattr(reads, "load", lambda name: _Picker)
    monkeypatch.setattr(reads, "tracked", lambda: FILES | {"t.py"})
    monkeypatch.setattr(reads, "scanning", lambda cs: {"t.py": ["a/one.py"], "always.py": None})
    # a/two.py is picked by its name in the test, so covers need not say it.
    assert reads.check({"t.py": _row("t.py", "a/one.py", "a/two.py")}) == 0
    assert reads.check({"t.py": _row("a/one.py", "top.sh")}) == 1
    assert "top.sh" in capsys.readouterr().out
    # `always` on a test whose trace gives covers: counted, and red past the limit.
    rows = {"t.py": _row("a/one.py"), "always.py": _row("top.sh")}
    assert reads.check(rows) == 0
    monkeypatch.setattr(reads, "MAX_LEFT", 0)
    assert reads.check(rows) == 1
    # A missing trace is not a pass.
    assert reads.check({}) == 1
    assert "NOT PROVEN" in capsys.readouterr().out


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

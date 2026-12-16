"""ASK-7196: wired() calls a tracked test unwired only on a real pathspec miss.

Scar 2026-12-15 22:02: a fixture's `git init`, run with GIT_DIR/GIT_WORK_TREE exported at a
linked worktree's gitdir, wrote core.worktree into the repo's SHARED config. Every tree of that
repo then answered `git ls-files --error-unmatch` with rc 128, wired() read that as "not
tracked", and the repair pass stripped every ruled section of five agent files.

Everything runs in a tmp repo with HOME pointed at tmp, so no live settings, plists or rule
files are read.
"""
import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parent / "rule_gate.py"
GIT_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")


def _git(*args, cwd, env=None):
    base = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    base.update(env or {})
    return subprocess.run(["git", *args], cwd=cwd, env=base, capture_output=True, text=True)


@pytest.fixture
def gate(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for v in GIT_VARS:
        monkeypatch.delenv(v, raising=False)
    spec = importlib.util.spec_from_file_location("rule_gate_under_test", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def repo(tmp_path):
    main = tmp_path / "main"
    (main / "tests").mkdir(parents=True)
    (main / "tests" / "test_tracked.py").write_text("RULE-X\n")
    _git("init", "-q", cwd=main)
    _git("add", ".", cwd=main)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i", cwd=main)
    (main / "tests" / "test_untracked.py").write_text("RULE-X\n")
    wt = tmp_path / "wt"
    assert _git("worktree", "add", "-q", str(wt), cwd=main).returncode == 0
    return main, wt


def _pollute_shared_config(tmp_path, wt):
    """The 22:02 event: `git init` under exported GIT_DIR/GIT_WORK_TREE at a worktree gitdir."""
    gd = _git("rev-parse", "--absolute-git-dir", cwd=wt).stdout.strip()
    fx = tmp_path / "fx"
    fx.mkdir()
    _git("init", "-q", cwd=fx, env={"GIT_DIR": gd, "GIT_INDEX_FILE": gd + "/index", "GIT_WORK_TREE": str(fx)})


def test_tracked_is_wired_and_untracked_is_not(gate, repo):
    main, _ = repo
    assert gate.wired(str(main / "tests" / "test_tracked.py")) is True
    assert gate.wired(str(main / "tests" / "test_untracked.py")) is False


def test_git_that_cannot_answer_is_not_read_as_untracked(gate, repo, tmp_path):
    main, wt = repo
    _pollute_shared_config(tmp_path, wt)
    tracked = main / "tests" / "test_tracked.py"
    # negative self-test: the pollution really breaks git for the main tree
    rc = _git("ls-files", "--error-unmatch", str(tracked), cwd=main).returncode
    assert rc not in (0, 1), rc
    assert gate.wired(str(tracked)) is True


def test_a_test_file_in_no_git_tree_is_not_wired(gate, tmp_path):
    # PR #1260 r1: git also answers rc 128 here, and that must stay a no
    loose = tmp_path / "norepo" / "tests" / "test_enf.py"
    loose.parent.mkdir(parents=True)
    loose.write_text("RULE-X\n")
    assert _git("ls-files", "--error-unmatch", str(loose), cwd=loose.parent).returncode == 128
    assert gate.wired(str(loose)) is False


def test_an_inherited_git_dir_does_not_redirect_the_read(gate, repo, tmp_path, monkeypatch):
    main, _ = repo
    other = tmp_path / "other"
    other.mkdir()
    _git("init", "-q", cwd=other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert gate.wired(str(main / "tests" / "test_tracked.py")) is True
    assert gate.wired(str(main / "tests" / "test_untracked.py")) is False

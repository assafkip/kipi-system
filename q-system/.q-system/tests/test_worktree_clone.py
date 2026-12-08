#!/usr/bin/env python3
"""Pins worktree-clone.py (ASK-6653).

A cloned tree must equal <base> byte for byte, report a clean `git status`, and
stay independent of its source on write. A dirty source file must not leak in.
The fallback (clone disabled) must give the same tree. Real git repos under
tmp_path only; nothing touches a live checkout.
"""
import os
import subprocess
import sys

import pytest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "worktree-clone.py")
DARWIN = sys.platform == "darwin"


def g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    g(r, "init", "-q", "-b", "main")
    g(r, "config", "user.email", "t@example.com")
    g(r, "config", "user.name", "t")
    (r / "a.txt").write_text("alpha\n")
    (r / "sub").mkdir()
    (r / "sub" / "b.bin").write_bytes(bytes(range(256)) * 64)
    (r / "run.sh").write_text("#!/bin/sh\n")
    os.chmod(r / "run.sh", 0o755)
    os.symlink("a.txt", r / "link")
    g(r, "add", "-A")
    g(r, "commit", "-q", "-m", "one")
    return r


def make(repo, tmp_path, name, env=None, base="HEAD"):
    tree = tmp_path / name
    e = dict(os.environ, **(env or {}))
    r = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--tree", str(tree),
                        "--base", base, "--branch", "br-" + name], capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    return tree, r.stdout.strip()


def snapshot(root):
    out = {}
    for d, _, fs in os.walk(root):
        if ".git" in d.split(os.sep):
            continue
        for f in fs:
            if f == ".git" and d == str(root):
                continue  # a worktree's .git is a pointer file; not content
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root)
            out[rel] = (os.readlink(p) if os.path.islink(p) else open(p, "rb").read(), os.stat(p, follow_symlinks=False).st_mode & 0o111)
    return out


def test_clone_equals_base_clean_and_independent(repo, tmp_path):
    tree, mode = make(repo, tmp_path, "t1")
    if DARWIN:
        assert mode.startswith("clone "), mode
    assert g(tree, "status", "--porcelain") == ""
    assert snapshot(tree) == snapshot(repo)
    (tree / "a.txt").write_text("changed in clone\n")
    assert (repo / "a.txt").read_text() == "alpha\n"  # write in clone does not touch source


def test_dirty_source_file_does_not_leak(repo, tmp_path):
    (repo / "a.txt").write_text("DIRTY\n")
    (repo / "sub" / "b.bin").unlink()
    tree, mode = make(repo, tmp_path, "t2")
    if DARWIN:
        assert mode == "clone 2/4", mode  # 4 tracked, the 2 dirty ones not offered
    assert (tree / "a.txt").read_text() == "alpha\n"
    assert (tree / "sub" / "b.bin").read_bytes() == bytes(range(256)) * 64
    assert g(tree, "status", "--porcelain") == ""


def test_base_differs_from_source_head(repo, tmp_path):
    base = g(repo, "rev-parse", "HEAD").strip()
    (repo / "a.txt").write_text("two\n")
    (repo / "new.txt").write_text("new\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", "two")
    tree, _ = make(repo, tmp_path, "t3", base=base)
    assert (tree / "a.txt").read_text() == "alpha\n"
    assert not (tree / "new.txt").exists()
    assert g(tree, "status", "--porcelain") == ""


def test_fallback_when_clone_disabled(repo, tmp_path):
    tree, mode = make(repo, tmp_path, "t4", env={"KIPI_WORKTREE_CLONE": "0"})
    assert mode == "plain"
    assert g(tree, "status", "--porcelain") == ""
    assert snapshot(tree) == snapshot(repo)


def test_clone_failure_falls_back_to_plain(repo, tmp_path, monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("worktree_clone", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "_clonefile", lambda: (lambda s, d, f: -1))  # a non-APFS volume
    tree = tmp_path / "t5"
    assert mod.main(["--repo", str(repo), "--tree", str(tree), "--base", "HEAD", "--branch", "br-t5"]) == 0
    assert capsys.readouterr().out.strip() == "plain"
    assert g(tree, "status", "--porcelain") == ""
    assert snapshot(tree) == snapshot(repo)


def test_a_submodule_entry_is_never_offered_for_cloning():
    # A gitlink is a directory in the source; clonefile would copy it whole.
    out = (b"100644 blob aaaa\tsrc/a.py\0"
           b"160000 commit bbbb\tvendor/sub\0"
           b"120000 blob cccc\tlink\0")
    import importlib.util
    spec = importlib.util.spec_from_file_location("worktree_clone_tb", SCRIPT)
    wc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wc)
    assert wc.tracked_blobs(out) == [b"src/a.py", b"link"]

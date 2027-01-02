#!/usr/bin/env python3
"""ASK-7790. What a tree's own git folder holds is saved before the tree goes: files our
hooks leave there, and work git names nowhere else. Measured 2026-12-26: such leftovers
kept 10 trees, 1.3 GB, for good. Real git repos under tmp_path."""
import os
import subprocess
import sys
import tarfile
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_worktree_reaper import LATER, _files, _rows, base_repos, env, git, mod, salv  # noqa: E402,F401


def _commit(repo, name, text):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-qm", text)
    return git(repo, "rev-parse", "HEAD")


def _stops(wt, *args):
    """A git operation that has to stop half way."""
    assert subprocess.run(["git", "-C", str(wt), *args], capture_output=True).returncode


def test_the_leftovers_of_our_own_hooks_are_saved_and_the_tree_goes(salv):
    wt = salv.make("done", merged=True)
    gd = git(wt, "rev-parse", "--absolute-git-dir")
    blob = git(wt, "rev-parse", "HEAD:a.txt")     # an id that is no commit keeps nothing
    texts = {"kipi-auto-commit.log": "commit\n", "kipi-notes-seen.json": f"{blob}\n",
             "CLAUDE_BASE": "abc\n", "verify-scratch/result.txt": "verified\n"}
    os.mkdir(os.path.join(gd, "verify-scratch"))
    for name, text in texts.items():
        with open(os.path.join(gd, name), "w") as fh:
            fh.write(text)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()
    row = _rows(salv.dest)[-1]
    assert _files({**row, "files_tar": row["git_tar"]}) == texts


AUTOSTASH = {"rebase-merge/autostash": ("rebase", "--autostash"),
             "rebase-apply/autostash": ("rebase", "--apply", "--autostash"),
             "MERGE_AUTOSTASH": ("merge", "--autostash")}


def _autostash(s, wt, *op):
    _commit(wt, "a.txt", "lane\n")
    _commit(s.primary, "a.txt", "main\n")
    git(s.primary, "push", "-q", "origin", "main")
    (wt / "n.txt").write_text("NEEDLE\n")
    git(wt, "add", "n.txt")
    _stops(wt, *op, "origin/main")


def _side(repo, *texts):
    """Commits made in the main checkout, or the tree's own reflog would name them too."""
    git(repo, "checkout", "-qb", "side")
    ids = [_commit(repo, "a.txt", text) for text in texts]
    git(repo, "checkout", "-q", "main")
    return ids


def _make(s, wt, place):
    """Leaves work in one of the places git has for it; the id of its commit."""
    gd = git(wt, "rev-parse", "--absolute-git-dir")
    if place in AUTOSTASH:
        _autostash(s, wt, *AUTOSTASH[place])
        with open(os.path.join(gd, place)) as fh:
            return fh.read().strip()
    if place == "stash":
        (wt / "a.txt").write_text("NEEDLE\n")
        git(wt, "stash", "-q")
        return git(wt, "rev-parse", "refs/stash")
    if place == "detached":
        git(wt, "checkout", "-q", "--detach")
        work = _commit(wt, "n.txt", "NEEDLE\n")
        git(wt, "checkout", "-q", "lane")
        return work
    ids = _side(s.primary, "one\n", "two\n", "NEEDLE\n")
    _commit(wt, "a.txt", "ours\n")
    if place == "bisect":
        git(wt, "bisect", "start", ids[-1], "origin/main")
    elif place == "sequencer/todo":        # the last one is named there only, by a short id
        _stops(wt, "cherry-pick", *ids)
        with open(os.path.join(gd, place)) as fh:
            assert ids[-1] not in fh.read()
    else:
        _stops(wt, {"MERGE_HEAD": "merge", "CHERRY_PICK_HEAD": "cherry-pick",
                    "REVERT_HEAD": "revert"}[place], ids[-1])
    git(wt, "branch", "-qD", "side")       # now only what git was doing names them
    return ids[-1]


@pytest.mark.parametrize("place", [
    "rebase-merge/autostash", "rebase-apply/autostash", "MERGE_AUTOSTASH", "MERGE_HEAD",
    "CHERRY_PICK_HEAD", "REVERT_HEAD", "sequencer/todo", "bisect", "stash", "detached"])
def test_work_only_git_state_names_comes_back_in_a_fresh_clone(salv, place):
    wt = salv.make("lane")
    work = _make(salv, wt, place)
    half_done = place not in ("stash", "detached")
    salv.cfg.update(min_idle_hours=0.5, salvage_idle_hours=0.5)
    now = time.time()
    if half_done:
        why = mod.run(salv.cfg, apply=True, now=now + 23 * 3600)["kept"][os.path.realpath(wt)]
        assert mod.UNFINISHED in why and mod.keep_exit(why) is not None and wt.exists()
    out = mod.run(salv.cfg, apply=True, now=now + 25 * 3600)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()
    if place == "stash":                   # the repo holds it, not the tree
        assert git(salv.primary, "rev-parse", "refs/stash") == work
        return
    row = _rows(salv.dest)[-1]
    fresh = salv.tmp / "fresh"
    git(salv.tmp, "clone", "-q", str(salv.tmp / "origin.git"), str(fresh))
    git(fresh, "fetch", "-q", row["bundle"], f"{row['ref']}:refs/heads/back")
    git(fresh, "merge-base", "--is-ancestor", work, "back")
    if half_done:
        with tarfile.open(row["git_tar"]) as tar:
            assert "index" in tar.getnames()

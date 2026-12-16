#!/usr/bin/env python3
"""The auto-commit Stop hook commits nothing into an agent's issue tree (ASK-6026).

Scar: 2026-11-30, ~/projects/.wt/kipi-ask-6019 on branch sana/ask-6019. The agent's
own Stop hook committed its in-progress fleet-load-allowlist.json as
`3da0d9f6 chore: update system infrastructure (1 file(s), +9/-0)`, no ASK id, before
the agent's own commit. The agent's `git diff --stat` then missed the file. The
worktree's kipi-auto-commit.log shows the hook as the writer.

Every case drives the real hook as a subprocess in a scratch repo under tmp_path.
"""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), "q-system", "hooks", "auto-commit.py")

# A path the hook classifies as "chore: update system infrastructure", the exact
# area of the 3da0d9f6 sweep. JSON, so the source-extension refusal does not hide it.
SWEPT = "q-system/.q-system/fleet-load-allowlist.json"


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("KIPI_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def _main_repo(root):
    root.mkdir(parents=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@t.t")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "seed.txt").write_text("x")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "seed")
    return root


def _linked_tree(tmp_path, wt_rel, branch):
    main = _main_repo(tmp_path / "main")
    wt = tmp_path / wt_rel
    wt.parent.mkdir(parents=True, exist_ok=True)
    r = _git(main, "worktree", "add", "-q", "-b", branch, str(wt))
    assert r.returncode == 0, r.stderr
    return wt


def _dirty_and_fire(tree):
    target = tree / SWEPT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"allow": ["x"]}\n')
    before = _git(tree, "rev-parse", "HEAD").stdout.strip()
    run = subprocess.run([sys.executable, HOOK], capture_output=True, text=True,
                         cwd=tree, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tree)))
    after = _git(tree, "rev-parse", "HEAD").stdout.strip()
    return before, after, run


def test_an_agent_branch_in_a_linked_worktree_gets_zero_commits(tmp_path):
    """The reproducer: the 2026-11-30 shape, a sana/ask-* branch in a linked tree."""
    wt = _linked_tree(tmp_path, "trees/kipi-ask-9", "sana/ask-9")
    before, after, run = _dirty_and_fire(wt)
    assert before == after, f"the hook committed into an agent branch:\n{run.stdout}"
    # The work is held, not lost: still on disk, still uncommitted.
    assert (wt / SWEPT).is_file()
    assert SWEPT.split("/")[0] in _git(wt, "status", "--porcelain").stdout
    assert "agent tree" in run.stdout, run.stdout


def test_an_agent_branch_in_the_main_checkout_gets_zero_commits(tmp_path):
    """The property is the branch, not the linkage: a sana/ head anywhere is an agent's."""
    main = _main_repo(tmp_path / "plain")
    _git(main, "checkout", "-q", "-b", "sana/ask-10")
    before, after, run = _dirty_and_fire(main)
    assert before == after, run.stdout


def test_control_a_main_checkout_under_a_claude_worktrees_path_still_commits(tmp_path):
    """Only a LINKED tree there is an agent's; a main checkout on any branch commits."""
    main = _main_repo(tmp_path / "x" / ".claude" / "worktrees" / "repo")
    _git(main, "checkout", "-q", "-b", "ask-5802-rework")
    before, after, run = _dirty_and_fire(main)
    assert before != after, run.stdout


@pytest.mark.parametrize("wt_rel,branch", [
    ("x", "side"),                                           # arbitrary path
    (".wt/kipi-scratch", "fix/something"),                   # round 1 scene
    ("main/.claude/worktrees/agent-abc", "ask-5802-rework"),  # round 2 scene
])
def test_a_linked_tree_on_any_path_and_branch_gets_zero_commits(tmp_path, wt_rel, branch):
    """The general rule (PR #957 review, sp-53a960ed): a path list kept missing live
    trees (~/.local/state/kipi/wt/*, ~/projects/kipi-wt-*, scratchpad trees). Every
    linked worktree is held. The code reads no path, so these rows are the earlier
    rounds' scenes kept as cases of one rule, not independent checks."""
    wt = _linked_tree(tmp_path, wt_rel, branch)
    before, after, run = _dirty_and_fire(wt)
    assert before == after, f"the hook committed into a linked worktree:\n{run.stdout}"
    assert "linked worktree" in run.stdout, run.stdout


def test_a_held_tree_gets_zero_writes_not_even_a_claude_restore(tmp_path):
    """PR #957 review round 2 (minor): the .claude/ loss hold restored and unstaged an
    agent's own `git rm .claude/rules/keep.md` inside a held tree."""
    main = _main_repo(tmp_path / "main")
    (main / ".claude" / "rules").mkdir(parents=True)
    (main / ".claude" / "rules" / "keep.md").write_text("rule one\n")
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "-m", "rules")
    wt = tmp_path / "wt"
    assert _git(main, "worktree", "add", "-q", "-b", "sana/ask-9", str(wt)).returncode == 0
    assert _git(wt, "rm", "-q", ".claude/rules/keep.md").returncode == 0
    before = _git(wt, "status", "--porcelain").stdout
    run = subprocess.run([sys.executable, HOOK], capture_output=True, text=True,
                         cwd=wt, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(wt)))
    assert not (wt / ".claude" / "rules" / "keep.md").exists(), run.stdout
    assert _git(wt, "status", "--porcelain").stdout == before, run.stdout
    assert "restored" not in run.stdout, run.stdout


def test_control_the_main_checkout_on_a_plain_branch_still_commits(tmp_path):
    """Negative control: the safety net still runs where it is meant to."""
    main = _main_repo(tmp_path / "plain")
    _git(main, "checkout", "-q", "-b", "side")
    before, after, run = _dirty_and_fire(main)
    assert before != after, f"the safety net stopped committing:\n{run.stdout}"
    assert "update system infrastructure" in _git(main, "log", "-1", "--format=%s").stdout


def test_control_a_branch_merely_containing_sana_still_commits(tmp_path):
    """The match is the prefix, so a human branch like feat/sana-notes is not held."""
    main = _main_repo(tmp_path / "plain")
    _git(main, "checkout", "-q", "-b", "feat/sana-notes")
    before, after, run = _dirty_and_fire(main)
    assert before != after, run.stdout

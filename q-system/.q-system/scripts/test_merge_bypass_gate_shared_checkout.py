#!/usr/bin/env python3
"""A shared checkout stays on main (ASK-7719).

The first case is the command of 2026-12-23 9:41 PM PT: a cd into a worktree that was
gone, then a git switch that ran in the shared checkout. The second is 2026-12-24 7:07 AM
PT: the && guarded only the first command after it. Every repo here is a temp one.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parent / "merge-bypass-gate.py"
spec = importlib.util.spec_from_file_location("merge_bypass_gate", GATE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


@pytest.fixture()
def shared(tmp_path, monkeypatch):
    """A shared checkout on main with a second branch, a linked worktree, and another repo."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LC_ALL": "C"}

    def git(where, *a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a],
                       cwd=where, env=env, check=True, capture_output=True)
    for name in ("shared", "other"):
        r = tmp_path / name
        r.mkdir()
        git(r, "init", "-q", "-b", "main")
        (r / "file.txt").write_text("x")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "one")
        git(r, "branch", "topic")
        git(r, "branch", "master")
        git(r, "update-ref", "refs/remotes/upstream/far", "main")
    (tmp_path / "shared/sub").mkdir()
    git(tmp_path / "shared", "worktree", "add", "-q", "-b", "lane", str(tmp_path / "lane"))
    monkeypatch.setenv("KIPI_SHARED_CHECKOUTS", str(tmp_path / "shared"))
    return tmp_path


def _says(shared, command, cwd="shared"):
    return gate.classify(command.replace("ROOT", str(shared)), str(shared / cwd))


@pytest.mark.parametrize("command, cwd", [
    ('cd "$W"; git switch -c new', "shared"),
    ("git switch topic", "shared"),
    ("git switch -c new", "shared/sub"),
    ("git switch --detach main", "shared"),
    ("git switch -", "shared"),
    ("git checkout topic", "shared"),
    ("git checkout -b new main", "shared"),
    ("git checkout -qb new", "shared"),
    ("cd ROOT/shared && git checkout topic", "other"),
    ("git -C ROOT/shared switch topic", "lane"),
    ("bash -c 'git switch topic'", "shared"),
    ("git checkout master", "shared"),
    ("git checkout far", "shared"),                             # git makes it from upstream/far
    ("git --git-dir ROOT/shared/.git --work-tree ROOT/shared switch topic", "other"),
    ("git --git-dir=ROOT/shared/.git switch topic", "other"),
    ("git --git-dir=ROOT/shared/.git --work-tree=ROOT/other switch topic", "other"),
    ("git --config-env user.name=USER switch topic", "shared"),
])
def test_a_shared_checkout_is_not_taken_off_main(shared, command, cwd):
    decision, reason = _says(shared, command, cwd)
    assert decision == "deny" and reason.startswith(gate.SWITCH_SAYS), (decision, reason)


@pytest.mark.parametrize("command", [
    "cd ROOT/gone; git fetch -q origin main; git switch -c my-branch origin/main",
    "cd ROOT/gone && git status --short | head -3; git switch -q -c new topic",
    "cd ROOT/gone; git commit -qm x",
    "cd ROOT/gone\ngit reset HEAD~1",
    "cd ROOT/gone; git stash",
    "cd ROOT/gone; git add -A",
    "pushd ROOT/gone; git add -A",
    "cd -- ROOT/gone; git add -A",
    "cd ROOT/gone\n\ngit add -A",
    "cd ROOT/gone || return 1; git commit -qm x",               # not in a function: bash goes on
    "cd ROOT/gone && git fetch; git merge origin/main",
    "cd ROOT/gone || git commit -qm x",
    "cd ROOT/gone && cd ROOT/lane; git commit -qm x",           # the second cd is skipped too
    "cd ROOT/gone; bash -c 'git commit -qm x'",
])
def test_a_cd_that_fails_lets_no_change_through(shared, command):
    decision, reason = _says(shared, command)
    assert decision == "deny" and reason.startswith(gate.LOST_CD_SAYS), (decision, reason)
    assert "git -C <folder>" in reason


@pytest.mark.parametrize("command, cwd", [
    ("cd ROOT/gone && git commit -qm x", "shared"),             # skipped when the cd fails
    ("cd ROOT/gone && bash -c 'git commit -qm x; git switch topic'", "shared"),
    ("git worktree add -b n ROOT/new main && cd ROOT/new && git switch -c n2", "shared"),
    ("cd ROOT/gone && git log | head -3 && git merge topic", "shared"),
    ("cd ROOT/gone &&\n  git merge topic", "shared"),
    ("cd - ; git merge topic", "shared"),
    ("cd ROOT/gone || exit 1; git commit -qm x; git switch topic", "shared"),
    ("cd ROOT/gone; git stash list; git log -1", "shared"),
    ("cd ROOT/gone; cd ROOT/lane; git commit -qm x", "shared"),
    ("cd ROOT/gone; git commit -qm x", "other"),
    ("cd ROOT/shared; git commit -qm x", "other"),
    ('cd "$W" && git switch -c new', "shared"),
    ('cd "$W"; git commit -qm x', "shared"),                    # the folder cannot be known
])
def test_a_cd_that_works_or_guards_the_rest_is_fine(shared, command, cwd):
    assert _says(shared, command, cwd) == ("allow", "")


@pytest.mark.parametrize("command, cwd", [
    ("git switch main", "shared"),
    ("git checkout main", "shared"),
    ("git fetch origin && git merge --ff-only origin/main", "shared"),
    ("git pull --ff-only", "shared"),
    ("git checkout -- file.txt", "shared"),
    ("git checkout file.txt", "shared"),
    ("git checkout topic -- file.txt", "shared"),
    ("git log --oneline -3", "shared"),
    ("echo git switch topic", "shared"),
    ("git switch topic", "other"),
    ("git switch -c new", "lane"),
    ("cd ROOT/lane && git switch -c new", "shared"),
    ("git -C ROOT/lane switch -c new", "shared"),
    ("git -C ROOT/gone switch -c new", "shared"),
])
def test_everything_else_stays_allowed(shared, command, cwd):
    assert _says(shared, command, cwd) == ("allow", "")


def test_the_hook_refuses_and_names_the_worktree_way(shared):
    r = subprocess.run([sys.executable, str(GATE)], capture_output=True, text=True, input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": "git switch topic"}, "cwd": str(shared / "shared")}))
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "git worktree add" in out["permissionDecisionReason"]
    assert "gh pr merge" not in out["permissionDecisionReason"], "the remedy of another refusal"


def test_the_three_checkouts_are_the_ones_guarded(monkeypatch):
    monkeypatch.delenv("KIPI_SHARED_CHECKOUTS", raising=False)
    assert {Path(p).name for p in gate._shared_checkouts()} == {"kipi-system", "chief", "consulting"}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))

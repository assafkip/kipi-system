"""ASK-4617: the size door at the push. Real git, real pushes, the installed config hook, a stub gh."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PR = {"number": 7, "createdAt": "2099-01-01T00:00:00Z", "body": "", "headRefName": "big", "baseRefName": "main"}


class World:
    def __init__(self, tmp: Path):
        self.tmp, self.repo, home = tmp, tmp / "repo", tmp / "home"
        self.reviews = home / ".config/kipi/pr-reviews"
        self.scripts = home / ".local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts"
        self.env = dict(os.environ, HOME=str(home), PATH=f"{tmp}/bin:{os.environ['PATH']}",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                        **{f"GIT_{who}_{k}": "t@t" for who in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")})
        for folder in (self.reviews, self.scripts, self.repo, tmp / "bin"):
            folder.mkdir(parents=True)
        for name in ("change-size.py", "size-push-door.py", "capability_manifest.py"):
            shutil.copy(HERE / name, self.scripts / name)
        self.git("init", "-q", at=self.scripts)   # the rule's start is read from the counter's history
        self.git("add", "-A", at=self.scripts)
        self.git("commit", "-qm", "door", at=self.scripts)
        self.gh([])
        (tmp / "bin/gh").write_text(f"#!/bin/sh\necho called >> {tmp}/gh.log\n[ -s {tmp}/answer ] && cat {tmp}/answer\n")
        (tmp / "bin/gh").chmod(0o755)
        remote = tmp / "github.com/acme/widgets.git"
        self.git("init", "-q", "--bare", str(remote), at=tmp)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", str(remote))
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.git("push", "-q", "origin", "main")
        (home / ".config/kipi/size-door-repos.txt").write_text(f"{tmp}/gone\n")   # not read: a test's registry
        assert self.install(self.repo) == "1 repos covered\n"

    def git(self, *args, at=None, rc=0):
        r = subprocess.run(["git", "-C", str(at or self.repo), *args], capture_output=True, text=True, env=self.env)
        assert r.returncode == rc, r.stderr
        return r.stdout + r.stderr

    def gh(self, answer):
        (self.tmp / "answer").write_text(json.dumps(answer) if answer != "silent" else "")

    def install(self, *repos, extra=""):
        (self.tmp / "registry.json").write_text(json.dumps({"instances": [{"path": str(r)} for r in repos]}))
        (self.tmp / "extra.txt").write_text(extra)
        return subprocess.run([sys.executable, HERE / "size-push-door.py", "install", "registry.json", *["extra.txt"][:len(extra)]],
                              cwd=self.tmp, check=True, capture_output=True, text=True, env=self.env).stdout

    def push(self, branch, lines, base="main", msg="work", rc=0):
        self.git("checkout", "-q", "-B", branch, base)
        (self.repo / f"{branch.replace('/', '-')}.py").write_text("x = 1\n" * lines)
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("push", "origin", branch, rc=rc)

    def rows(self):
        path = self.reviews / "size-door.jsonl"
        return [json.loads(row)["answer"] for row in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_a_push_that_fits_asks_nobody_and_one_line_more_is_refused(w):
    w.push("fits", 300)
    assert not (w.tmp / "gh.log").exists() and w.rows() == []
    said = w.push("big", 301, rc=1)
    for text in ("big is too big for a new PR: 301 changed lines, the limit is 300", "big.py (301)",
                 "whoever pushes cuts it now", "git checkout -b <part> origin/main", "Size-exception:"):
        assert text in said
    assert w.rows() == ["too-big"]


def test_a_branch_on_a_pushed_part_is_counted_alone(w):
    w.push("part1", 200)
    w.push("part2", 200, base="part1")
    w.push("part3", 301, base="part1", rc=1)
    w.push("part1", 450, base="part1", rc=1)   # its own earlier push is no base


@pytest.mark.parametrize("gh, reviewed, reason, rc, row", [
    ([PR], False, "", 1, ["too-big"]),
    ([PR], True, "", 0, []),
    ([dict(PR, createdAt="2001-01-01T00:00:00Z")], False, "", 0, []),
    ("silent", False, "", 0, ["unknown"]),
    ([], False, "this generated migration cannot be split safely", 0, ["exception"]),
    ([], False, "too short", 1, ["too-big"]),
], ids=["open PR", "reviewed PR", "PR older than the rule", "GitHub silent", "written reason", "short reason"])
def test_what_decides_over_the_limit(w, gh, reviewed, reason, rc, row):
    w.gh(gh)
    if reviewed:
        (w.reviews / "acme_widgets__pr-7-20260101-000000.md").write_text("x")
    said = w.push("big", 301, msg=f"work\n\nSize-exception: {reason}", rc=rc)
    assert w.rows() == row and ("the push goes on" in said) == (row == ["unknown"])


def test_a_fault_in_the_door_lets_the_push_go_on_and_says_so(w):
    (w.scripts / "change-size.py").unlink()
    assert "was not counted (FileNotFoundError" in w.push("big", 301) and w.rows() == ["unknown"]


def test_the_default_branch_a_sync_a_tag_and_a_delete_are_not_judged(w):
    w.push("kipi-sync/main", 301)
    w.push("main", 301)
    w.git("tag", "v1")
    w.git("push", "origin", "v1")
    w.git("push", "origin", "--delete", "kipi-sync/main")
    assert w.rows() == []


def test_the_hook_of_the_repo_still_runs_and_a_worktree_is_covered(w):
    (w.repo / ".git/hooks/pre-push").write_text(f"#!/bin/sh\necho ran >> {w.tmp}/native\n")
    (w.repo / ".git/hooks/pre-push").chmod(0o755)
    w.push("big", 301, rc=1)
    assert (w.tmp / "native").read_text() == "ran\n"
    w.git("worktree", "add", "-q", "-b", "tree", str(w.tmp / "tree"), "big")
    w.git("push", "origin", "tree", at=w.tmp / "tree", rc=1)


def test_install_twice_and_what_it_cannot_cover(w):
    before, other = (w.repo / ".git/config").read_text(), w.tmp / "other"
    w.git("init", "-q", str(other), at=w.tmp)
    (other / "inner").mkdir()
    assert w.install(w.repo, extra=f"{other}  # by hand\n") == "2 repos covered\n"
    assert (w.repo / ".git/config").read_text() == before and "size-push-door.py" in (other / ".git/config").read_text()
    said = w.install(other / "inner", w.tmp / "gone")
    assert said.startswith("0 repos covered") and "NOT covered: inner (a folder inside another repo); gone (" in said

"""ASK-4617: the size door at the push. Real git, real pushes, the installed config hook, a stub gh."""
from __future__ import annotations

import json, os, subprocess, sys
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
        for folder in (self.reviews, self.scripts, tmp / "bin"):
            folder.mkdir(parents=True)
        for name in ("change-size.py", "size-push-door.py", "capability_manifest.py"):
            (self.scripts / name).write_bytes((HERE / name).read_bytes())
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "door"]):
            self.git(*args, at=self.scripts)   # the rule's start is read from the counter's history
        (tmp / "answer").write_text("[]")
        (tmp / "bin/gh").write_text(f"#!/bin/sh\necho called >> {tmp}/gh.log\n[ -s {tmp}/answer ] && cat {tmp}/answer\n")
        (tmp / "bin/gh").chmod(0o755)
        self.git("init", "-q", "--bare", "-b", "main", "github.com/acme/widgets.git", at=tmp)
        self.git("clone", "-q", f"{tmp}/github.com/acme/widgets.git", "repo", at=tmp)
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.git("push", "-q", "origin", "HEAD:main")
        (self.reviews.parent / "size-door-repos.txt").write_text(f"{tmp}/gone\n")
        assert self.install(self.repo) == "1 repos covered\n"

    def git(self, *args, at=None, rc=0):
        r = subprocess.run(["git", "-C", str(at or self.repo), *args], capture_output=True, text=True, env=self.env)
        assert r.returncode == rc, r.stderr
        return r.stdout + r.stderr

    def install(self, *repos, rc=0):
        registry = self.tmp / "registry.json"
        registry.write_text(json.dumps({"instances": [{"path": str(r)} for r in repos]}))
        r = subprocess.run([sys.executable, HERE / "size-push-door.py", "install", registry], capture_output=True, text=True, env=self.env)
        assert r.returncode == rc, r.stderr
        return r.stdout

    def push(self, branch, lines, base="main", msg="work", rc=0):
        self.git("checkout", "-q", "-B", branch, base)
        (self.repo / f"{branch.replace('/', '-')}.py").write_text("x = 1\n" * lines)
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("push", "origin", branch, rc=rc)

    def rows(self):
        return [json.loads(row)["answer"] for f in self.reviews.glob("*.jsonl") for row in f.read_text().splitlines()]

w = pytest.fixture(lambda tmp_path: World(tmp_path))

def test_a_push_that_fits_asks_nobody_and_one_line_more_is_refused(w):
    w.push("fits", 300)
    assert not (w.tmp / "gh.log").exists() and w.rows() == []
    said = w.push("big", 301, rc=1)
    assert all(text in said for text in ("big is too big for a new PR: 301 changed lines, the limit is 300", "big.py (301)",
               "whoever pushes cuts it now", "git checkout -b <part> origin/main", "Size-exception:"))
    assert w.rows() == ["too-big"]

def test_a_branch_on_a_pushed_part_is_counted_alone(w):
    w.push("part1", 200)
    w.push("part2", 200, base="part1")
    w.push("part3", 301, base="part1", rc=1)
    w.push("part1", 450, base="part1", rc=1)   # its own earlier push is no base

@pytest.mark.parametrize("gh, reason, rc, row", [
    ([dict(PR, number=8)], "", 0, []),
    ([dict(PR, createdAt="2001-01-01T00:00:00Z")], "", 0, []),
    ([], "this generated migration cannot be split safely", 0, ["exception"]),
    ([], "too short", 1, ["too-big"]),
], ids=["reviewed PR", "PR older than the rule", "written reason", "short reason"])
def test_what_decides_over_the_limit(w, gh, reason, rc, row):
    (w.tmp / "answer").write_text(json.dumps(gh))
    (w.reviews / "acme_widgets__pr-8-20260101-000000.md").write_text("x")
    assert "the push goes on" not in w.push("big", 301, msg=f"work\n\nSize-exception: {reason}", rc=rc)
    assert w.rows() == row

def test_a_fault_in_the_door_lets_the_push_go_on_and_says_so(w):
    (w.scripts / "change-size.py").unlink()
    assert "was not counted (FileNotFoundError" in w.push("big", 301) and w.rows() == ["unknown"]

def test_the_updaters_sync_branch_the_worker_the_default_branch_a_tag_and_a_delete_pass(w):
    w.push("kipi-sync/main", 301)
    w.push("sana/ask-1", 301)
    w.push("main", 301)
    w.git("push", "origin", "main:refs/tags/v1")
    w.git("push", "origin", "--delete", "v1")
    assert w.rows() == ["worker"]

def test_the_repo_hook_runs_from_a_linked_worktree(w):
    (w.repo / ".git/hooks/pre-push").write_text(f"#!/bin/sh\necho ran >> {w.tmp}/native\n")
    (w.repo / ".git/hooks/pre-push").chmod(0o755)
    w.push("big", 301, rc=1)
    assert (w.tmp / "native").read_text() == "ran\n"
    w.git("worktree", "add", "-q", "-b", "part", str(w.tmp / "tree"), "big")
    assert "301 changed lines" in w.git("push", "origin", "part", at=w.tmp / "tree", rc=1)

def test_install_twice_leaves_the_config_and_names_a_nested_repo_and_a_gone_path(w):
    before = (w.repo / ".git/config").read_bytes()
    assert w.install(w.repo) == "1 repos covered\n"
    assert (w.repo / ".git/config").read_bytes() == before
    (w.repo / "inner").mkdir()
    said = w.install(w.repo / "inner", w.tmp / "gone", rc=1)
    assert said.startswith("0 repos covered, ERROR, NOT covered: inner (a folder inside another repo); gone (")

@pytest.mark.parametrize("answer, rc, row, text", [
    (json.dumps([PR]), 1, ["too-big"], "350 changed lines"),
    (json.dumps([dict(PR, baseRefName="part1")]), 0, [], ""),
    ("", 0, ["unknown"], "GitHub did not say whether the branch has a PR); the push goes on"),
], ids=["open PR on main", "open PR on its part", "GitHub silent"])
def test_an_open_pr_is_counted_from_its_own_base(w, answer, rc, row, text):
    w.push("part1", 200)
    (w.tmp / "answer").write_text(answer)
    said = w.push("big", 150, base="part1", rc=rc)
    assert w.rows() == row and text in said

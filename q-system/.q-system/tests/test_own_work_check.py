"""own_work_check.py: committed and uncommitted ticket work refuses a false already-done (ASK-7747)."""
import json, os, subprocess, sys
from pathlib import Path
import pytest
SCRIPT = Path(os.environ.get("OWN_WORK_CHECK_UNDER_TEST") or Path(__file__).resolve().parents[1] / "scripts/own_work_check.py")
ISSUE, BRANCH = "ASK-7747", "sana/ask-7747-product"

class Repo:
    def __init__(self, tmp):
        self.tmp, self.work = tmp, tmp / "work"
        self.origin, self.json, self.args, self.fail = tmp/"origin.git", tmp/"prs.json", tmp/"gh-args", tmp/"gh-fail"
        self.bin = tmp / "bin"; self.bin.mkdir(); self.json.write_text("[]")
        gh = self.bin / "gh"
        gh.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{self.args}"\ncat "{self.json}"\n[ ! -f "{self.fail}" ] || exit 1\n')
        gh.chmod(0o755)
        self.env = {"PATH": str(self.bin)+os.pathsep+os.environ.get("PATH", ""), "HOME": str(tmp),
                    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], env=self.env, check=True)
        subprocess.run(["git", "init", "-q", str(self.work)], env=self.env, check=True)
        self.git("remote", "add", "origin", str(self.origin)); self.change("main", text="base\n", new=True)
    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.work), *args], env=self.env, text=True, capture_output=True, check=True)
    def change(self, branch, path="product.txt", text="ticket\n", new=False):
        self.git("checkout", "-q", *(["-b", branch] if new else [branch]))
        target = self.work/path; target.parent.mkdir(parents=True, exist_ok=True); target.write_text(text)
        self.git("add", "-A"); self.git("commit", "-q", "-m", "change")
        sha = self.git("rev-parse", "HEAD").stdout.strip()
        if branch == "main": self.git("push", "-q", "-u", "origin", "main")
        self.git("checkout", "-q", "main"); return sha
    def squash(self, branch):
        self.git("merge", "--squash", branch); self.git("commit", "-q", "-m", "squash"); self.git("push", "-q", "origin", "main")
    def prs(self, number, state, oid):
        self.json.write_text(json.dumps([{"number": number, "state": state, "headRefOid": oid}]))
    def run(self, base="origin/main"):
        return subprocess.run([sys.executable, str(SCRIPT), "--issue", ISSUE, "--tree", str(self.work), "--base", base],
                              env=self.env, text=True, capture_output=True, timeout=60)

@pytest.fixture
def r(tmp_path): return Repo(tmp_path)

def test_no_branch_at_all_is_zero(r):
    p = r.run(); assert (p.returncode, p.stdout) == (0, "")
def test_product_branch_without_pr_names_branch(r):
    sha = r.change(BRANCH, new=True); p = r.run()
    assert p.returncode == 1 and BRANCH in p.stdout and sha[:9] in p.stdout and "no pull request" in p.stdout
def test_squash_merged_change_is_zero_without_gh(r):
    r.change(BRANCH, new=True); r.squash(BRANCH); p = r.run()
    assert (p.returncode, p.stdout) == (0, "") and not r.args.exists()
def test_only_prd_os_change_is_zero(r):
    r.change(BRANCH, ".prd-os/note.md", new=True); assert r.run().returncode == 0
def merged_later(r, path=None):
    old = r.change(BRANCH, new=True); r.squash(BRANCH); r.change("main", text="main later\n")
    if path: r.change(BRANCH, path, "after\n")
    r.prs(5, "MERGED", old); return r.run()
def test_squash_merged_main_changed_merged_pr_at_head_is_zero(r):
    p = merged_later(r); assert (p.returncode, p.stdout) == (0, "") and r.args.exists()
def test_merged_pr_head_descending_from_branch_head_is_zero(r):
    old = r.change(BRANCH, new=True); descendant = r.change(BRANCH, "pr-extra.txt"); r.git("branch", "-f", BRANCH, old)
    r.prs(6, "MERGED", descendant); p = r.run(); assert p.returncode == 0 and r.args.exists()
def test_product_commit_after_merged_pr_head_is_one(r):
    p = merged_later(r, "after.txt"); assert p.returncode == 1 and "commits after PR #5" in p.stdout
def test_only_prd_os_commit_after_merged_pr_head_is_zero(r):
    assert merged_later(r, ".prd-os/after.md").returncode == 0 and r.args.exists()
def test_open_pr_is_one(r):
    sha = r.change(BRANCH, new=True); r.prs(8, "OPEN", sha); p = r.run()
    assert p.returncode == 1 and "PR #8 OPEN" in p.stdout
def test_closed_pr_at_head_is_zero(r):
    sha = r.change(BRANCH, new=True); r.prs(9, "CLOSED", sha); assert r.run().returncode == 0
def test_closed_pr_at_older_head_is_one(r):
    old = r.change(BRANCH, new=True); r.change(BRANCH, "after.txt"); r.prs(10, "CLOSED", old)
    p = r.run(); assert p.returncode == 1 and "commits after PR #10" in p.stdout
def test_ask_77470_does_not_count_for_ask_7747(r):
    r.change("sana/ask-77470-product", new=True); assert r.run().returncode == 0
def test_head_of_tree_is_skipped(r):
    r.change(BRANCH, new=True); r.git("checkout", "-q", BRANCH)
    assert r.run().returncode == 0 and not r.args.exists()
def test_uncommitted_product_in_other_ticket_worktree_is_one(r):
    wt = r.tmp/"dirty"; branch = "sana/ask-7747-dirty"; r.git("worktree", "add", "-q", "-b", branch, str(wt), "main")
    (wt/"dirty.txt").write_text("dirty\n"); p = r.run()
    assert p.returncode == 1 and branch in p.stdout and "uncommitted changes" in p.stdout
def test_gh_failure_is_could_not_tell(r):
    r.change(BRANCH, new=True); r.fail.write_text(""); p = r.run()
    assert p.returncode == 1 and "could not tell" in p.stdout and len(p.stdout.splitlines()) == 1
def test_missing_base_is_could_not_tell(r):
    p = r.run("origin/missing")
    assert p.returncode == 1 and "could not tell" in p.stdout and len(p.stdout.splitlines()) == 1

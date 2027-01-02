"""ASK-4617: the size door at the push. Real git, real pushes, the installed hook, a stub gh."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


class World:
    def __init__(self, tmp: Path):
        self.tmp, self.repo = tmp, tmp / "repo"
        self.scripts = tmp / "home/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts"
        self.env = dict(os.environ, HOME=str(tmp / "home"), PATH=f"{tmp}/bin:{os.environ['PATH']}",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                        **{f"GIT_{who}_{key}": "t@t" for who in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")})
        for folder in (self.scripts, tmp / "bin"):
            folder.mkdir(parents=True)
        for name in ("change-size.py", "size-push-door.py", "capability_manifest.py"):
            (self.scripts / name).write_bytes((HERE / name).read_bytes())
        (tmp / "answer").write_text("[]")
        (tmp / "bin/gh").write_text(f"#!/bin/sh\necho \"$*\" >> {tmp}/gh.log\ncat {tmp}/answer\n")
        (tmp / "bin/gh").chmod(0o755)
        self.git("init", "-q", "--bare", "-b", "main", "github.com/acme/widgets.git", at=tmp)
        self.git("clone", "-q", f"{tmp}/github.com/acme/widgets.git", "repo", at=tmp)
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.git("push", "-q", "origin", "HEAD:main")
        assert self.install(self.repo) == f"covered: {self.repo}\n"

    def git(self, *args, at=None, rc=0):
        r = subprocess.run(["git", "-C", str(at or self.repo), *args], capture_output=True, text=True, env=self.env)
        assert r.returncode == rc, r.stderr
        return r.stdout + r.stderr

    def install(self, *repos, rc=0):
        r = subprocess.run([sys.executable, HERE / "size-push-door.py", "install", *repos],
                           capture_output=True, text=True, env=self.env)
        assert r.returncode == rc, r.stderr
        return r.stdout + r.stderr

    def push(self, branch, lines, base="main", rc=0, off=False, run=True):
        self.git("checkout", "-q", "-B", branch, base)
        (self.repo / f"{branch.replace('/', '-')}.py").write_text("x = 1\n" * lines)
        self.git("add", "-A")
        self.git("commit", "-qm", "work")
        off_args = ["-c", "hook.kipi-size-door.enabled=false"] if off else []
        return self.git(*off_args, "push", "origin", branch, rc=rc) if run else ""


w = pytest.fixture(lambda tmp_path: World(tmp_path))


def test_a_300_lines_pass_without_github_and_301_are_refused(w):
    w.push("fits", 300)
    said = w.push("big", 301, rc=1)
    assert "big has 301 changed lines from origin/main, over 300: big.py (301)" in said
    assert "git checkout -b <part> origin/main" in said
    assert not (w.tmp / "gh.log").exists() and not w.git("ls-remote", "--heads", "origin", "big")


def test_b_a_second_part_on_a_pushed_first_part(w):
    w.push("part1", 200)
    assert "size door" not in w.push("part2", 200, base="part1")
    assert "part3 has 301 changed lines" in w.push("part3", 301, base="part1", rc=1)


@pytest.mark.parametrize("answer, rc, text", [
    ('[{"baseRefName": "main"}]', 1, "350"),
    ('[{"baseRefName": "part1"}]', 0, ""),
    ("", 0, "was not counted"),
], ids=["open PR on main", "open PR on part1", "GitHub silent"])
def test_c_an_open_pr_chooses_the_base(w, answer, rc, text):
    w.push("part1", 200)
    (w.tmp / "answer").write_text(answer)
    said = w.push("big", 150, base="part1", rc=rc)
    assert text in said and (text != "" or "size door" not in said)


def data(w, text, leaks):
    (w.tmp / "bin/gitleaks").write_text(f"#!/bin/sh\necho \"$*\" >> {w.tmp}/leaks.log\nprintf 'caf\\351\\nRuleID: r\\n'\nexit {leaks}\n")
    (w.tmp / "bin/gitleaks").chmod(0o755)
    w.git("checkout", "-q", "-B", "data", "main")
    (w.repo / "site/data").mkdir(parents=True, exist_ok=True)
    (w.repo / "site/data/rows.json").write_text(text)
    return lambda rc: w.push("data", 20, base="data", rc=rc)


def test_j_a_broken_data_file_is_refused_with_its_name(w):
    assert "site/data/rows.json does not parse" in data(w, "[1,", 0)(1)
    assert not w.git("ls-remote", "--heads", "origin", "data")


@pytest.mark.parametrize("lines, leaks, rc, asked", [(400, 0, 0, True), (400, 9, 1, True), (400, 1, 0, True), (200, 9, 0, False)])
def test_k_data_no_model_reads_is_searched_for_secrets(w, lines, leaks, rc, asked):
    said = data(w, "[" + "1,\n" * lines + "1]\n", leaks)(rc)
    assert (w.tmp / "leaks.log").exists() == asked
    assert ("gitleaks found" in said) == (rc == 1) and ("was not searched" in said) == (leaks == 1)


def test_d_an_old_big_pr_only_passes_when_it_does_not_grow(w):
    w.push("big", 400, off=True)
    (w.repo / ".prd-os").mkdir()
    (w.repo / ".prd-os/x.md").write_text("record\n" * 50)
    assert "does not grow it" in w.push("big", 400, base="big")
    assert "410" in w.push("big", 410, base="big", rc=1)
    assert "size door" not in w.push("big", 200, base="big")


def test_e_sync_main_a_tag_and_a_delete_are_not_judged(w):
    assert "size door" not in w.push("kipi-sync/main", 301)
    assert "size door" not in w.push("main", 301)
    assert "size door" not in w.git("push", "origin", "main:refs/tags/v1")
    assert "size door" not in w.git("push", "origin", "--delete", "v1")


def test_f_a_linked_worktree_is_counted_and_the_repo_hook_runs(w):
    (w.repo / ".git/hooks/pre-push").write_text(f"#!/bin/sh\necho ran >> {w.tmp}/native\n")
    (w.repo / ".git/hooks/pre-push").chmod(0o755)
    w.push("big", 301, rc=1)
    w.git("worktree", "add", "-q", "-b", "part", str(w.tmp / "tree"), "big")
    assert "301 changed lines" in w.git("push", "origin", "part", at=w.tmp / "tree", rc=1)
    assert (w.tmp / "native").read_text() == "ran\nran\n"


def test_g_counter_and_missing_script_faults_let_the_push_go(w):
    w.push("big", 301, run=False)
    w.push("part1", 200)
    w.push("mixed", 150, base="part1", run=False)
    (w.tmp / "answer").write_text("")
    assert "was not counted" in w.git("push", "origin", "big", "mixed", rc=1)
    (w.scripts / "change-size.py").unlink()
    assert "was not counted (FileNotFoundError" in w.push("big", 301)
    (w.scripts / "size-push-door.py").unlink()
    assert "its script is missing, this push was not counted" in w.push("other", 301)


def test_h_install_is_idempotent_and_names_every_uncovered_path(w):
    before = (w.repo / ".git/config").read_bytes()
    assert w.install(w.repo) == f"covered: {w.repo}\n" and (w.repo / ".git/config").read_bytes() == before
    assert "NOT covered: repo (" in w.install("repo", rc=1)
    (w.tmp / "home/.config/kipi").mkdir(parents=True)
    (w.tmp / "home/.config/kipi/size-door-repos.txt").write_text(f"# repos\n{w.repo}\n")
    assert w.install("repo") == "covered: repo\n"
    (w.repo / "inner").mkdir()
    w.git("config", "hook.kipi-size-door.enabled", "false")
    said = w.install(w.repo / "inner", w.tmp / "gone", w.repo, rc=1)
    assert f"NOT covered: {w.repo / 'inner'} (a folder inside another repo)" in said
    assert f"NOT covered: {w.tmp / 'gone'} (" in said and f"NOT covered: {w.repo} (git does not run the hook here)" in said
    (w.scripts / "size-push-door.py").unlink()
    fresh = w.tmp / "fresh"
    w.git("init", "-q", str(fresh), at=w.tmp)
    before = (fresh / ".git/config").read_bytes()
    assert "the hook's script is missing" in w.install(fresh, rc=1) and (fresh / ".git/config").read_bytes() == before
    assert "at least one repo" in w.install(rc=1)


def test_i_the_fleet_install_covers_each_repo_once(w):
    for name in ("plain", "other", "home/.config/kipi"):
        (w.tmp / name).mkdir(parents=True)
    w.git("init", "-q", at=w.tmp / "other")
    registry = w.tmp / "home/registry.json"
    registry.write_text(json.dumps({"instances": [
        {"name": "named", "path": str(w.repo)}, {"name": "plain", "path": str(w.tmp / "plain")},
        {"name": "old", "path": str(w.tmp / "gone"), "status": "merged into named"}]}))
    assert "2 repos" not in w.install("--fleet", registry, rc=1)   # no list on this machine
    (w.tmp / "home/.config/kipi/size-door-repos.txt").write_text(f"{w.repo}  # twice\n{w.tmp / 'other'}\n")
    said = w.install("--fleet", registry)
    assert said.endswith("\n2 repos covered, no git: plain\n") and "covered: named\n" in said
    assert w.install("--fleet", registry, "plain") == "0 repos covered, no git: plain\n"
    outside = w.tmp / "registry.json"   # a test's registry: the live repos of the list stay as they are
    outside.write_text(json.dumps({"instances": [{"name": "named", "path": str(w.repo)}]}))
    w.git("config", "--remove-section", "hook.kipi-size-door", at=w.tmp / "other")
    assert w.install("--fleet", outside) == "covered: named\n1 repos covered\n"
    assert "kipi-size-door" not in (w.tmp / "other/.git/config").read_text()
    registry.write_text("{")
    assert "2 repos covered, NOT covered: the registry (" in w.install("--fleet", registry, rc=1)

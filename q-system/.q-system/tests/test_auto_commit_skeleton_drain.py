"""ASK-7918: the skeleton's held content drains through a worktree branch + PR.

The shared checkout's default branch takes no unattended commit. Content the
auto-commit path owns is copied to a branch cut from origin/<default>, committed,
pushed, and opened as a PR; only then is the shared working-tree copy cleaned.
Files the path cannot own (unclassified, staged, .claude losses) stay dirty.
"""
import json
import os
import stat
import subprocess
import sys

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                    "hooks", "auto-commit.py")


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


def head(repo):
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def make_repo(tmp_path, origin=True):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@t.t")
    git(repo, "config", "user.name", "test")
    hooks = tmp_path / "no-hooks"
    hooks.mkdir()
    git(repo, "config", "core.hooksPath", str(hooks))
    files = {
        "instance-registry.json": "{}\n",
        "q-system/canonical/a.md": "before\n",
        ".claude/rules/three-patches-then-rca.md": "rule\n",
        "q-system/memory/open-loops.json": "[]\n",
    }
    for rel, body in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "seed")
    if origin:
        bare = tmp_path / "origin.git"
        bare.mkdir()
        git(tmp_path, "init", "--bare", "-q", str(bare))
        git(repo, "remote", "add", "origin", str(bare))
        git(repo, "push", "-q", "-u", "origin", "main")
        git(repo, "remote", "set-head", "origin", "main")
    return repo


def fakes(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh_log = tmp_path / "gh.log"
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "open(os.environ['GH_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "print('https://example.invalid/pr/1')\n")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    linear_log = tmp_path / "linear.log"
    linear = tmp_path / "linear-sync.py"
    linear.write_text(
        "import json, os, sys\n"
        "open(os.environ['LINEAR_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    notify_log = tmp_path / "notify.log"
    notify = tmp_path / "notify.sh"
    notify.write_text(f'#!/bin/bash\necho "$1" >> {notify_log}\n')
    notify.chmod(notify.stat().st_mode | stat.S_IEXEC)
    return {
        "GH_LOG": str(gh_log),
        "LINEAR_LOG": str(linear_log),
        "KIPI_AUTOCOMMIT_NOTIFY": str(notify),
        "KIPI_AUTOCOMMIT_LINEAR_SYNC": str(linear),
        "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
    }, gh_log, linear_log, notify_log


def run_hook(repo, tmp_path):
    extra, gh_log, linear_log, notify_log = fakes(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo),
               KIPI_CACHE_HOME=str(tmp_path / "cache"), **extra)
    env.pop("CLAUDE_CODE_REMOTE", None)
    r = subprocess.run([sys.executable, HOOK], cwd=repo, env=env,
                       capture_output=True, text=True)
    return r, gh_log, linear_log, notify_log


def write(repo, rel, body):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def test_owned_content_lands_through_a_worktree_pr(tmp_path):
    repo = make_repo(tmp_path)
    before = head(repo)
    write(repo, "q-system/canonical/a.md", "after\n")
    write(repo, "q-system/output/rca/rca-x-2026-12-22.md", "# RCA\n")
    write(repo, "q-system/memory/open-loops.json", '["live"]\n')
    write(repo, "src/human.txt", "human work\n")

    r, gh_log, linear_log, _ = run_hook(repo, tmp_path)

    assert head(repo) == before, r.stdout + r.stderr
    status = git(repo, "status", "--porcelain", "-uall").stdout
    assert "q-system/canonical/a.md" not in status
    assert "q-system/output/rca/rca-x-2026-12-22.md" not in status
    assert "q-system/memory/open-loops.json" in status
    assert "src/human.txt" in status
    assert "auto-commit held 2 content file(s)" not in r.stdout
    assert "https://example.invalid/pr/1" in r.stdout

    branch = git(repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.strip()
    assert branch
    assert git(repo, "show", f"{branch}:q-system/canonical/a.md").stdout == "after\n"
    assert git(repo, "show",
               f"{branch}:q-system/output/rca/rca-x-2026-12-22.md").stdout == "# RCA\n"
    assert git(repo, "cat-file", "-e", f"{branch}:src/human.txt").returncode != 0
    assert git(repo, "show",
               f"{branch}:q-system/memory/open-loops.json").stdout == "[]\n"

    calls = [json.loads(line) for line in gh_log.read_text().splitlines()]
    pr = next(call for call in calls if call[:2] == ["pr", "create"])
    assert pr[pr.index("--base") + 1] == "main"
    assert pr[pr.index("--head") + 1] == branch

    reported = [json.loads(line) for line in linear_log.read_text().splitlines()]
    assert any(call[:2] == ["progress", "ASK-5583"] for call in reported)


def test_a_failed_drain_leaves_content_dirty_and_reports_ask_5583(tmp_path):
    repo = make_repo(tmp_path, origin=False)
    before = head(repo)
    write(repo, "q-system/canonical/a.md", "after\n")

    r, _, linear_log, _ = run_hook(repo, tmp_path)

    assert head(repo) == before, r.stdout + r.stderr
    assert "q-system/canonical/a.md" in git(repo, "status", "--porcelain").stdout
    assert git(repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.strip() == ""
    assert "auto-commit held" not in r.stdout
    reported = [json.loads(line) for line in linear_log.read_text().splitlines()]
    assert any(call[:2] == ["progress", "ASK-5583"] for call in reported)


def test_staged_content_is_not_taken_by_the_drain(tmp_path):
    repo = make_repo(tmp_path)
    before = head(repo)
    write(repo, "q-system/canonical/a.md", "staged human work\n")
    git(repo, "add", "--", "q-system/canonical/a.md")

    r, _, linear_log, _ = run_hook(repo, tmp_path)

    assert head(repo) == before, r.stdout + r.stderr
    assert "q-system/canonical/a.md" in git(
        repo, "diff", "--cached", "--name-only").stdout
    assert git(repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.strip() == ""
    reported = [json.loads(line) for line in linear_log.read_text().splitlines()]
    assert any(call[:2] == ["progress", "ASK-5583"] for call in reported)

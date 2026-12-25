"""ASK-7918: drain failure paths stay bounded (PR #1660 review)."""
import json
import os
import stat
import subprocess
import sys
import time

import pytest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                    "hooks", "auto-commit.py")


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


def make_repo(tmp_path):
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
    bare = tmp_path / "origin.git"
    bare.mkdir()
    git(tmp_path, "init", "--bare", "-q", str(bare))
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-q", "-u", "origin", "main")
    git(repo, "remote", "set-head", "origin", "main")
    return repo


def fakes(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh_log = tmp_path / "gh.log"
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "open(os.environ['GH_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "fail_file = os.environ.get('GH_FAIL_COUNT_FILE')\n"
        "if fail_file:\n"
        "    try:\n"
        "        n = int(open(fail_file).read().strip() or 0)\n"
        "    except (OSError, ValueError):\n"
        "        n = 0\n"
        "    if n < 2:\n"
        "        open(fail_file, 'w').write(str(n + 1))\n"
        "        sys.stderr.write('gh: auth login required\\n')\n"
        "        sys.exit(4)\n"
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
    }, gh_log


def run_hook(repo, tmp_path, extra_env=None):
    extra, gh_log = fakes(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo),
               KIPI_CACHE_HOME=str(tmp_path / "cache"), **extra)
    if extra_env:
        env.update(extra_env)
    env.pop("CLAUDE_CODE_REMOTE", None)
    r = subprocess.run([sys.executable, HOOK], cwd=repo, env=env,
                       capture_output=True, text=True)
    return r, gh_log


def write(repo, rel, body):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


@pytest.mark.parametrize("failure", ["commit", "push"])
def test_a_failed_drain_leaves_no_registered_worktree(tmp_path, failure):
    repo = make_repo(tmp_path)
    write(repo, "q-system/canonical/a.md", "after\n")
    if failure == "commit":
        hooks = tmp_path / "fail-hooks"
        hooks.mkdir()
        hook = hooks / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        git(repo, "config", "core.hooksPath", str(hooks))
    else:
        git(repo, "remote", "set-url", "origin",
            str(tmp_path / "missing-origin.git"))

    r, _ = run_hook(repo, tmp_path)

    listed = git(repo, "worktree", "list", "--porcelain").stdout
    worktrees = [line[len("worktree "):] for line in listed.splitlines()
                 if line.startswith("worktree ")]
    assert [os.path.realpath(path) for path in worktrees] == [
        os.path.realpath(str(repo))], (r.stdout, r.stderr, listed)
    assert "q-system/canonical/a.md" in git(repo, "status", "--porcelain").stdout


def test_a_failed_pr_create_retries_the_same_pushed_branch(tmp_path):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    env = {"GH_FAIL_COUNT_FILE": str(tmp_path / "gh-failures")}

    first, gh_log = run_hook(repo, tmp_path, env)
    time.sleep(1.01)
    write(repo, "q-system/output/rca/rca-y-2026-12-22.md", "# second\n")
    second, _ = run_hook(repo, tmp_path, env)
    branches_after_second = [line.strip() for line in git(
        tmp_path, "--git-dir", str(tmp_path / "origin.git"), "branch",
        "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if line.strip()]
    time.sleep(1.01)
    third, _ = run_hook(repo, tmp_path, env)

    assert gh_log.exists(), (first.stdout, first.stderr, second.stdout,
                             second.stderr, third.stdout, third.stderr)
    calls = [json.loads(line) for line in gh_log.read_text().splitlines()]
    prs = [call for call in calls if call[:2] == ["pr", "create"]]
    heads = [call[call.index("--head") + 1] for call in prs]
    origin_branches = [line.strip() for line in git(
        tmp_path, "--git-dir", str(tmp_path / "origin.git"), "branch",
        "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if line.strip()]
    assert len(prs) == 4, (first.stdout, second.stdout, third.stdout, calls)
    assert len(set(heads)) == 2, (first.stdout, second.stdout, third.stdout, heads)
    assert len(branches_after_second) == 1, branches_after_second
    assert len(origin_branches) == 2, origin_branches
    assert "opened https://example.invalid/pr/1" in third.stdout
    assert rel not in git(repo, "status", "--porcelain", "-uall").stdout
    assert "q-system/output/rca/rca-y-2026-12-22.md" not in git(
        repo, "status", "--porcelain", "-uall").stdout
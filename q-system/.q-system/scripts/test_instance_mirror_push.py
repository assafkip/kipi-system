"""instance-mirror-push.py on throwaway repos only (ASK-2928, ASK-6508).

Every repo here lives under tmp_path: a bare "origin" plus a clone. Visibility is
injected, so no test calls gh or touches a live instance.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("mirror", HERE / "instance-mirror-push.py")
mirror = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mirror)

ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t")


def sh(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo, name):
    (Path(repo) / name).write_text(name)
    sh(repo, "add", name)
    sh(repo, "commit", "-q", "-m", name)
    return sh(repo, "rev-parse", "HEAD")


@pytest.fixture
def instance(tmp_path, monkeypatch):
    """A clone of a bare origin, one pushed commit, then two local-only commits."""
    bare = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    repo = tmp_path / "inst"
    sh(tmp_path, "clone", "-q", str(bare), str(repo))
    sh(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    commit(repo, "base")
    sh(repo, "push", "-q", "origin", "main")
    commit(repo, "local-1")
    tip = commit(repo, "local-2")
    # The real origin URL is GitHub; point the slug parser at a fake one, push at the bare.
    sh(repo, "remote", "set-url", "origin", "https://github.com/acme/inst.git")
    sh(repo, "remote", "set-url", "--push", "origin", str(bare))
    monkeypatch.setattr(mirror, "git", _git_with_env)
    return repo, bare, tip


def _git_with_env(repo, *args, timeout=120):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, timeout=timeout, env=ENV)


def stranded(repo):
    return sh(repo, "rev-list", "--count", "--branches", "--not", "--remotes")


def test_private_repo_is_mirrored_and_reads_backed_up(instance):
    repo, bare, tip = instance
    assert stranded(repo) == "2"
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["branches"] == {"main": "pushed"}
    assert sh(bare, "rev-parse", "refs/kipi-mirror/main") == tip
    assert stranded(repo) == "0"
    # The branch itself never moved and origin's real branch is untouched.
    assert sh(repo, "rev-parse", "main") == tip
    assert sh(bare, "rev-parse", "refs/heads/main") != tip


def test_public_remote_is_never_pushed(instance):
    """Negative self-test: the leak guard. Instance exhaust stays off a public repo."""
    repo, bare, _ = instance
    rows = mirror.run([repo], visibility_of=lambda slug: "public")
    assert rows[0]["status"] == "skipped: acme/inst is public"
    assert subprocess.run(["git", "rev-parse", "--verify", "-q", "refs/kipi-mirror/main"],
                          cwd=bare, env=ENV, capture_output=True).returncode != 0
    assert stranded(repo) == "2"


def test_unknown_visibility_fails_closed(instance):
    repo, _, _ = instance
    rows = mirror.run([repo], visibility_of=lambda slug: "unknown")
    assert rows[0]["status"].startswith("failed: visibility")
    assert stranded(repo) == "2"


def test_main_exits_1_when_visibility_is_unknown(tmp_path, instance, monkeypatch):
    """The launchd failure this guards: no gh on PATH, every repo unknown, exit 0."""
    repo, _, _ = instance
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"path": "%s"}]}' % repo)
    monkeypatch.setattr(mirror, "gh_visibility", lambda slug: "unknown")
    assert mirror.main(["--registry", str(reg)]) == 1
    monkeypatch.setattr(mirror, "gh_visibility", lambda slug: "private")
    assert mirror.main(["--registry", str(reg)]) == 0
    assert stranded(repo) == "0"


def test_dry_run_pushes_nothing(instance):
    repo, _, _ = instance
    rows = mirror.run([repo], visibility_of=lambda slug: "private", dry_run=True)
    assert rows[0]["branches"] == {"main": "would push"}
    assert stranded(repo) == "2"


def test_a_rewound_branch_is_rejected_never_forced(instance):
    repo, bare, tip = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    sh(repo, "reset", "-q", "--hard", "HEAD~2")       # throwaway clone only
    sh(repo, "update-ref", "-d", "refs/remotes/kipi-mirror/main")
    commit(repo, "divergent")
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["status"] == "failed"
    assert rows[0]["branches"]["main"].startswith("rejected")
    assert sh(bare, "rev-parse", "refs/kipi-mirror/main") == tip


def test_second_run_is_a_no_op(instance):
    repo, _, _ = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["branches"] == {}


def test_registry_filter_skips_merged_and_unmanaged(tmp_path, instance):
    repo, _, _ = instance
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"path": "%s"}, {"path": "%s", "status": "merged-2026"},'
                   ' {"path": "%s", "skeleton_managed": false}]}' % (repo, repo, tmp_path))
    assert mirror.fleet_repos(reg) == [repo]

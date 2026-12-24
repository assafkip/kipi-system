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
    # origin stays the bare repo for fetch and push; only the slug lookup is stubbed.
    monkeypatch.setattr(mirror, "origin_slug", lambda r: "acme/inst")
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


def test_an_amended_branch_keeps_the_old_tip_and_moves_the_mirror(instance):
    """PR #1157 review, major: an amend on a mirrored branch used to fail every run."""
    repo, bare, old_tip = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    sh(repo, "commit", "-q", "--amend", "-m", "local-2 amended")      # throwaway clone
    new_tip = sh(repo, "rev-parse", "HEAD")
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["status"] == "ok", rows[0]
    archive = f"refs/kipi-mirror-archive/main/{old_tip[:12]}"
    assert rows[0]["branches"]["main"] == f"pushed, previous tip archived at {archive}"
    assert sh(bare, "rev-parse", archive) == old_tip                  # nothing lost
    assert sh(bare, "rev-parse", "refs/kipi-mirror/main") == new_tip
    assert stranded(repo) == "0"
    assert mirror.run([repo], visibility_of=lambda slug: "private")[0]["branches"] == {}


def test_a_failed_archive_never_moves_the_mirror(instance, monkeypatch):
    """Negative self-test: if the old tip cannot be kept, the mirror must not move."""
    repo, bare, old_tip = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    sh(repo, "commit", "-q", "--amend", "-m", "local-2 amended")
    real_git = mirror.git

    def git_refusing_archive(r, *args, timeout=120):
        if args and args[0] == "push" and any("kipi-mirror-archive" in a for a in args):
            return subprocess.CompletedProcess(args, 1, "", "archive refused")
        return real_git(r, *args, timeout=timeout)

    monkeypatch.setattr(mirror, "git", git_refusing_archive)
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["status"] == "failed"
    assert sh(bare, "rev-parse", "refs/kipi-mirror/main") == old_tip


def test_an_unresolvable_branch_never_deletes_the_mirror(instance, monkeypatch):
    """PR #1157 review round 2: an empty sha made the refspec a delete."""
    repo, bare, tip = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    commit(repo, "local-3")
    real_git = mirror.git

    def git_failing_rev_parse(r, *args, timeout=120):
        if args and args[0] == "rev-parse":
            return subprocess.CompletedProcess(args, 128, "", "fatal: bad revision")
        return real_git(r, *args, timeout=timeout)

    monkeypatch.setattr(mirror, "git", git_failing_rev_parse)
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["status"] == "failed"
    assert rows[0]["branches"]["main"].startswith("rejected: cannot resolve")
    assert sh(bare, "rev-parse", "refs/kipi-mirror/main") == tip     # still there


def _refusing_pre_push_hook(repo):
    hook = Path(repo) / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/bin/sh\necho 'BLOCKED: commitment book in diff' >&2\n"
                    "echo 'second line' >&2\nexit 1\n")
    hook.chmod(0o755)


def test_a_branch_the_pre_push_hook_refuses_is_held_not_failed(tmp_path, instance, monkeypatch):
    """ASK-7053: the instance's own pre-push hook refusing a branch was misread as a
    rewound mirror ('cannot read the old mirror tip') and made every run exit 1."""
    repo, bare, _ = instance
    _refusing_pre_push_hook(repo)
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["branches"] == {
        "main": "held: refused by pre-push hook: BLOCKED: commitment book in diff"}
    assert rows[0]["status"] == "ok", rows[0]
    # Held is not backed up: nothing on origin, and the detector still sees it stranded.
    assert subprocess.run(["git", "rev-parse", "--verify", "-q", "refs/kipi-mirror/main"],
                          cwd=bare, env=ENV, capture_output=True).returncode != 0
    assert stranded(repo) == "2"
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"path": "%s"}]}' % repo)
    monkeypatch.setattr(mirror, "gh_visibility", lambda slug: "private")
    assert mirror.main(["--registry", str(reg)]) == 0


@pytest.mark.parametrize("refuse", ["everything", "the mirror move only"])
def test_a_hook_refusal_on_the_rewind_path_is_held_too(tmp_path, instance, monkeypatch, refuse):
    """PR #1176 review, major: mirrored, then amended, then refused by its own hook. The
    archive push (or the lease push) met the hook and failed every run."""
    repo, bare, old_tip = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    sh(repo, "commit", "-q", "--amend", "-m", "local-2 amended")      # throwaway clone
    if refuse == "everything":
        _refusing_pre_push_hook(repo)
    else:
        hook = Path(repo) / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\nwhile read l s r o; do case $r in refs/kipi-mirror/*)\n"
                        "echo 'BLOCKED: commitment book in diff' >&2; exit 1;; esac; done\n")
        hook.chmod(0o755)
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["status"] == "ok", rows[0]
    assert rows[0]["branches"]["main"] == (
        "held: refused by pre-push hook: BLOCKED: commitment book in diff")
    assert sh(bare, "rev-parse", "refs/kipi-mirror/main") == old_tip   # never moved
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"path": "%s"}]}' % repo)
    monkeypatch.setattr(mirror, "gh_visibility", lambda slug: "private")
    assert mirror.main(["--registry", str(reg)]) == 0


def test_a_hook_refusal_on_top_of_a_remote_rejection_still_fails(instance, monkeypatch):
    """Negative self-test: 'held' needs the same push to pass without the hook. When the
    no-hook dry run also fails, the refusal is not the hook's alone and the run exits 1."""
    repo, _, _ = instance
    _refusing_pre_push_hook(repo)
    real_git = mirror.git

    def git_remote_refuses_too(r, *args, timeout=120):
        if args and args[0] == "push" and "--dry-run" in args:
            return subprocess.CompletedProcess(args, 1, "", "remote: denied")
        return real_git(r, *args, timeout=timeout)

    monkeypatch.setattr(mirror, "git", git_remote_refuses_too)
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["status"] == "failed"
    assert rows[0]["branches"]["main"].startswith("rejected")


def test_a_broken_registry_exits_1(tmp_path):
    """PR #1157 review, minor: a missing registry used to exit 0 with no output."""
    assert mirror.main(["--registry", str(tmp_path / "missing.json")]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert mirror.main(["--registry", str(bad)]) == 1


def test_one_transient_gh_failure_is_retried(monkeypatch):
    """PR #1157 review, minor: one 502 used to fail the whole run."""
    answers = iter(["unknown", "private"])
    monkeypatch.setattr(mirror, "_gh_visibility_once", lambda slug: next(answers))
    monkeypatch.setattr(mirror.time, "sleep", lambda s: None)
    assert mirror.gh_visibility("acme/inst") == "private"
    monkeypatch.setattr(mirror, "_gh_visibility_once", lambda slug: "unknown")
    assert mirror.gh_visibility("acme/inst") == "unknown"


def test_second_run_is_a_no_op(instance):
    repo, _, _ = instance
    mirror.run([repo], visibility_of=lambda slug: "private")
    rows = mirror.run([repo], visibility_of=lambda slug: "private")
    assert rows[0]["branches"] == {}


def test_origin_slug_reads_github_urls():
    assert mirror.GITHUB_SLUG.search("https://github.com/acme/inst.git").group(1) == "acme/inst"
    assert mirror.GITHUB_SLUG.search("git@github.com:acme/inst").group(1) == "acme/inst"
    assert mirror.GITHUB_SLUG.search("https://gitlab.com/acme/inst.git") is None


def test_registry_filter_skips_merged_and_unmanaged(tmp_path, instance):
    repo, _, _ = instance
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"path": "%s"}, {"path": "%s", "status": "merged-2026"},'
                   ' {"path": "%s", "skeleton_managed": false}]}' % (repo, repo, tmp_path))
    assert mirror.fleet_repos(reg) == [repo]


@pytest.mark.parametrize("urls, words, want, rc", [
    (["git@github.com:o/a.git"], ["public"], "public", 3),
    (["https://github.com/o/a"], ["private"], "private", 0),
    (["https://github.com/o/a"], ["internal"], "unknown", 4),
    (["https://github.com/o/a"], [""], "unknown", 4),
    (["https://example.invalid/o/a"], [], "unknown", 4),
    # github.com that is not the host: o/a on GitHub is private, and that says nothing about these
    (["https://notgithub.com/o/a"], ["private"], "unknown", 4),
    (["https://example.invalid/github.com/o/a"], ["private"], "unknown", 4),
    (["https://example.invalid?x@github.com/o/a"], ["private"], "unknown", 4),
    (["git@example.invalid:github.com/o/a"], ["private"], "unknown", 4),
    (["ssh://git@github.com:22/o/a.git"], ["private"], "private", 0),
    (["/srv/a.git"], [], "private", 0),
    (["git@github.com:o/a.git", "git@github.com:o/b.git"], ["private", "public"], "public", 3),
    (["/srv/a.git", "https://example.invalid/o/a"], [], "unknown", 4),
])
def test_who_can_read_a_remote(tmp_path, monkeypatch, capsys, urls, words, want, rc):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=ENV)
    for i, url in enumerate(urls):
        args = ["remote", "add", "origin", url] if i == 0 else ["remote", "set-url", "--add", "--push", "origin", url]
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, env=ENV)
        if i == 0 and len(urls) > 1:    # the first --push address replaces the plain one
            subprocess.run(["git", "-C", str(tmp_path), "remote", "set-url", "--push", "origin", url], check=True, env=ENV)
    said = dict(zip(("o/a", "o/b"), words))
    monkeypatch.setattr(mirror, "_gh_visibility_once", lambda slug: said[slug])
    monkeypatch.setattr(mirror.time, "sleep", lambda s: None)
    assert mirror.main(["--may-carry", str(tmp_path), "origin"]) == rc
    assert capsys.readouterr().out.strip() == want


@pytest.mark.parametrize("second, status", [
    ("public", "skipped: a push address of acme/inst is public"),
    ("unknown", "failed: visibility of a push address of acme/inst unknown; pushed nothing"),
])
def test_the_mirror_counts_every_push_address(instance, monkeypatch, second, status):
    """origin's own repo is private and its second push address is not: neither one gets a push."""
    repo, bare, _tip = instance
    sh(repo, "remote", "set-url", "--add", "--push", "origin", str(bare))
    sh(repo, "remote", "set-url", "--add", "--push", "origin", "https://github.com/o/second")
    monkeypatch.setattr(mirror, "mirror_branch", lambda *a: pytest.fail("pushed"))
    row = mirror.run([repo], visibility_of={"acme/inst": "private", "o/second": second}.get)[0]
    assert (row["status"], row["branches"]) == (status, {})


def test_a_remote_that_does_not_exist_is_unknown(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=ENV)
    assert mirror.main(["--may-carry", str(tmp_path), "origin"]) == 4
    assert capsys.readouterr().out.strip() == "unknown"

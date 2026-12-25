"""ASK-7918: the skeleton's held content drains through a worktree branch + PR.

The shared checkout's default branch takes no unattended commit. Content the
auto-commit path owns is copied to a branch cut from origin/<default>, committed,
pushed, and opened as a PR; only then is the shared working-tree copy cleaned.
Files the path cannot own (unclassified, staged, .claude losses) stay dirty.
"""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import time

import pytest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                    "hooks", "auto-commit.py")
GUARD = os.path.join(os.path.dirname(HOOK), "..", ".q-system", "scripts",
                     "client-name-guard.py")
PR_OWNER = os.path.join(os.path.dirname(HOOK), "..", ".q-system", "scripts",
                        "pr-owner.py")

_spec = importlib.util.spec_from_file_location("auto_commit_drain", HOOK)
ac = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ac)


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
    bin_dir.mkdir(exist_ok=True)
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


def run_hook(repo, tmp_path, extra_env=None):
    extra, gh_log, linear_log, notify_log = fakes(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo),
               KIPI_CACHE_HOME=str(tmp_path / "cache"), **extra)
    if extra_env:
        env.update(extra_env)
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


@pytest.mark.parametrize("tracked", [True, False], ids=["tracked", "untracked"])
def test_cleanup_preserves_a_write_that_lands_after_the_hash_check(
        tmp_path, monkeypatch, tracked):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md" if tracked else "q-system/canonical/new.md"
    write(repo, rel, "after\n")
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    expected = ac._path_hash(rel)
    real_hash = ac._path_hash
    raced = {"done": False}

    def racy_hash(path):
        value = real_hash(path)
        if path == rel and not raced["done"]:
            raced["done"] = True
            write(repo, rel, "human late write\n")
        return value

    monkeypatch.setattr(ac, "_path_hash", racy_hash)
    landed, left = ac._cleanup_landed([(rel, tracked, expected)])

    assert (repo / rel).read_text() == "human late write\n"
    assert rel in left
    assert rel not in landed


@pytest.mark.parametrize("tracked", [True, False], ids=["tracked", "untracked"])
def test_cleanup_preserves_an_open_descriptor_write_after_the_moved_hash(
        tmp_path, monkeypatch, tracked):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md" if tracked else "q-system/canonical/new.md"
    write(repo, rel, "after\n")
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    expected = ac._path_hash(rel)
    real_hash = ac._path_hash
    fd = os.open(repo / rel, os.O_WRONLY | os.O_APPEND)
    raced = {"done": False}

    def racy_hash(path):
        value = real_hash(path)
        if path != rel and path.endswith(".src") and not raced["done"]:
            raced["done"] = True
            os.write(fd, b"human late write\n")
        return value

    try:
        monkeypatch.setattr(ac, "_path_hash", racy_hash)
        landed, left = ac._cleanup_landed([(rel, tracked, expected)])
    finally:
        os.close(fd)

    assert (repo / rel).read_text() == "after\nhuman late write\n"
    assert rel in left
    assert rel not in landed


@pytest.mark.parametrize("tracked", [True, False], ids=["tracked", "untracked"])
def test_cleanup_preserves_an_append_after_the_last_descriptor_census(
        tmp_path, monkeypatch, tracked):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md" if tracked else "q-system/canonical/new.md"
    write(repo, rel, "after\n")
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    expected = ac._path_hash(rel)
    real_remove = ac.os.remove
    late = "human append after final descriptor census\n"
    raced = {"done": False}

    def remove_with_late_append(path):
        if str(path).endswith(".src") and not raced["done"]:
            raced["done"] = True
            with open(path, "a") as writer:
                writer.write(late)
        return real_remove(path)

    monkeypatch.setattr(ac.os, "remove", remove_with_late_append)
    landed, left = ac._cleanup_landed([(rel, tracked, expected)])

    assert late in (repo / rel).read_text()
    assert rel in left
    assert rel not in landed


def test_cleanup_recovery_restores_a_late_descriptor_write(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    expected = ac._path_hash(rel)
    fd = os.open(repo / rel, os.O_WRONLY | os.O_APPEND)
    real_has_open = ac._has_open_descriptor
    monkeypatch.setattr(ac, "_has_open_descriptor", lambda path: False)
    try:
        landed, left = ac._cleanup_landed([(rel, True, expected)])
        assert landed == [rel]
        os.write(fd, b"late after cleanup\n")
    finally:
        os.close(fd)
        monkeypatch.setattr(ac, "_has_open_descriptor", real_has_open)

    ac._reap_cleanup_recoveries()

    assert (repo / rel).read_text() == "after\nlate after cleanup\n"


def test_cleanup_recovery_does_not_clobber_a_newer_working_tree_edit(
        tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    expected = ac._path_hash(rel)
    landed, _ = ac._cleanup_landed([(rel, True, expected)])
    assert landed == [rel]
    directory = ac._cleanup_recovery_dir(create=False)
    blob = next(os.path.join(directory, name) for name in os.listdir(directory)
                if name.endswith(".blob"))
    with open(blob, "a") as fh:
        fh.write("late after cleanup\n")
    write(repo, rel, "newer human edit\n")

    ac._reap_cleanup_recoveries()

    assert (repo / rel).read_text() == "newer human edit\n"
    assert os.path.exists(blob)
    assert "late after cleanup\n" in open(blob).read()


def test_a_clean_stop_restores_a_late_descriptor_write_from_recovery(
        tmp_path, monkeypatch):
    repo = make_repo(tmp_path, origin=False)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    expected = ac._path_hash(rel)
    fd = os.open(repo / rel, os.O_WRONLY | os.O_APPEND)
    monkeypatch.setattr(ac, "_has_open_descriptor", lambda path: False)
    try:
        landed, left = ac._cleanup_landed([(rel, True, expected)])
        assert landed == [rel]
        assert left == []
        os.write(fd, b"late after cleanup\n")
    finally:
        os.close(fd)
    assert (repo / rel).read_text() == "before\n"
    directory = ac._cleanup_recovery_dir(create=False)
    assert any(name.endswith(".blob") for name in os.listdir(directory))

    r, _, _, _ = run_hook(repo, tmp_path)

    assert (repo / rel).read_text() == "after\nlate after cleanup\n", (
        r.stdout, r.stderr)
    assert "auto-commit: no changes" not in r.stdout
    assert not [name for name in os.listdir(directory)
                if name.endswith((".blob", ".json"))]


def test_unclassified_only_tree_reports_ask_5583_once(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/human.txt", "human work\n")

    run_hook(repo, tmp_path)
    run_hook(repo, tmp_path)

    reported = [json.loads(line) for line in
                (tmp_path / "linear.log").read_text().splitlines()]
    notes = [call for call in reported
             if call[:2] == ["progress", "ASK-5583"]
             and "unclassified path" in call[2]]
    assert len(notes) == 1, reported


def test_ask_5583_report_recurs_after_the_path_leaves_a_dirty_tree(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "q-system/memory/open-loops.json", '["live"]\n')
    write(repo, "src/human.txt", "first\n")
    run_hook(repo, tmp_path)

    (repo / "src/human.txt").unlink()
    run_hook(repo, tmp_path)

    write(repo, "src/human.txt", "second\n")
    run_hook(repo, tmp_path)

    reported = [json.loads(line) for line in
                (tmp_path / "linear.log").read_text().splitlines()]
    notes = [call for call in reported
             if call[:2] == ["progress", "ASK-5583"]
             and "src/human.txt" in call[2]]
    assert len(notes) == 2, reported


def test_unclassified_names_are_client_redacted_before_linear(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/privateclient-roadmap.txt", "human work\n")
    home = tmp_path / "home"
    tokens = home / ".config" / "kipi" / "client-tokens"
    tokens.parent.mkdir(parents=True)
    tokens.write_text("privateclient\n")

    run_hook(repo, tmp_path, {"HOME": str(home),
                              "KIPI_AUTOCOMMIT_CLIENT_GUARD": GUARD})

    reported = [json.loads(line) for line in
                (tmp_path / "linear.log").read_text().splitlines()]
    notes = [call[2] for call in reported
             if call[:2] == ["progress", "ASK-5583"]]
    assert notes, reported
    assert all("privateclient" not in note for note in notes), notes
    assert any("[client]-roadmap.txt" in note for note in notes), notes


def test_fallback_linear_alert_redacts_unclassified_names(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/privateclient-roadmap.txt", "human work\n")
    home = tmp_path / "home"
    tokens = home / ".config" / "kipi" / "client-tokens"
    tokens.parent.mkdir(parents=True)
    tokens.write_text("privateclient\n")

    _, _, _, notify_log = run_hook(
        repo, tmp_path,
        {"HOME": str(home),
         "KIPI_AUTOCOMMIT_CLIENT_GUARD": GUARD,
         "KIPI_AUTOCOMMIT_LINEAR_SYNC": str(tmp_path / "no-linear-sync.py")})

    alerts = notify_log.read_text().splitlines()
    assert alerts
    assert all("privateclient" not in alert for alert in alerts), alerts
    assert any("[client]-roadmap.txt" in alert for alert in alerts), alerts


def test_concurrent_drains_open_one_pr(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "q-system/canonical/a.md", "after\n")
    extra, gh_log, _, _ = fakes(tmp_path)
    gh = tmp_path / "bin" / "gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys, time\n"
        "log = os.environ['GH_LOG']\n"
        "open(log, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1:3] == ['pr', 'create']:\n"
        "    deadline = time.time() + 3\n"
        "    while time.time() < deadline:\n"
        "        n = sum(1 for line in open(log) if '\"pr\", \"create\"' in line)\n"
        "        if n >= 2:\n"
        "            break\n"
        "        time.sleep(0.05)\n"
        "print('https://example.invalid/pr/1')\n")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo),
               KIPI_CACHE_HOME=str(tmp_path / "cache"), **extra)
    env.pop("CLAUDE_CODE_REMOTE", None)
    popen = lambda: subprocess.Popen(
        [sys.executable, HOOK], cwd=repo, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    first = popen()
    deadline = time.time() + 10
    while time.time() < deadline:
        if gh_log.exists() and '"pr", "create"' in gh_log.read_text():
            break
        time.sleep(0.02)
    time.sleep(1.1)
    second = popen()
    out1 = first.communicate(timeout=40)
    out2 = second.communicate(timeout=40)

    calls = [json.loads(line) for line in gh_log.read_text().splitlines()]
    prs = [call for call in calls if call[:2] == ["pr", "create"]]
    branches = [b for b in git(
        repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if b.strip()]
    assert len(prs) == 1, (out1, out2, calls)
    assert len(branches) == 1, (out1, out2, branches)


def test_drain_pr_names_the_ticket_pr_owner_reads(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "q-system/canonical/a.md", "after\n")

    run_hook(repo, tmp_path)

    branch = next(line.strip() for line in git(
        repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if line.strip())
    calls = [json.loads(line) for line in
             (tmp_path / "gh.log").read_text().splitlines()]
    pr = next(call for call in calls if call[:2] == ["pr", "create"])
    title = pr[pr.index("--title") + 1]

    spec = importlib.util.spec_from_file_location("pr_owner_under_test", PR_OWNER)
    pr_owner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pr_owner)
    assert pr_owner.ticket_candidates(branch, title) == ["ASK-5583"]


def test_transient_open_descriptor_retries_cleanup_without_a_second_pr(tmp_path):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    fd = os.open(repo / rel, os.O_WRONLY | os.O_APPEND)
    try:
        first, gh_log, _, _ = run_hook(repo, tmp_path)
        assert "opened https://example.invalid/pr/1" in first.stdout
        assert (repo / rel).read_text() == "after\n"
    finally:
        os.close(fd)

    second, _, _, _ = run_hook(repo, tmp_path)

    calls = [json.loads(line) for line in gh_log.read_text().splitlines()]
    prs = [call for call in calls if call[:2] == ["pr", "create"]]
    branches = [b for b in git(
        repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if b.strip()]
    assert len(prs) == 1, (first.stdout, second.stdout, calls)
    assert len(branches) == 1, (first.stdout, second.stdout, branches)
    assert rel not in git(repo, "status", "--porcelain", "-uall").stdout


def test_fallback_alert_is_deduped_when_linear_is_unavailable(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "src/human.txt", "human work\n")
    missing = str(tmp_path / "no-linear-sync.py")

    run_hook(repo, tmp_path, {"KIPI_AUTOCOMMIT_LINEAR_SYNC": missing})
    run_hook(repo, tmp_path, {"KIPI_AUTOCOMMIT_LINEAR_SYNC": missing})

    alerts = (tmp_path / "notify.log").read_text().splitlines()
    assert len(alerts) == 1, alerts


def test_a_landed_path_reappearing_is_a_new_drain_event(tmp_path):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    run_hook(repo, tmp_path)
    write(repo, rel, "after again\n")

    run_hook(repo, tmp_path)

    calls = [json.loads(line) for line in
             (tmp_path / "gh.log").read_text().splitlines()]
    prs = [call for call in calls if call[:2] == ["pr", "create"]]
    assert len(prs) == 2, calls


def test_two_drains_of_one_path_set_in_one_second_get_different_branches(
        monkeypatch):
    """ASK-7918 cap RCA: the branch name is the drain's only de-dup key.

    With a second-granularity stamp, two Stop hooks draining the same path set
    inside one wall-clock second computed the SAME name, `git worktree add -b`
    failed with "already exists", and the second (real) drain event became a
    silent no-op. CI runs this file in 6.6s, so both stops land in one second
    there and only 1 PR of 2 was created.
    """
    frozen = time.gmtime(1_766_000_000)
    monkeypatch.setattr(ac.time, "gmtime", lambda *a: frozen)
    candidates = ["q-system/canonical/a.md"]

    first = ac._drain_branch_name(candidates)
    second = ac._drain_branch_name(candidates)

    assert first != second, first
    assert first.startswith(ac.DRAIN_BRANCH_PREFIX), first
    assert second.startswith(ac.DRAIN_BRANCH_PREFIX), second


def test_a_colliding_drain_branch_name_still_opens_a_worktree(
        tmp_path, monkeypatch):
    """A name collision must cost a retry, never a skipped drain event."""
    repo = make_repo(tmp_path)
    taken = f"{ac.DRAIN_BRANCH_PREFIX}collision"
    git(repo, "branch", taken, "origin/main")
    names = iter([taken, f"{taken}-1"])
    monkeypatch.setattr(ac, "PROJ_DIR", str(repo))
    monkeypatch.setattr(ac, "_drain_branch_name",
                        lambda candidates, attempt=0: next(names))
    wt = str(tmp_path / "drain-wt")

    branch, r = ac._open_drain_worktree(["q-system/canonical/a.md"], wt,
                                        "origin/main")

    assert r.returncode == 0, (r.stdout, r.stderr)
    assert branch == f"{taken}-1", branch
    assert os.path.isdir(os.path.join(wt, "q-system")), os.listdir(wt)


def test_an_open_descriptor_that_persists_does_not_republish(tmp_path):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    fd = os.open(repo / rel, os.O_WRONLY | os.O_APPEND)
    try:
        run_hook(repo, tmp_path)
        run_hook(repo, tmp_path)
    finally:
        os.close(fd)

    calls = [json.loads(line) for line in
             (tmp_path / "gh.log").read_text().splitlines()]
    prs = [call for call in calls if call[:2] == ["pr", "create"]]
    branches = [b for b in git(
        repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if b.strip()]
    assert len(prs) == 1, calls
    assert len(branches) == 1, branches
    assert (repo / rel).read_text() == "after\n"


def test_fallback_alert_returns_after_the_path_leaves_a_dirty_tree(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "q-system/memory/open-loops.json", '["live"]\n')
    write(repo, "src/human.txt", "first\n")
    missing = str(tmp_path / "no-linear-sync.py")
    run_hook(repo, tmp_path, {"KIPI_AUTOCOMMIT_LINEAR_SYNC": missing})

    (repo / "src/human.txt").unlink()
    run_hook(repo, tmp_path, {"KIPI_AUTOCOMMIT_LINEAR_SYNC": missing})

    write(repo, "src/human.txt", "second\n")
    run_hook(repo, tmp_path, {"KIPI_AUTOCOMMIT_LINEAR_SYNC": missing})

    alerts = (tmp_path / "notify.log").read_text().splitlines()
    assert len(alerts) == 2, alerts


def test_an_edit_after_a_deferred_cleanup_is_not_covered_by_the_old_pr(tmp_path):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, rel, "after\n")
    fd = os.open(repo / rel, os.O_WRONLY | os.O_APPEND)
    try:
        first, gh_log, _, _ = run_hook(repo, tmp_path)
        assert "opened https://example.invalid/pr/1" in first.stdout
        assert (repo / rel).read_text() == "after\n"
    finally:
        os.close(fd)
    first_branch = next(line.strip() for line in git(
        repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if line.strip())

    time.sleep(1.01)
    write(repo, rel, "new human bytes\n")
    second, _, _, _ = run_hook(repo, tmp_path)

    calls = [json.loads(line) for line in gh_log.read_text().splitlines()]
    prs = [call for call in calls if call[:2] == ["pr", "create"]]
    branches = [b.strip() for b in git(
        repo, "branch", "--list", "sana/auto-commit-drain-*").stdout.splitlines()
        if b.strip()]
    new_branches = [b for b in branches if b != first_branch]
    assert len(prs) == 2, (first.stdout, second.stdout, calls)
    assert len(new_branches) == 1, (first.stdout, second.stdout, branches)
    assert git(repo, "show",
               f"{new_branches[0]}:{rel}").stdout == "new human bytes\n"


@pytest.mark.parametrize("linear_available", [True, False],
                         ids=["ask5583", "fallback"])
def test_a_successful_drain_ends_the_report_event_for_the_landed_path(
        tmp_path, linear_available):
    repo = make_repo(tmp_path)
    rel = "q-system/canonical/a.md"
    write(repo, "q-system/memory/open-loops.json", '["live"]\n')
    env = {} if linear_available else {
        "KIPI_AUTOCOMMIT_LINEAR_SYNC": str(tmp_path / "no-linear-sync.py")}

    write(repo, rel, "first\n")
    git(repo, "add", "--", rel)
    run_hook(repo, tmp_path, env)

    git(repo, "reset", "-q", "HEAD", "--", rel)
    run_hook(repo, tmp_path, env)

    write(repo, rel, "second\n")
    git(repo, "add", "--", rel)
    run_hook(repo, tmp_path, env)

    if linear_available:
        reported = [json.loads(line) for line in
                    (tmp_path / "linear.log").read_text().splitlines()]
        notes = [call for call in reported
                 if call[:2] == ["progress", "ASK-5583"] and rel in call[2]]
        assert len(notes) == 2, reported
    else:
        alerts = (tmp_path / "notify.log").read_text().splitlines()
        assert len([alert for alert in alerts if rel in alert]) == 2, alerts
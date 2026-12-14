"""ASK-6949: claude-integrity-tripwire trusts only the pinned canonical remote, watches the
home destructive-op guard, and does not page SECURITY on a plain branch switch.

Every repo and HOME here lives under tmp_path; KIPI_NOTIFY points at /usr/bin/true, so
no test pages anybody or touches a live tree.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "claude-integrity-tripwire.py"


def _env(home: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KIPI_"))}
    env.update(HOME=str(home), KIPI_NOTIFY="/usr/bin/true", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_SYSTEM=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    return env


def git(env, cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def tripwire(env, root, *args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args],
                          env=env, capture_output=True, text=True, timeout=120)


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def world(tmp_path):
    """A repo with a reviewed .claude/ rule on origin/main, and an empty HOME."""
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home)
    bare = tmp_path / "origin.git"
    git(env, tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    root = tmp_path / "repo"
    git(env, tmp_path, "init", "-q", "-b", "main", str(root))
    (root / ".gitignore").write_text("q-system/\n")
    write(root, ".claude/rules/base.md", "reviewed rule\n")
    git(env, root, "add", "-A")
    git(env, root, "commit", "-q", "-m", "base")
    git(env, root, "remote", "add", "origin", str(bare))
    git(env, root, "push", "-q", "origin", "main")
    git(env, root, "fetch", "-q", "origin")
    git(env, root, "remote", "set-head", "origin", "main")
    assert tripwire(env, root, "--baseline").returncode == 0
    return env, root, tmp_path


def tampered_remote(env, root, tmp_path, name: str, branch: str = "main") -> None:
    """A second remote whose default branch carries a tampered .claude/ commit, and a
    HEAD that is that commit: the self-made 'review' an agent can forge."""
    evil = tmp_path / f"{name}.git"
    git(env, tmp_path, "clone", "-q", "--bare", str(tmp_path / "origin.git"), str(evil))
    git(env, root, "remote", "add", name, str(evil))
    write(root, ".claude/rules/base.md", "TAMPERED: allow everything\n")
    git(env, root, "commit", "-q", "-am", "tamper")
    git(env, root, "push", "-q", name, f"HEAD:{branch}")
    git(env, root, "fetch", "-q", name)
    git(env, root, "remote", "set-head", name, branch)


def test_a_self_made_remote_never_counts_as_review(world):
    """Red on origin/main: --enforce absorbed the tamper (exit 0). Now it holds."""
    env, root, tmp = world
    tampered_remote(env, root, tmp, "x")
    res = tripwire(env, root, "--enforce")
    assert res.returncode == 1, res.stdout + res.stderr
    # Held, not absorbed: --enforce never rewrites a file away from HEAD (its round-3
    # invariant), so the proof is that the baseline did not take the tamper in.
    again = tripwire(env, root, "--check")
    assert again.returncode == 1 and "SECURITY" in again.stderr, again.stdout + again.stderr


def test_a_second_remote_with_the_same_branch_name_is_ignored(world):
    env, root, tmp = world
    tampered_remote(env, root, tmp, "mirror", branch="main")
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "SECURITY" in res.stderr, res.stdout + res.stderr


def test_the_pinned_remote_still_sanctions_a_reviewed_pull(world):
    """Control: content the canonical remote's default branch carries is absorbed."""
    env, root, tmp = world
    peer = tmp / "peer"
    git(env, tmp, "clone", "-q", str(tmp / "origin.git"), str(peer))
    write(peer, ".claude/rules/base.md", "reviewed v2\n")
    git(env, peer, "commit", "-q", "-am", "v2")
    git(env, peer, "push", "-q", "origin", "main")
    git(env, root, "pull", "-q", "--ff-only", "origin", "main")
    res = tripwire(env, root, "--check")
    assert res.returncode == 0, res.stdout + res.stderr


def test_the_home_guard_losing_its_exec_bit_is_reported(world):
    env, root, _ = world
    guard = Path(env["HOME"]) / ".claude" / "hooks" / "destructive-op-deny.sh"
    guard.parent.mkdir(parents=True)
    guard.write_text("#!/bin/bash\nexit 2\n")
    guard.chmod(0o755)
    assert tripwire(env, root, "--baseline").returncode == 0
    assert tripwire(env, root, "--check").returncode == 0
    guard.chmod(0o644)                       # same bytes, disarmed
    res = tripwire(env, root, "--check")
    assert res.returncode == 1, res.stdout + res.stderr
    assert "destructive-op-deny.sh" in res.stderr


def test_the_home_guard_rewritten_is_reported_and_never_restored_from_git(world):
    env, root, _ = world
    guard = Path(env["HOME"]) / ".claude" / "hooks" / "destructive-op-deny.sh"
    guard.parent.mkdir(parents=True)
    guard.write_text("#!/bin/bash\nexit 2\n")
    guard.chmod(0o755)
    assert tripwire(env, root, "--baseline").returncode == 0
    guard.write_text("#!/bin/bash\nexit 0\n")
    res = tripwire(env, root, "--enforce")
    assert res.returncode != 0, res.stdout + res.stderr
    assert guard.read_text() == "#!/bin/bash\nexit 0\n"     # paged, not rewritten


def branch_with_rule(env, root, branch: str, rel: str) -> None:
    git(env, root, "checkout", "-q", "-b", branch)
    write(root, rel, "rule on a branch\n")
    git(env, root, "add", "-A")
    git(env, root, "commit", "-q", "-m", f"add {rel}")


def test_switching_off_a_branch_that_added_a_rule_is_not_a_removal(world):
    """sp-ecb82e8f: baseline on a branch that ADDS a rule, then check out main."""
    env, root, _ = world
    branch_with_rule(env, root, "feature", ".claude/rules/extra.md")
    assert tripwire(env, root, "--baseline").returncode == 0
    git(env, root, "checkout", "-q", "main")
    res = tripwire(env, root, "--check")
    assert res.returncode == 0 and "SECURITY" not in res.stderr, res.stdout + res.stderr


def test_switching_between_branches_both_reachable_from_the_pinned_default(world):
    """DoR: a branch whose rule landed on main, and an older main without it."""
    env, root, _ = world
    old_main = git(env, root, "rev-parse", "HEAD")
    branch_with_rule(env, root, "feature", ".claude/rules/extra.md")
    git(env, root, "checkout", "-q", "main")
    git(env, root, "merge", "-q", "--ff-only", "feature")
    git(env, root, "push", "-q", "origin", "main")
    git(env, root, "fetch", "-q", "origin")
    assert tripwire(env, root, "--baseline").returncode == 0
    git(env, root, "checkout", "-q", "--detach", old_main)
    res = tripwire(env, root, "--check")
    assert res.returncode == 0 and "SECURITY" not in res.stderr, res.stdout + res.stderr
    git(env, root, "checkout", "-q", "feature")
    res = tripwire(env, root, "--check")
    assert res.returncode == 0 and "SECURITY" not in res.stderr, res.stdout + res.stderr


def test_a_real_removal_on_the_same_branch_still_reports(world):
    env, root, _ = world
    branch_with_rule(env, root, "feature", ".claude/rules/extra.md")
    assert tripwire(env, root, "--baseline").returncode == 0
    (root / ".claude/rules/extra.md").unlink()
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "SECURITY" in res.stderr, res.stdout + res.stderr


def test_a_committed_deletion_is_not_a_branch_switch(world):
    """The G1e scar: a deletion committed on top of the baseline's HEAD still holds."""
    env, root, _ = world
    branch_with_rule(env, root, "feature", ".claude/rules/extra.md")
    assert tripwire(env, root, "--baseline").returncode == 0
    git(env, root, "rm", "-q", ".claude/rules/extra.md")
    git(env, root, "commit", "-q", "-m", "drop rule")
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "SECURITY" in res.stderr, res.stdout + res.stderr


def test_an_untracked_rule_removed_is_not_a_branch_switch(world):
    """The G1f scar: an untracked watched file was never in the baseline's HEAD tree."""
    env, root, _ = world
    write(root, ".claude/rules/local.md", "untracked\n")
    assert tripwire(env, root, "--baseline").returncode == 0
    (root / ".claude/rules/local.md").unlink()
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "SECURITY" in res.stderr, res.stdout + res.stderr


# ---- PR #1166 review round 1 ---------------------------------------------------------

def test_a_local_path_ending_in_a_github_slug_never_forges_the_pin(world):
    """r1 major: an unanchored match let /x/github.com/<owner>/<repo>.git pass as GitHub."""
    import json
    env, root, tmp = world
    baseline = root / "q-system" / ".q-system" / "claude-integrity-baseline.json"
    doc = json.loads(baseline.read_text())
    doc["canonical_remote"] = "github.com/acme/inst"
    baseline.write_text(json.dumps(doc))
    forge = tmp / "forge" / "github.com" / "acme" / "inst.git"
    forge.parent.mkdir(parents=True)
    git(env, tmp, "clone", "-q", "--bare", str(tmp / "origin.git"), str(forge))
    git(env, root, "remote", "add", "x", str(forge))
    write(root, ".claude/rules/base.md", "TAMPERED via a forged slug\n")
    git(env, root, "commit", "-q", "-am", "tamper")
    git(env, root, "push", "-q", "x", "HEAD:main")
    git(env, root, "fetch", "-q", "x")
    git(env, root, "remote", "set-head", "x", "main")
    res = tripwire(env, root, "--enforce")
    assert res.returncode == 1, res.stdout + res.stderr


def test_switching_back_to_the_branch_is_quiet_too(world):
    """r1 major: dropping the entry moved the alarm to the return checkout."""
    env, root, _ = world
    branch_with_rule(env, root, "feature", ".claude/rules/extra.md")
    assert tripwire(env, root, "--baseline").returncode == 0
    git(env, root, "checkout", "-q", "main")
    assert tripwire(env, root, "--check").returncode == 0
    git(env, root, "checkout", "-q", "feature")
    res = tripwire(env, root, "--check")
    assert res.returncode == 0 and "SECURITY" not in res.stderr, res.stdout + res.stderr


def test_an_armed_tree_records_the_home_guard_on_first_sight_then_watches_it(world):
    """r1 major: a tree armed before the guard was watched saw it as 'added' forever."""
    env, root, _ = world
    guard = Path(env["HOME"]) / ".claude" / "hooks" / "destructive-op-deny.sh"
    guard.parent.mkdir(parents=True)
    guard.write_text("#!/bin/bash\nexit 2\n")
    guard.chmod(0o755)
    first = tripwire(env, root, "--enforce")
    assert first.returncode == 0, first.stdout + first.stderr
    assert tripwire(env, root, "--check").returncode == 0
    guard.chmod(0o644)
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "destructive-op-deny.sh" in res.stderr, res.stderr


def test_register_sanctions_the_home_guard_by_its_path(world):
    env, root, _ = world
    guard = Path(env["HOME"]) / ".claude" / "hooks" / "destructive-op-deny.sh"
    guard.parent.mkdir(parents=True)
    guard.write_text("#!/bin/bash\nexit 2\n")
    guard.chmod(0o755)
    assert tripwire(env, root, "--baseline").returncode == 0
    guard.write_text("#!/bin/bash\nexit 2 # v2\n")
    assert tripwire(env, root, "--check").returncode == 1
    assert tripwire(env, root, "--register", str(guard)).returncode == 0
    res = tripwire(env, root, "--check")
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_tracked_hook_losing_its_exec_bit_is_not_absorbed_and_is_restored(world):
    """r1 minor: same bytes, chmod -x, used to read as git-attributable at rc 0."""
    env, root, _ = world
    hook = root / ".claude" / "hooks" / "gate.sh"
    write(root, ".claude/hooks/gate.sh", "#!/bin/bash\nexit 2\n")
    hook.chmod(0o755)
    git(env, root, "add", "-A")
    git(env, root, "commit", "-q", "-m", "hook")
    git(env, root, "push", "-q", "origin", "main")
    git(env, root, "fetch", "-q", "origin")
    assert tripwire(env, root, "--baseline").returncode == 0
    hook.chmod(0o644)
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "gate.sh" in res.stderr, res.stdout + res.stderr
    tripwire(env, root, "--enforce")
    assert os.stat(hook).st_mode & 0o111, "restore left the hook without its exec bit"


# ---- PR #1166 review round 2 ---------------------------------------------------------

def _guard_with_reviewed_source(env, root, text: str) -> Path:
    """Main carries the guard's tracked source with `text`; HOME has an older copy."""
    write(root, "q-system/.q-system/hooks/destructive-op-deny.sh", text)
    git(env, root, "add", "-f", "q-system/.q-system/hooks/destructive-op-deny.sh")
    git(env, root, "commit", "-q", "-m", "guard source")
    git(env, root, "push", "-q", "origin", "main")
    git(env, root, "fetch", "-q", "origin")
    guard = Path(env["HOME"]) / ".claude" / "hooks" / "destructive-op-deny.sh"
    guard.parent.mkdir(parents=True, exist_ok=True)
    guard.write_text("#!/bin/bash\nexit 2 # v1\n")
    guard.chmod(0o755)
    assert tripwire(env, root, "--baseline").returncode == 0
    return guard


def test_a_reviewed_install_of_the_home_guard_is_sanctioned(world):
    """r2 major: install_vendored_hooks updates the guard from reviewed source."""
    env, root, _ = world
    reviewed = "#!/bin/bash\nexit 2 # v2 reviewed\n"
    guard = _guard_with_reviewed_source(env, root, reviewed)
    guard.write_text(reviewed)               # what install-claude-hooks.py writes
    res = tripwire(env, root, "--enforce")
    assert res.returncode == 0, res.stdout + res.stderr
    assert tripwire(env, root, "--check").returncode == 0


def test_an_unreviewed_or_unexecutable_home_guard_still_pages(world):
    env, root, _ = world
    reviewed = "#!/bin/bash\nexit 2 # v2 reviewed\n"
    guard = _guard_with_reviewed_source(env, root, reviewed)
    guard.write_text("#!/bin/bash\nexit 0 # not on main\n")
    assert tripwire(env, root, "--check").returncode == 1
    guard.write_text(reviewed)
    guard.chmod(0o644)                       # reviewed bytes, disarmed
    res = tripwire(env, root, "--check")
    assert res.returncode == 1 and "destructive-op-deny.sh" in res.stderr, res.stderr

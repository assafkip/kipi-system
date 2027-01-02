"""ASK-6952: both guards parse the argv forms git accepts, not one spelling.

THE DEFECT, measured on main 40945d01:
- merge-bypass-gate.py handled `-C` only, so `git --git-dir=<p> push origin main`
  read the remote of the session cwd, saw no GitHub remote, and allowed.
- destructive-op-deny.sh tested only `-D`, so `git branch --delete --force` and
  `git branch -d -f` deleted an unmerged branch with no prompt.

The push cases use throwaway repos whose github.com URL is never contacted (the
gate only reads `remote get-url`). The hook cases run under a fake HOME and only
decide. The allow cases are the negative controls.
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import tempfile

import pytest

QSYS = pathlib.Path(__file__).resolve().parents[1]
HOOK = QSYS / "hooks" / "destructive-op-deny.sh"
GATE = QSYS / "scripts" / "merge-bypass-gate.py"
GH = "https://github.com/example/repo.git"


def _load_gate():
    spec = importlib.util.spec_from_file_location("merge_bypass_gate_6952", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # These cases ask what a command means, not how fast the gate is. Its 3.2 seconds ran out on a busy
    # GitHub machine and a safe merge read as refused (run 53087403491 attempt 6, ASK-8300).
    mod._GH_BUDGET_S = 120.0
    return mod


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


@pytest.fixture
def gh_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("MERGE_GATE_PROTECTED_REPOS", "example/repo")
    repo = tmp_path / "gh"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "feature")
    _git(repo, "config", "user.email", "t@t.test")
    _git(repo, "config", "user.name", "t")
    (repo / "f.txt").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "seed")
    _git(repo, "remote", "add", "origin", GH)
    outside = tmp_path / "outside"
    outside.mkdir()
    return repo, outside


@pytest.mark.parametrize("form", ["--git-dir={g}", "--git-dir {g}"])
def test_git_dir_push_to_main_is_denied(gh_repo, form):
    repo, outside = gh_repo
    cmd = "git " + form.format(g=repo / ".git") + " push origin main"
    got, reason = _load_gate().classify(cmd, str(outside))
    assert got == "deny", reason


@pytest.fixture
def instance_repo(tmp_path, monkeypatch):
    """A fleet instance: q-system/ at its root, a remote NOT in the allowlist.
    No MERGE_GATE_PROTECTED_REPOS pin, so only the fleet marker protects it
    (PR #1112 review r1, major: the pinned fixture never reached that path)."""
    monkeypatch.delenv("MERGE_GATE_PROTECTED_REPOS", raising=False)
    repo = tmp_path / "inst"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "feature")
    _git(repo, "config", "user.email", "t@t.test")
    _git(repo, "config", "user.name", "t")
    (repo / "q-system").mkdir()
    (repo / "q-system" / "f.txt").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "seed")
    _git(repo, "remote", "add", "origin", "https://github.com/other/kipi-instance.git")
    outside = tmp_path / "outside2"
    outside.mkdir()
    return repo, outside


@pytest.mark.parametrize("cmd,where", [
    ("git push origin main", "repo"),
    ("git --git-dir=.git push origin main", "repo"),
    ("git --git-dir={g} push origin main", "outside"),
    ("git -C {g} push origin main", "outside"),
    # sp-81f9f3a1 (PR #1112 r3, minor): a session cwd inside the .git dir
    # resolved to that dir, _repo_root failed there, and the deny fell to the
    # remote allowlist, which names only kipi-system.
    ("git push origin main", "gitdir"),
    ("git push origin main", "githooks"),
    ("git -C {g}/hooks push origin main", "outside"),
])
def test_git_dir_push_on_a_fleet_instance_is_denied(instance_repo, cmd, where):
    repo, outside = instance_repo
    cwd = {"repo": repo, "outside": outside, "gitdir": repo / ".git",
           "githooks": repo / ".git" / "hooks"}[where]
    got, reason = _load_gate().classify(cmd.format(g=repo / ".git"), str(cwd))
    assert got == "deny", reason


def test_push_to_feature_from_inside_git_dir_is_allowed(instance_repo):
    repo, _ = instance_repo
    got, reason = _load_gate().classify("git push origin feature", str(repo / ".git"))
    assert got == "allow", reason


def test_git_dir_push_to_feature_is_allowed(gh_repo):
    repo, outside = gh_repo
    cmd = f"git --git-dir={repo / '.git'} push origin feature"
    got, reason = _load_gate().classify(cmd, str(outside))
    assert got == "allow", reason


def decide(command):
    # The hook only reads this HOME; removing it on return keeps a run from
    # leaving one folder per case in the temp folder (399 argvspell-* on 2026-12-22).
    with tempfile.TemporaryDirectory(prefix="argvspell-") as home:
        os.makedirs(os.path.join(home, ".claude", "audit"), exist_ok=True)
        env = dict(os.environ, HOME=home)
        env.pop("ALLOW_DESTRUCTIVE", None)
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/tmp"}
        proc = subprocess.run(["bash", str(HOOK)], input=json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=30)
        out = proc.stdout.strip()
        if not out:
            return "allow"
        return json.loads(out)["hookSpecificOutput"].get("permissionDecision", "allow")


# Lesson a-blocked-branch-delete-is-an-approval-request: these forced forms are
# the block half of the approval loop. The deny routes to a one-shot grant for
# the identical command; the allow cases below pin the merged-only boundary.
@pytest.mark.parametrize("command", [
    "git branch --delete --force foo",
    "git branch -d -f foo",
    "git branch -df foo",
    "git branch --delete -f foo",
    "git -C /tmp/r branch -d --force foo",
    "git branch --del --for foo",
    "git branch --dele --forc foo",
])
def test_branch_delete_with_force_is_denied(command):
    assert decide(command) == "deny", command


@pytest.mark.parametrize("command", [
    "git branch -d foo",
    "git branch --delete foo",
    "git branch -f foo HEAD",
    "git branch --list",
    "git branch --del foo",
])
def test_merged_delete_and_plain_branch_ops_pass(command):
    assert decide(command) == "allow", command

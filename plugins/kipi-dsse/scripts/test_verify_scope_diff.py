"""ASK-2130: verify compares the issue's diff to allowed_files, so a Bash write is in scope too.

The scope hook fires only on Edit, Write and NotebookEdit. Measured 2026-09-26: an Edit of an
out-of-scope file was refused while the same write through `python3 -c` in Bash went through.
These tests write files the way Bash does (plain file I/O, no tool, no hook) and expect verify
to refuse. CONTROL FIRST: an in-scope change verifies, so a refusal cannot come from a verify
that refuses everything.

Fixtures come from the real producers via test_issue_runner_verifiable_green._repo (real
prd_split, real load and approve) in a tmp git repo. Nothing touches a live ledger.
"""
import subprocess

from test_issue_runner_verifiable_green import REAL_TEST, _issue, _state, _tool_repo


def test_an_in_scope_change_verifies(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    (repo / "scripts/tool.py").write_text("def answer():\n    return 42  # edited\n")
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr


def test_approve_records_the_scope_base(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    base = _state(repo).get("scope_base")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                          text=True).stdout.strip()
    assert base and base["sha"] == head, base


def test_a_bash_style_write_to_a_tracked_out_of_scope_file_is_refused(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    (repo / "README.md").write_text("# changed through bash\n")
    r = _issue(repo, "verify")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "README.md" in r.stderr and "not in allowed_files" in r.stderr
    assert not (_state(repo).get("receipts") or {}).get("verified")


def test_a_new_untracked_out_of_scope_file_is_refused(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    (repo / "notes.txt").write_text("stray\n")
    r = _issue(repo, "verify")
    assert r.returncode == 2 and "notes.txt" in r.stderr, r.stdout + r.stderr


def test_a_committed_out_of_scope_change_is_refused(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    (repo / "README.md").write_text("# committed\n")
    subprocess.run(["git", "commit", "-qam", "x"], cwd=repo, capture_output=True)
    r = _issue(repo, "verify")
    assert r.returncode == 2 and "README.md" in r.stderr, r.stdout + r.stderr


def _git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_a_mid_issue_merge_of_main_is_not_the_issues_change(tmp_path):
    """PR #1122 round 1: main's work merged into the branch is main's, not the issue's."""
    repo = _tool_repo(tmp_path, REAL_TEST)
    start = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "upstream")
    (repo / "README.md").write_text("# changed on main\n")
    _git(repo, "commit", "-qam", "main moved")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "-")
    _git(repo, "merge", "-q", "--no-edit", "refs/remotes/origin/main")
    assert _git(repo, "rev-parse", "HEAD") != start
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_plugin_version_bump_rides_with_an_in_scope_plugin_change(tmp_path):
    """PR #1122 round 1: the pre-commit hook bumps plugin.json when a plugin changes."""
    from test_issue_runner_verifiable_green import _repo
    tool = "plugins/p/scripts/tool.py"
    repo = _repo(tmp_path, {tool: "x = 1\n", "plugins/p/.claude-plugin/plugin.json": "{}\n",
                            "plugins/q/.claude-plugin/plugin.json": "{}\n"},
                 [tool], f"python3 {tool}")
    (repo / tool).write_text("x = 2\n")
    (repo / "plugins/p/.claude-plugin/plugin.json").write_text('{"version": "2"}\n')
    assert _issue(repo, "verify").returncode == 0
    # ...and only for that plugin: another plugin's manifest is still out of scope.
    (repo / "plugins/q/.claude-plugin/plugin.json").write_text('{"version": "2"}\n')
    r = _issue(repo, "verify")
    assert r.returncode == 2 and "plugins/q/.claude-plugin/plugin.json" in r.stderr, r.stderr


def test_a_reloaded_issue_records_a_scope_base_and_still_refuses_a_stray(tmp_path):
    """PR #1122 round 1: load + approve on an in-progress issue left no base."""
    repo = _tool_repo(tmp_path, REAL_TEST)
    assert _issue(repo, "load", "probe-1").returncode == 0
    assert _issue(repo, "approve").returncode == 0
    assert _state(repo).get("scope_base"), _state(repo)
    (repo / "notes.txt").write_text("stray\n")
    r = _issue(repo, "verify")
    assert r.returncode == 2 and "notes.txt" in r.stderr, r.stdout + r.stderr


def test_the_remote_default_branch_is_read_not_assumed_main(tmp_path):
    """PR #1122 round 2: 8 fleet repos have a default branch other than main."""
    repo = _tool_repo(tmp_path, REAL_TEST)
    _git(repo, "checkout", "-q", "-b", "upstream")
    (repo / "README.md").write_text("# changed on trunk\n")
    _git(repo, "commit", "-qam", "trunk moved")
    _git(repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    _git(repo, "checkout", "-q", "-")
    _git(repo, "merge", "-q", "--no-edit", "refs/remotes/origin/trunk")
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr


def test_close_refuses_a_stray_written_after_verify(tmp_path):
    """PR #1122 round 2: close re-runs the scope check."""
    repo = _tool_repo(tmp_path, REAL_TEST)
    assert _issue(repo, "verify").returncode == 0
    (repo / "notes.txt").write_text("stray after verify\n")
    r = _issue(repo, "close")
    assert r.returncode == 2 and "notes.txt" in r.stderr, r.stdout + r.stderr


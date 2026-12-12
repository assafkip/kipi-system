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

"""ASK-3417: a finding written as path:line must be in scope when its path is.

Reviewers report findings as `tests/chief_isolation.py:185`. `issue_findings.py add`
matched that whole string against allowed_files, so fnmatch missed and the row was
stamped out_of_scope=true. `count --in-scope-pending` skips out-of-scope rows, so a
pending finding that IS in scope could not block close: the gate failed open. Seen on
ASK-3415, where three findings from a Claude review were all flagged out of scope.

Every case runs the real CLI in a tmp repo (CLAUDE_PROJECT_DIR), never a live ledger.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "issue_findings.py"
ALLOWED = ["tests/chief_isolation.py", "src/**"]


def _run(repo: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=repo, input=stdin,
                          capture_output=True, text=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(repo)})


def _add(repo: Path, issue: str, path: str) -> dict:
    item = [{"severity": "major", "body": "a real defect", "affected_path": path}]
    r = _run(repo, "add", issue, "--source", "claude-adversarial",
             "--allowed-files-json", json.dumps(ALLOWED), stdin=json.dumps(item))
    assert r.returncode == 0, r.stderr
    rows = json.loads(_run(repo, "list", issue).stdout)
    return rows[-1]


def _pending(repo: Path, issue: str) -> int:
    r = _run(repo, "count", issue, "--in-scope-pending")
    assert r.returncode == 0, r.stderr
    return int(r.stdout.strip())


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / ".git").mkdir()
    return tmp_path


@pytest.mark.parametrize("path", [
    "tests/chief_isolation.py:185",
    "tests/chief_isolation.py:185-190",
    "src/pkg/mod.py:12",
])
def test_a_path_line_inside_allowed_files_is_in_scope_and_blocks_close(repo, path):
    row = _add(repo, "ASK-1", path)
    assert row["out_of_scope"] is False, row
    # The reviewer's reference is kept as written; only the match strips the line.
    assert row["affected_path"] == path
    assert _pending(repo, "ASK-1") == 1


def test_control_a_bare_path_inside_allowed_files_is_in_scope(repo):
    assert _add(repo, "ASK-2", "tests/chief_isolation.py")["out_of_scope"] is False


@pytest.mark.parametrize("path", ["other/x.py:9", "other/x.py", "tests/chief_isolation.py.bak:3"])
def test_negative_a_path_outside_allowed_files_stays_out_of_scope(repo, path):
    # The strip must not widen scope: a line suffix on a foreign path is still foreign.
    row = _add(repo, "ASK-3", path)
    assert row["out_of_scope"] is True, row
    assert _pending(repo, "ASK-3") == 0

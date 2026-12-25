"""ASK-6892: `spillover add` refuses a finding on a file the open branch already
changes ("fix it in this PR"); a finding outside the branch's diff still files.

Data is consulting PR #864's own diff (automation/writer_lane.py and its test):
#864 was the follow-up PR opened for a review finding on #859's own files, the
shape this gate exists to stop. Real git, a real bare origin, the real CLI.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PRD_RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "prd_runner.py"
PR864_FILES = ("automation/writer_lane.py", "automation/test_writer_lane.py")


def _git(repo: Path, *args: str) -> None:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
                    "-c", "core.hooksPath=/dev/null", *args],
                   check=True, capture_output=True, env=env)


@pytest.fixture
def branch_repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / ".prd-os").mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "main", str(r))
    (r / "automation").mkdir()
    for p in PR864_FILES + ("automation/other.py",):
        (r / p).write_text("x = 1\n")
    (r / ".prd-os" / "config.json").write_text(json.dumps({
        "config_schema_version": 1, "prds_dir": ".prd-os/prds",
        "issues_dir": ".prd-os/issues", "findings_dir": ".prd-os/findings",
        "state_dir": ".claude/state"}))
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    _git(tmp_path, "clone", "-q", "--bare", str(r), str(tmp_path / "origin.git"))
    _git(r, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(r, "fetch", "-q", "origin")
    _git(r, "checkout", "-q", "-b", "sana/ask-6623-z")
    for p in PR864_FILES:
        (r / p).write_text("x = 2\n")
    _git(r, "commit", "-q", "-am", "the PR's own change")
    return r


def _add(repo: Path, desc: str, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PRD_RUNNER), "--repo-root", str(repo), "spillover", "add",
         "--source", "ASK-6623", "--severity", "medium", "--desc", desc, *extra],
        capture_output=True, text=True, cwd=str(repo))


def _ledger_ids(repo: Path) -> list:
    p = repo / ".prd-os" / "spillover.jsonl"
    return [json.loads(l)["id"] for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def test_a_finding_on_the_prs_own_file_is_refused(branch_repo):
    r = _add(branch_repo, "writer_lane.py: ls-files output is read without -z, so a "
                          "path with a newline splits into two rows (automation/writer_lane.py:88)")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "fix it in this PR" in r.stderr
    assert "automation/writer_lane.py" in r.stderr
    assert _ledger_ids(branch_repo) == []


def test_the_file_flag_is_checked_too(branch_repo):
    # The desc names only an out-of-diff file; --file alone must trigger the refusal.
    r = _add(branch_repo, "automation/other.py:3 calls the live-only reader, which drops "
                          "a quoted path and reports it as absent",
             "--file", "automation/test_writer_lane.py")
    assert r.returncode == 2, r.stdout + r.stderr
    # rc 2 alone is also argparse refusing an unknown flag (old runner).
    assert "fix it in this PR" in r.stderr
    assert _ledger_ids(branch_repo) == []


def test_a_finding_outside_the_diff_still_files(branch_repo):
    # Negative control: the gate must not refuse everything on a branch.
    r = _add(branch_repo, "automation/other.py:3 reads the ledger without the lock, so "
                          "a concurrent writer can lose a row")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(_ledger_ids(branch_repo)) == 1


def test_on_the_default_branch_nothing_is_refused(branch_repo):
    _git(branch_repo, "checkout", "-q", "main")
    r = _add(branch_repo, "automation/writer_lane.py:88 reads ls-files without -z, so a "
                          "newline in a path splits it into two rows")
    assert r.returncode == 0, r.stdout + r.stderr

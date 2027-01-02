"""ASK-6892: a DSSE finding on a file the open branch already changes cannot be
`deferred` ("fix it in this PR"); one outside the branch's diff still defers.

Data is consulting PR #864's own diff (automation/writer_lane.py and its test):
#864 was the follow-up PR for a finding on #859's own files. Real git, a real
bare origin, the real CLI.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ISSUE_FINDINGS = Path(__file__).resolve().parents[1] / "scripts" / "issue_findings.py"
ISSUE_ID = "fixnow-demo"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(cwd: Path, *args: str) -> None:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "-c", "core.hooksPath=/dev/null", *args],
                   cwd=str(cwd), check=True, capture_output=True, env=env)


@pytest.fixture
def branch(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "automation").mkdir()
    for p in ("automation/writer_lane.py", "automation/test_writer_lane.py", "automation/other.py"):
        (r / p).write_text("x = 1\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    _git(tmp_path, "clone", "-q", "--bare", str(r), str(tmp_path / "origin.git"))
    _git(r, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(r, "fetch", "-q", "origin")
    _git(r, "checkout", "-q", "-b", "sana/ask-6623-z")
    (r / "automation/writer_lane.py").write_text("x = 2\n")
    _git(r, "commit", "-q", "-am", "the PR's own change")
    rows = [{"id": f"finding-{i}", "issue_id": ISSUE_ID, "source": "codex-adversarial",
             "severity": "major", "disposition": "pending", "body": "a real bug",
             "affected_path": path, "out_of_scope": False,
             "created_at": "2026-12-11T00:00:00Z"}
            for i, path in ((1, "automation/writer_lane.py:88"), (2, "automation/other.py:3"),
                            (3, "writer_lane.py:12"))]
    (r / ".prd-os" / "issues" / "findings").mkdir(parents=True)
    (r / ".prd-os" / "issues" / "findings" / f"{ISSUE_ID}-findings.jsonl").write_text(
        "".join(json.dumps(x) + "\n" for x in rows))
    return r


def _defer(r: Path, fid: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(r))
    return subprocess.run([sys.executable, str(ISSUE_FINDINGS), "set-disposition", ISSUE_ID,
                           fid, "deferred", "--rationale", "later"],
                          capture_output=True, text=True, env=env, cwd=str(r))


def _disposition(r: Path, fid: str) -> str:
    p = r / ".prd-os" / "issues" / "findings" / f"{ISSUE_ID}-findings.jsonl"
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return {x["id"]: x["disposition"] for x in rows}[fid]


def test_deferring_a_finding_on_the_prs_own_file_is_refused(branch):
    out = _defer(branch, "finding-1")
    assert out.returncode == 2, out.stdout + out.stderr
    assert "fix it in this PR" in out.stderr
    assert _disposition(branch, "finding-1") == "pending"


def test_a_finding_outside_the_diff_still_defers(branch):
    out = _defer(branch, "finding-2")
    assert out.returncode == 0, out.stdout + out.stderr
    assert _disposition(branch, "finding-2") == "deferred"


def test_a_bare_filename_in_the_diff_is_refused_too(branch):
    # PR #1097 review minor: 657 of 12877 real rows carry a bare filename.
    out = _defer(branch, "finding-3")
    assert out.returncode == 2, out.stdout + out.stderr
    assert _disposition(branch, "finding-3") == "pending"

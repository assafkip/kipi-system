"""ASK-1805 (RECURRED sp-bc42f1d3): a `deferred` finding set from a linked worktree
must land in the ONE shared ledger, the main checkout's `.prd-os/spillover.jsonl`.

why: `*.jsonl` is gitignored, so a worktree-local ledger is never seen by `gates run`
from the main checkout. prd_runner fixed this with `_ledger_root` (--git-common-dir);
issue_findings.py kept `Path(repo_root) / ".prd-os"`, so every DSSE deferral made in a
worktree became an orphan the gate could not see. Real git repo and real `git worktree
add` here, because a fake `.git` dir is exactly the layout that hides the defect.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
ISSUE_FINDINGS = PLUGIN_ROOT / "scripts" / "issue_findings.py"
ISSUE_ID = "c2w-demo"
SID = f"defer-{ISSUE_ID}-finding-9"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(cwd: Path, *args: str) -> None:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "-c", "core.hooksPath=/dev/null", *args],
                   cwd=str(cwd), check=True, capture_output=True, env=env)


def _ids(path: Path) -> dict:
    if not path.exists():
        return {}
    out = {}
    for raw in path.read_text().splitlines():
        if raw.strip():
            rec = json.loads(raw)
            out[rec["id"]] = rec
    return out


@pytest.fixture
def main_and_worktree(tmp_path: Path):
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    (main / "README").write_text("x\n")
    _git(main, "add", "README")
    _git(main, "commit", "-q", "-m", "init")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "feature", str(wt))
    rec = {"id": "finding-9", "issue_id": ISSUE_ID, "source": "codex-adversarial",
           "severity": "major", "disposition": "pending", "body": "a real bug",
           "affected_path": "q-consult/pipeline/exporters.py",
           "out_of_scope": False, "created_at": "2026-08-24T00:00:00Z"}
    (wt / "issues" / "findings").mkdir(parents=True)
    (wt / "issues" / "findings" / f"{ISSUE_ID}-findings.jsonl").write_text(json.dumps(rec) + "\n")
    return main, wt


def _defer(wt: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(wt))
    return subprocess.run([sys.executable, str(ISSUE_FINDINGS), "set-disposition", ISSUE_ID,
                           "finding-9", "deferred", "--rationale", "later"],
                          capture_output=True, text=True, env=env, cwd=str(wt))


def test_a_worktree_deferral_lands_in_the_shared_ledger(main_and_worktree):
    main, wt = main_and_worktree
    out = _defer(wt)
    assert out.returncode == 0, out.stderr
    assert _ids(main / ".prd-os" / "spillover.jsonl").get(SID, {}).get("status") == "open"
    assert SID not in _ids(wt / ".prd-os" / "spillover.jsonl")


def test_re_disposition_from_the_worktree_resolves_the_shared_row(main_and_worktree):
    main, wt = main_and_worktree
    assert _defer(wt).returncode == 0
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(wt))
    out = subprocess.run([sys.executable, str(ISSUE_FINDINGS), "set-disposition", ISSUE_ID,
                          "finding-9", "accepted"], capture_output=True, text=True, env=env,
                         cwd=str(wt))
    assert out.returncode == 0, out.stderr
    assert _ids(main / ".prd-os" / "spillover.jsonl")[SID]["status"] == "resolved"

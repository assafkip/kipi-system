"""ASK-6996: a spillover row whose fix lives in another repo moves to that repo's
ledger, where its normal resolve gate applies.

Why move and not cross-repo proof: a runtime receipt binds to a file in the
ledger's own repo (runtime_receipt._repo_files_named). Letting a receipt name
"another repo" widens what counts as proof to any directory on disk. Moving the
row keeps the gate as it is: the row lands OPEN in the fix repo and closes
there with that repo's real caller. The hand version of this (re-add, resolve,
void with a MOVED pointer) was done four times on 2026-12-12 (ASK-148).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PRD_RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "prd_runner.py"


def _cli(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PRD_RUNNER), "--repo-root", str(repo), *args],
        capture_output=True, text=True)


def _mkrepo(root: Path) -> Path:
    (root / ".prd-os").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / ".prd-os" / "config.json").write_text(json.dumps({
        "config_schema_version": 1, "prds_dir": ".prd-os/prds",
        "issues_dir": ".prd-os/issues", "findings_dir": ".prd-os/findings",
        "state_dir": ".claude/state"}))
    return root


def _seed(repo: Path, rec: dict) -> None:
    with (repo / ".prd-os" / "spillover.jsonl").open("a") as fh:
        fh.write(json.dumps(rec) + "\n")


def _last(repo: Path, sid: str) -> dict | None:
    path = repo / ".prd-os" / "spillover.jsonl"
    if not path.is_file():
        return None
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r.get("id") == sid]
    return rows[-1] if rows else None


@pytest.fixture
def repos(tmp_path):
    src, dst = _mkrepo(tmp_path / "src"), _mkrepo(tmp_path / "dst")
    _seed(src, {"id": "sp1", "source": "ASK-1", "severity": "high",
                "description": "ledger bug in bots/x.py", "status": "open",
                "created_at": "2026-12-01T00:00:00Z", "linear_ref": "ASK-9"})
    return src, dst


def test_move_rehomes_an_open_row(repos):
    src, dst = repos
    r = _cli(src, "spillover", "move", "sp1", "--to-repo", str(dst),
             "--reason", "fix is in dst")
    assert r.returncode == 0, r.stderr
    moved = _last(dst, "sp1")
    assert moved["status"] == "open" and moved["severity"] == "high"
    assert moved["linear_ref"] == "ASK-9"
    assert moved["moved_from"]["id"] == "sp1"
    assert Path(moved["moved_from"]["repo"]) == src.resolve()
    old = _last(src, "sp1")
    assert old["status"] == "resolved"
    assert old["void_reason"].startswith("MOVED to ")
    assert Path(old["moved_to"]["repo"]) == dst.resolve()
    # The row is still blocking work, now in the repo that owns the fix.
    assert _cli(dst, "spillover", "check").returncode == 1
    assert _cli(src, "spillover", "check").returncode == 0


def test_move_keeps_promoted_status(repos):
    src, dst = repos
    rec = _last(src, "sp1")
    _seed(src, dict(rec, status="promoted"))
    assert _cli(src, "spillover", "move", "sp1", "--to-repo", str(dst),
                "--reason", "r").returncode == 0
    assert _last(dst, "sp1")["status"] == "promoted"


def test_move_refuses_a_resolved_row(repos):
    src, dst = repos
    assert _cli(src, "spillover", "resolve", "sp1", "--void", "dup").returncode == 0
    r = _cli(src, "spillover", "move", "sp1", "--to-repo", str(dst), "--reason", "r")
    assert r.returncode == 2
    assert "cannot move sp1" in r.stderr, r.stderr
    assert _last(dst, "sp1") is None


def test_move_refuses_a_repo_without_prd_os(repos, tmp_path):
    src, _ = repos
    bare = tmp_path / "bare"
    bare.mkdir()
    r = _cli(src, "spillover", "move", "sp1", "--to-repo", str(bare), "--reason", "r")
    assert r.returncode == 2
    assert "cannot move sp1" in r.stderr, r.stderr
    assert _last(src, "sp1")["status"] == "open"


def test_move_refuses_the_same_repo(repos):
    src, _ = repos
    r = _cli(src, "spillover", "move", "sp1", "--to-repo", str(src), "--reason", "r")
    assert r.returncode == 2
    assert "cannot move sp1" in r.stderr, r.stderr
    assert _last(src, "sp1")["status"] == "open"


def test_move_refuses_when_target_already_holds_the_id(repos):
    src, dst = repos
    _seed(dst, {"id": "sp1", "status": "open", "description": "other"})
    r = _cli(src, "spillover", "move", "sp1", "--to-repo", str(dst), "--reason", "r")
    assert r.returncode == 2
    assert "cannot move sp1" in r.stderr, r.stderr
    assert _last(src, "sp1")["status"] == "open"
    assert _last(dst, "sp1")["description"] == "other"


def test_move_requires_a_reason(repos):
    src, dst = repos
    r = _cli(src, "spillover", "move", "sp1", "--to-repo", str(dst))
    assert r.returncode != 0
    assert _last(dst, "sp1") is None


def test_moved_row_still_needs_proof_in_the_target(repos):
    """Negative control: moving does not weaken the receipt gate. The row claims
    a runtime control ("ledger"), so a receipt naming no real file in the target
    repo is still refused there."""
    src, dst = repos
    assert _cli(src, "spillover", "move", "sp1", "--to-repo", str(dst),
                "--reason", "r").returncode == 0
    receipt = dst / "receipt.json"
    receipt.write_text(json.dumps({
        "command": "python3 /nowhere/not_a_file.py", "output": "ok",
        "exit_code": 0, "ran_at": "2026-12-12T00:00:00Z"}))
    (dst / ".prd-os" / "issues").mkdir(parents=True)
    (dst / ".prd-os" / "issues" / "iss-1.md").write_text(
        "---\nid: iss-1\nstatus: closed\n---\n")
    r = _cli(dst, "spillover", "resolve", "sp1", "--resolution-ref", "iss-1",
             "--runtime-receipt", str(receipt))
    assert r.returncode == 2
    assert "names no file in this repo" in r.stderr
    assert _last(dst, "sp1")["status"] == "open"


# PR #1132 review round 1 (major): the move voided the source row as
# resolved + void_reason, which is exactly what the daily spillover-linear-check
# reads as "left the ledger, cancel its ticket". The target copy kept the same
# link, so it counted as already linked and nothing re-filed it. For a promoted
# row no gate held it at all. These drive the REAL checker over both ledgers.
CHECK = PRD_RUNNER.parents[3] / "q-system" / ".q-system" / "scripts" / "spillover-linear-check.py"


def _daily_check(repo: Path, capture: Path) -> subprocess.CompletedProcess:
    import os
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(capture))
    return subprocess.run([sys.executable, str(CHECK), str(repo)],
                          capture_output=True, text=True, env=env, timeout=120)


@pytest.mark.skipif(not CHECK.is_file(), reason="needs the kipi-system checker")
@pytest.mark.parametrize("status", ["open", "promoted"])
def test_daily_check_keeps_the_ticket_of_a_moved_row(tmp_path, status):
    src, dst = _mkrepo(tmp_path / "src"), _mkrepo(tmp_path / "dst")
    link = {"state": "filed", "identifier": "ASK-9999", "exit": 0,
            "at": "2026-12-12T00:00:00Z"}
    _seed(src, {"id": "sp9", "source": "ASK-1", "severity": "high",
                "description": "ledger bug in bots/x.py", "status": status,
                "created_at": "2026-12-12T00:00:00Z", "owner": "sana", "linear": link})
    r = _cli(src, "spillover", "move", "sp9", "--to-repo", str(dst), "--reason", "fix in dst")
    assert r.returncode == 0, r.stderr
    cap = tmp_path / "capture.txt"
    for repo in (src, dst):
        res = _daily_check(repo, cap)
        assert res.returncode == 0, res.stdout + res.stderr
    lines = cap.read_text().splitlines() if cap.exists() else []
    assert not [ln for ln in lines if ln.startswith("spillover-close ")], lines
    # The one ticket follows the row: still linked in dst, so it closes there
    # when dst resolves it, and no second ticket is filed.
    assert _last(dst, "sp9")["linear"]["identifier"] == "ASK-9999"
    assert "closed_at" not in _last(src, "sp9")["linear"]

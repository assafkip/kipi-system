"""ASK-6650: spillover rows carry capture-time blob hashes of the files they name.

Isolation: a tmp git repo with the real ticket_fingerprint.py, alert-to-linear.py
and spillover-linear-check.py copied into q-system/.q-system/scripts/ (the
production layout) and KIPI_ALERT_CAPTURE set, so nothing reaches Linear.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PRD_RUNNER = PLUGIN_ROOT / "scripts" / "prd_runner.py"
FINDINGS_WRITER = PLUGIN_ROOT / "scripts" / "findings_writer.py"
SKEL_SCRIPTS = PLUGIN_ROOT.parents[1] / "q-system" / ".q-system" / "scripts"
DSSE_FINDINGS = PLUGIN_ROOT.parents[0] / "kipi-dsse" / "scripts" / "issue_findings.py"
PRD_ID = "prd-demo-2026-12-08"
TARGET = "pkg/target_module.py"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / ".prd-os").mkdir(parents=True)
    _git(tmp_path, "init", "-q", str(r))
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / ".prd-os" / "config.json").write_text(json.dumps({
        "config_schema_version": 1, "prds_dir": ".prd-os/prds",
        "issues_dir": ".prd-os/issues", "findings_dir": ".prd-os/findings",
        "state_dir": ".claude/state"}))
    dest = r / "q-system" / ".q-system" / "scripts"
    dest.mkdir(parents=True)
    for name in ("alert-to-linear.py", "spillover-linear-check.py", "ticket_fingerprint.py"):
        shutil.copy2(SKEL_SCRIPTS / name, dest / name)
    (r / "pkg").mkdir()
    (r / TARGET).write_text("X = 1\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def _run(script, repo, cap, *args):
    env = dict(os.environ, KIPI_ALERT_CAPTURE=str(cap))
    return subprocess.run([sys.executable, str(script), "--repo-root", str(repo), *args],
                          capture_output=True, text=True, env=env, timeout=120)


def _ledger(repo):
    items = {}
    for raw in (repo / ".prd-os" / "spillover.jsonl").read_text().splitlines():
        if raw.strip():
            rec = json.loads(raw)
            items[rec["id"]] = rec
    return items


def _add(repo, cap):
    return _run(PRD_RUNNER, repo, cap, "spillover", "add", "--source", "ASK-6650",
                "--id", "sp-fp000001", "--severity", "major",
                "--desc", f"{TARGET}:1 reads the wrong ledger, so rows never reach Linear")


def test_spillover_add_stamps_the_named_file(repo, tmp_path):
    res = _add(repo, tmp_path / "cap.txt")
    assert res.returncode == 0, res.stderr
    assert _ledger(repo)["sp-fp000001"]["fingerprint"] == {
        TARGET: _git(repo, "rev-parse", f"HEAD:{TARGET}")}


def test_readd_of_an_open_row_keeps_the_first_map(repo, tmp_path):
    first = _git(repo, "rev-parse", f"HEAD:{TARGET}")
    assert _add(repo, tmp_path / "cap.txt").returncode == 0
    (repo / TARGET).write_text("X = 2  # fixed\n")
    assert _add(repo, tmp_path / "cap.txt").returncode == 0
    # A re-hash here would move "at filing" to after the fix.
    assert _ledger(repo)["sp-fp000001"]["fingerprint"] == {TARGET: first}


def test_deferred_finding_stamps_a_path_past_the_120_char_cut(repo, tmp_path):
    d = repo / ".prd-os" / "findings"
    d.mkdir(parents=True)
    body = ("x" * 150) + f" the defect is in {TARGET}:1"
    (d / f"{PRD_ID}-findings.jsonl").write_text(json.dumps({
        "id": "finding-1", "prd_id": PRD_ID, "source": "codex-review",
        "severity": "major", "disposition": "pending", "body": body,
        "created_at": "2026-12-08T00:00:00Z"}) + "\n")
    res = _run(FINDINGS_WRITER, repo, tmp_path / "cap.txt", "set-disposition",
               PRD_ID, "finding-1", "deferred", "--rationale", "next increment")
    assert res.returncode == 0, res.stderr
    rec = _ledger(repo)[f"defer-{PRD_ID}-finding-1"]
    assert TARGET not in rec["description"]           # truncated away
    assert rec["fingerprint"] == {TARGET: _git(repo, "rev-parse", f"HEAD:{TARGET}")}


def test_dsse_deferred_finding_stamps_full_body(repo):
    spec = importlib.util.spec_from_file_location("issue_findings_fp", DSSE_FINDINGS)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(DSSE_FINDINGS.parent))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(DSSE_FINDINGS.parent))
    # No filer is called: drop the copied checker so _link_spillover finds none.
    (repo / "q-system" / ".q-system" / "scripts" / "spillover-linear-check.py").unlink()
    mod._sync_spillover(repo, "ISS-1", {
        "id": "f-1", "disposition": "deferred", "severity": "major",
        "body": ("y" * 130) + f" see {TARGET}", "rationale": "later"})
    rec = _ledger(repo)["defer-ISS-1-f-1"]
    assert rec["fingerprint"] == {TARGET: _git(repo, "rev-parse", f"HEAD:{TARGET}")}


def test_linear_check_hands_the_row_map_to_the_filer(repo, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "slc_fp", repo / "q-system" / ".q-system" / "scripts" / "spillover-linear-check.py")
    slc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(slc)
    seen = {}

    def fake_run(cmd, **kw):
        seen["env"] = kw["env"]
        return subprocess.CompletedProcess(cmd, 0, "filed ASK-1 https://x", "")

    monkeypatch.setattr(slc.subprocess, "run", fake_run)
    monkeypatch.setenv("KIPI_ALERT_FILE_FINGERPRINT", '{"stale/from/parent.py": "0"}')
    slc._file_ticket({"id": "sp-1", "description": "d",
                      "fingerprint": {"a.py": "1" * 40}}, repo)
    assert json.loads(seen["env"]["KIPI_ALERT_FILE_FINGERPRINT"]) == {"a.py": "1" * 40}
    # A row with no map must not inherit a map from the parent's environment.
    slc._file_ticket({"id": "sp-2", "description": "d"}, repo)
    assert "KIPI_ALERT_FILE_FINGERPRINT" not in seen["env"]

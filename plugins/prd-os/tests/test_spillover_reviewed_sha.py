"""ASK-6627 (sp-81a728c5): a spillover row filed from a PR review records the head sha it was reviewed at.

Without it, a later reader judging whether the finding was real at filing had to
rebuild the PR head at the finding's time from gh; the ASK-6627 verdict run took
three rounds to get that right.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PRD_RUNNER = PLUGIN_ROOT / "scripts" / "prd_runner.py"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / ".prd-os").mkdir(parents=True)
    (r / ".git").mkdir()
    (r / ".prd-os" / "config.json").write_text(json.dumps({
        "config_schema_version": 1, "prds_dir": ".prd-os/prds", "issues_dir": ".prd-os/issues",
        "findings_dir": ".prd-os/findings", "state_dir": ".claude/state"}))
    return r


def _add(repo: Path, *extra: str) -> dict:
    p = subprocess.run(
        [sys.executable, str(PRD_RUNNER), "--repo-root", str(repo), "spillover", "add",
         "--source", "ASK-1", "--severity", "major", "--no-promote",
         "--desc", "PR #1 review, nonblocking major: x (a.sh:1)", *extra],
        capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    rows = [json.loads(line) for line in (repo / ".prd-os" / "spillover.jsonl").read_text().splitlines()]
    return rows[-1]


def test_a_reviewed_sha_is_recorded_on_the_row(repo):
    assert _add(repo, "--reviewed-sha", "8df829cbd88e6df00b2811784ed09910b6c31cc4")["reviewed_sha"] == \
        "8df829cbd88e6df00b2811784ed09910b6c31cc4"


def test_a_row_without_one_carries_no_key(repo):
    # negative control: the field is present only when a review supplied it
    assert "reviewed_sha" not in _add(repo)


def test_a_re_add_keeps_the_first_head(repo):
    first = _add(repo, "--reviewed-sha", "aaaa111")
    second = _add(repo, "--reviewed-sha", "bbbb222")
    third = _add(repo)
    assert first["id"] == second["id"] == third["id"]
    assert second["reviewed_sha"] == "aaaa111" and third["reviewed_sha"] == "aaaa111"


def test_a_resolved_row_re_added_takes_the_new_head(repo):
    _add(repo, "--reviewed-sha", "aaaa111")
    runner = [sys.executable, str(PRD_RUNNER), "--repo-root", str(repo), "spillover"]
    sid = json.loads((repo / ".prd-os" / "spillover.jsonl").read_text().splitlines()[-1])["id"]
    assert subprocess.run(runner + ["resolve", sid, "--void", "test: fixed"], capture_output=True).returncode == 0
    assert _add(repo, "--reviewed-sha", "cccc333")["reviewed_sha"] == "cccc333"

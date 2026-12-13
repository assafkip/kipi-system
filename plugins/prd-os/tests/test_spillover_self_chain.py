"""ASK-6966 (RULE-2026-12-13-SPILLCAP): a fix to the spillover tool never files a
spillover against the spillover tool.

The scar: ASK-6998 -> ASK-7005 -> ASK-7009 on 2026-12-13. Each ticket's change was to
the spillover tool, and each one filed a new spillover against that same tool, so the
ledger fed on itself. ASK-7005's fix landed in another repo (chief), which is why the
ledger signal exists next to the git one.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PRD_RUNNER = PLUGIN_ROOT / "scripts" / "prd_runner.py"

TOOL_FINDING = "prd_runner.py spillover resolve refuses a runtime receipt from another repo (prd_runner.py:2900)"
OTHER_FINDING = "linear-sync.py drops the owner label on a re-sync (linear-sync.py:1057)"


def _git(repo: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / ".prd-os").mkdir(parents=True)
    (r / ".prd-os" / "config.json").write_text(json.dumps({
        "config_schema_version": 1, "prds_dir": ".prd-os/prds", "issues_dir": ".prd-os/issues",
        "findings_dir": ".prd-os/findings", "state_dir": ".claude/state"}))
    tool = r / "plugins" / "prd-os" / "scripts"
    tool.mkdir(parents=True)
    (tool / "prd_runner.py").write_text("def cmd_spillover():\n    pass\n\ndef cmd_issue():\n    pass\n")
    (r / "other.py").write_text("x = 1\n")
    _git(r, "init", "-q", "-b", "main")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    return r


def _add(repo: Path, source: str, desc: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PRD_RUNNER), "--repo-root", str(repo), "spillover", "add",
         "--source", source, "--severity", "medium", "--no-promote", "--desc", desc],
        capture_output=True, text=True)


def _rows(repo: Path) -> list:
    p = repo / ".prd-os" / "spillover.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _commit_spillover_change(repo: Path, ticket: str) -> None:
    f = repo / "plugins" / "prd-os" / "scripts" / "prd_runner.py"
    f.write_text(f.read_text().replace("def cmd_spillover():\n    pass",
                                       "def cmd_spillover():\n    return 'spillover resolve'"))
    _git(repo, "commit", "-qam", f"spillover resolve takes a receipt ({ticket})")


def test_git_signal_refuses_the_self_chain(repo):
    _commit_spillover_change(repo, "ASK-7005")
    p = _add(repo, "ASK-7005", TOOL_FINDING)
    assert p.returncode == 2, p.stdout + p.stderr
    assert "self-chain" in p.stderr and "Fix it in the same PR, or void it with a reason" in p.stderr
    assert _rows(repo) == []


def test_ledger_signal_refuses_the_cross_repo_chain(repo):
    # ASK-7005's own change landed in chief: this repo's git has nothing, its ledger does.
    (repo / ".prd-os" / "spillover.jsonl").write_text(json.dumps({
        "id": "sp-ea60cdaa", "source": "ASK-6998", "severity": "medium", "status": "resolved",
        "description": "prd_runner.py spillover add/resolve append to .prd-os/spillover.jsonl uncommitted",
        "linear": {"identifier": "ASK-7005", "state": "filed"}}) + "\n")
    p = _add(repo, "ASK-7005", TOOL_FINDING)
    assert p.returncode == 2, p.stdout + p.stderr
    assert "sp-ea60cdaa" in p.stderr
    assert len(_rows(repo)) == 1


def test_a_normal_capture_still_files(repo):
    # Same source whose change IS to the tool, but the finding is elsewhere: files.
    _commit_spillover_change(repo, "ASK-7005")
    p = _add(repo, "ASK-7005", OTHER_FINDING)
    assert p.returncode == 0, p.stdout + p.stderr
    assert [r["description"] for r in _rows(repo)] == [OTHER_FINDING]


def test_a_tool_finding_from_an_unrelated_source_still_files(repo):
    # The source's change is not to the tool: a real finding against the tool files.
    (repo / "other.py").write_text("x = 2\n")
    _git(repo, "commit", "-qam", "unrelated (ASK-7100)")
    p = _add(repo, "ASK-7100", TOOL_FINDING)
    assert p.returncode == 0, p.stdout + p.stderr


def test_a_non_spillover_prd_runner_change_does_not_count(repo):
    # prd_runner.py also owns issues and gates; a change there is not the spillover tool.
    f = repo / "plugins" / "prd-os" / "scripts" / "prd_runner.py"
    # The changed line even says "spillover": the enclosing function decides (PR #1134 r1 minor 2).
    f.write_text(f.read_text().replace("def cmd_issue():\n    pass",
                                       "def cmd_issue():\n    return 'not the spillover tool'"))
    _git(repo, "commit", "-qam", "issue tweak (ASK-7101)")
    p = _add(repo, "ASK-7101", TOOL_FINDING)
    assert p.returncode == 0, p.stdout + p.stderr


def test_a_ticket_id_prefix_does_not_match(repo):
    # ASK-70050 is not ASK-7005.
    _commit_spillover_change(repo, "ASK-70050")
    p = _add(repo, "ASK-7005", TOOL_FINDING)
    assert p.returncode == 0, p.stdout + p.stderr


def test_a_spillover_change_deep_in_the_function_counts(repo):
    # Far from the def, so only the hunk header's function context names it.
    f = repo / "plugins" / "prd-os" / "scripts" / "prd_runner.py"
    body = "".join(f"    x{i} = {i}\n" for i in range(20))
    f.write_text("def cmd_spillover():\n" + body + "    return None\n\ndef cmd_issue():\n    pass\n")
    _git(repo, "commit", "-qam", "grow")
    f.write_text(f.read_text().replace("    return None\n", "    return 'resolved'\n"))
    _git(repo, "commit", "-qam", "resolve path (ASK-7102)")
    p = _add(repo, "ASK-7102", TOOL_FINDING)
    assert p.returncode == 2, p.stdout + p.stderr


def _grow_with(repo: Path, text: str) -> Path:
    f = repo / "plugins" / "prd-os" / "scripts" / "prd_runner.py"
    f.write_text(f.read_text() + text)
    _git(repo, "commit", "-qam", "grow")
    return f


def test_spillover_code_in_a_non_spillover_named_function_counts(repo):
    # PR #1134 round 2 major: _is_blocking_severity is tool code with no "spillover" in its name.
    f = _grow_with(repo, "\n" + "".join(f"Z{i} = {i}\n" for i in range(10)) +
                   "\ndef _is_blocking_severity(value):\n    return value in SPILLOVER_BLOCKING_SEVERITIES\n")
    f.write_text(f.read_text().replace("return value in", "return str(value).lower() in"))
    _git(repo, "commit", "-qam", "case-fold blocking (ASK-7200)")
    p = _add(repo, "ASK-7200", TOOL_FINDING)
    assert p.returncode == 2, p.stdout + p.stderr


def test_a_module_level_spillover_constant_counts(repo):
    f = _grow_with(repo, "\n" + "".join(f"Z{i} = {i}\n" for i in range(10)) +
                   'SPILLOVER_REFUSED_SEVERITIES = ("minor", "low")\n')
    f.write_text(f.read_text().replace('("minor", "low")', '("minor", "low", "nit")'))
    _git(repo, "commit", "-qam", "refuse nit (ASK-7201)")
    p = _add(repo, "ASK-7201", TOOL_FINDING)
    assert p.returncode == 2, p.stdout + p.stderr

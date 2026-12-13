"""ASK-6961: a gate registered in a worktree reaches main only through its merged PR.

The first fix (PR #1125) wrote a worktree's gate into main's registry at close.
Its review proved that wrong: main's `gates run` went RED on code that was not
on main yet, and for a branch that never merges the RED is permanent in an
append-only registry. The 02:15 nightly runs it with nobody watching.

What actually lost the gate: `_gates_path` already writes the worktree, and
ledger_fragments writes each gate as one file under `.prd-os/gates.d/`, but this
repo's `.gitignore` (`*.jsonl`) kept that file out of every commit, so it died
with the worktree. chief tracks `.prd-os/**/*.jsonl` and never lost one.

The test copies THIS repo's real `.gitignore` into a throwaway git repo, so the
red is the real file and a later edit that re-ignores gates.d fails here.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_ROOT.parents[1]
PRD_RUNNER = PLUGIN_ROOT / "scripts" / "prd_runner.py"
CONTENT_CHECK = REPO_ROOT / "q-system" / ".q-system" / "scripts" / "receipts-ledger-check.py"
CONFIG = {"config_schema_version": 1, "prds_dir": ".prd-os/prds",
          "issues_dir": ".prd-os/issues", "findings_dir": ".prd-os/findings",
          "state_dir": ".claude/state"}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@t.t", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
         "-C", str(cwd), *args],
        check=True, capture_output=True, text=True).stdout


def _module():
    spec = importlib.util.spec_from_file_location("prd_runner_6961", PRD_RUNNER)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(PRD_RUNNER.parent))
    spec.loader.exec_module(module)
    return module


def _cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PRD_RUNNER), "--repo-root", str(root), *args],
                          capture_output=True, text=True)


def _repo_with_worktree(tmp_path: Path):
    main = tmp_path / "main"
    (main / ".prd-os").mkdir(parents=True)
    (main / ".prd-os" / "config.json").write_text(json.dumps(CONFIG))
    shutil.copy(REPO_ROOT / ".gitignore", main / ".gitignore")
    _git(main, "init", "-q", "-b", "main")
    _git(main, "add", "-f", ".gitignore", ".prd-os/config.json")
    _git(main, "commit", "-qm", "seed")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "feature", str(wt))
    return main, wt


def test_a_worktree_gate_reaches_main_only_through_its_merged_branch(tmp_path):
    main, wt = _repo_with_worktree(tmp_path)
    module = _module()
    # The gate checks a file the branch adds: on main before merge it would FAIL,
    # which is exactly the RED the PR #1125 review reproduced.
    (wt / "feature.py").write_text("x = 1\n")
    # A spec with a title, so the row carries `protects` as every real close does.
    # PR #1131 round 1: the content check refused that key, and this test never
    # ran the check, so the real producer's row was never put through it.
    (wt / ".prd-os" / "issues").mkdir(parents=True)
    (wt / ".prd-os" / "issues" / "issue-wt.md").write_text(
        "---\nid: issue-wt\ntitle: A worktree gate reaches main at merge\n---\n")
    gate = module.gate_register(module.load_config(wt), prd_id="prd-x", issue_id="issue-wt",
                                command="test -f feature.py", lifecycle="regression")
    gate_id = gate["gate_id"]

    # RED before the .gitignore line: the fragment is ignored, so a plain add
    # (no -f, the way a closer commits) leaves it behind and it dies with the tree.
    _git(wt, "add", "-A")
    staged = _git(wt, "diff", "--cached", "--name-only").split()
    frags = [p for p in staged if p.startswith(".prd-os/gates.d/")]
    assert frags, f"the gate fragment is not committable; staged only {staged}"
    # The public-repo content gate runs at commit; the real row must pass it.
    row = json.loads((wt / frags[0]).read_text())
    assert row.get("protects") == "A worktree gate reaches main at merge", row
    check = subprocess.run([sys.executable, str(CONTENT_CHECK)], cwd=wt,
                           capture_output=True, text=True)
    assert check.returncode == 0, check.stderr
    _git(wt, "commit", "-qm", "feature with its gate")

    # Unmerged: main cannot see the gate, and main's gates run stays green.
    assert gate_id not in _cli(main, "gates", "list").stdout
    unmerged = _cli(main, "gates", "run")
    assert unmerged.returncode == 0, unmerged.stdout + unmerged.stderr

    # Merged: the PR delivered both the code and its gate, and the gate passes.
    _git(main, "merge", "-q", "--no-ff", "-m", "merge feature", "feature")
    assert gate_id in _cli(main, "gates", "list").stdout
    merged = _cli(main, "gates", "run")
    assert merged.returncode == 0, merged.stdout + merged.stderr


def test_control_main_registry_rows_are_still_read(tmp_path):
    """Negative control: the legacy untracked gates.jsonl in main's checkout (112
    rows live today) is still folded in beside committed fragments."""
    main, _wt = _repo_with_worktree(tmp_path)
    (main / ".prd-os" / "gates.jsonl").write_text(json.dumps({
        "gate_id": "legacy-1", "prd_id": "p", "issue_id": "legacy",
        "command": "true", "registered_at": "2026-01-01T00:00:00Z"}) + "\n")
    assert "legacy-1" in _cli(main, "gates", "list").stdout

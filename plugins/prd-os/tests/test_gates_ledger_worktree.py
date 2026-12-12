"""ASK-6961: a gate registered in a linked worktree reaches main's `gates list`.

Resolved from the worktree root, the gate landed in the worktree's untracked
`.prd-os/gates.jsonl` and died with it (measured 2026-09-12: worktree 17 rows,
main 125). The registry now resolves through --git-common-dir, like the
spillover ledger, unless git tracks it, as chief does, in which case the PR is
how a worktree's gate reaches main and it must stay in the worktree.

Everything runs in a real throwaway git repo under tmp_path.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PRD_RUNNER = PLUGIN_ROOT / "scripts" / "prd_runner.py"
CONFIG = {"config_schema_version": 1, "prds_dir": ".prd-os/prds",
          "issues_dir": ".prd-os/issues", "findings_dir": ".prd-os/findings",
          "state_dir": ".claude/state"}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t.t", "-c", "user.name=t",
                    "-c", "commit.gpgsign=false", "-C", str(cwd), *args],
                   check=True, capture_output=True, text=True)


def _module():
    spec = importlib.util.spec_from_file_location("prd_runner_6961", PRD_RUNNER)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(PRD_RUNNER.parent))
    spec.loader.exec_module(module)
    return module


def _rows(module, root: Path) -> list[dict]:
    import ledger_fragments
    path = root / ".prd-os" / "gates.jsonl"
    return [json.loads(t) for _s, _n, t in ledger_fragments.iter_lines(path) if t.strip()]


def _repo_with_worktree(tmp_path: Path, *, track_gates: bool):
    main = tmp_path / "main"
    (main / ".prd-os").mkdir(parents=True)
    (main / ".prd-os" / "config.json").write_text(json.dumps(CONFIG))
    if track_gates:
        (main / ".prd-os" / "gates.jsonl").write_text("")
    else:
        (main / ".gitignore").write_text("*.jsonl\n.prd-os/gates.d/\n")
    _git(main, "init", "-q", "-b", "main")
    _git(main, "add", "-A")
    _git(main, "commit", "-qm", "seed")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "feature", str(wt))
    return main, wt


def _register(module, root: Path, issue: str) -> str:
    out = module.gate_register(module.load_config(root), prd_id="prd-x",
                               issue_id=issue, command="true", lifecycle="regression")
    return out["gate_id"]


def test_a_gate_registered_in_a_worktree_reaches_mains_gates_list(tmp_path):
    main, wt = _repo_with_worktree(tmp_path, track_gates=False)
    module = _module()
    gate_id = _register(module, wt, "issue-wt")
    listed = subprocess.run([sys.executable, str(PRD_RUNNER), "--repo-root", str(main),
                             "gates", "list"], capture_output=True, text=True)
    assert listed.returncode == 0, listed.stderr
    assert gate_id in listed.stdout, "main's gates list cannot see the worktree's gate"
    assert [r["gate_id"] for r in _rows(module, wt)] == [], "the gate stayed in the worktree"


def test_control_a_gate_already_in_mains_ledger_is_still_read(tmp_path):
    main, _wt = _repo_with_worktree(tmp_path, track_gates=False)
    module = _module()
    gate_id = _register(module, main, "issue-main")
    assert [r["gate_id"] for r in _rows(module, main)] == [gate_id]


def test_a_tracked_registry_stays_in_the_worktree_for_the_pr_to_carry(tmp_path):
    main, wt = _repo_with_worktree(tmp_path, track_gates=True)
    module = _module()
    gate_id = _register(module, wt, "issue-tracked")
    assert [r["gate_id"] for r in _rows(module, wt)] == [gate_id]
    assert _rows(module, main) == [], "a tracked registry was written into main's checkout"

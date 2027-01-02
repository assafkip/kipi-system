"""com.kipi.fleet-health runs from its own pinned tree (ASK-7779).

The scar. fleet-health ran from the shared checkout ~/projects/kipi-system. On
2026-12-21 PR #1331 (ASK-7791, the job-effect-red detector) merged, but the shared
checkout sat 2 commits behind: checkout-follow refused to move it because a human's
CLAUDE.md edit was uncommitted. So the 08:15 run loaded the old detector list. Every
other detector job already ran through kipi-job-pinned.sh, which advances its own tree.

What held fleet-health back (job-checkouts.json, ASK-7062 step 5): its plist-drift
detector renders and heals through install-plist.sh, which roots __KIPI_REPO__ at its
own location, so from a worktree every job would read as drifted. The fix keeps the
code pinned and points the local state (the drift render and heal, the untracked
ledgers, the registry rows) at the primary checkout, named by the KIPI_SKELETON that
kipi-job-pinned.sh exports under KIPI_JOB_READS_PRIMARY. The new-setup-check seam.
"""
from __future__ import annotations

import importlib.util
import json
import os
import plistlib
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "q-system" / ".q-system" / "scripts"
TABLE = REPO / "q-system" / ".q-system" / "job-checkouts.json"
LABEL = "com.kipi.fleet-health"
HEALTH = SCRIPTS / "fleet-health-daily.py"


def _template_env() -> dict:
    text = re.sub(r"<!--.*?-->", "", (SCRIPTS / f"{LABEL}.plist").read_text(), flags=re.S)
    return plistlib.loads(text.encode()).get("EnvironmentVariables") or {}


def _git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "init.defaultBranch=main", *args],
                          cwd=str(cwd), check=True, capture_output=True, text=True)


def _primary_with_worktree(tmp_path: Path, name: str) -> tuple[Path, Path]:
    primary = tmp_path / name
    primary.mkdir()
    _git("init", "-q", cwd=primary)
    (primary / "f").write_text("x")
    _git("add", "f", cwd=primary)
    _git("commit", "-qm", "init", cwd=primary)
    wt = tmp_path / f"{name}-wt"
    _git("worktree", "add", "-q", "--detach", str(wt), cwd=primary)
    return primary.resolve(), wt.resolve()


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fleet_health_is_pinned_and_reads_the_primary():
    t = json.loads(TABLE.read_text())
    assert LABEL in t["pinned"]
    assert LABEL not in t["shared_exceptions"]
    assert _template_env().get("KIPI_JOB_READS_PRIMARY") == "1"


def test_the_render_runs_through_the_wrapper_from_its_own_tree(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    out = tmp_path / "out.plist"
    p = subprocess.run(["bash", str(SCRIPTS / "install-plist.sh"), LABEL, "--render-only", str(out)],
                       env=dict(os.environ, HOME=str(home)), capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    args = plistlib.loads(out.read_bytes())["ProgramArguments"]
    tree = home / ".local/state/kipi/jobs" / LABEL / "kipi-system"
    assert args[:2] == ["/bin/bash", f"{tree}/q-system/.q-system/scripts/kipi-job-pinned.sh"]
    assert f"{tree}/q-system/.q-system/scripts/fleet-health-daily.py" in args
    assert str(REPO) not in out.read_text()


def test_state_root_takes_only_this_repos_primary(tmp_path):
    fh = _load(HEALTH, "fh_state_root")
    primary, wt = _primary_with_worktree(tmp_path, "skel")
    other, _ = _primary_with_worktree(tmp_path, "other")
    assert fh._state_root(wt, str(primary)) == primary
    assert fh._state_root(wt, None) == wt
    assert fh._state_root(wt, str(other)) == wt      # another repo's primary is ignored
    assert fh._state_root(wt, str(wt)) == wt         # a worktree is never a primary


def test_a_pinned_copy_renders_and_heals_against_the_primary(tmp_path, monkeypatch):
    primary, wt = _primary_with_worktree(tmp_path, "skel")
    copy = wt / "q-system" / ".q-system" / "scripts" / "fleet-health-daily.py"
    copy.parent.mkdir(parents=True)
    shutil.copy(HEALTH, copy)
    for var in ("KIPI_LINEAR_LEDGER", "LINEAR_BYPASS_LEDGER", "KIPI_INSTANCE_REGISTRY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("KIPI_SKELETON", str(primary))
    fh = _load(copy, "fh_pinned")
    try:
        assert fh.REPO_ROOT.resolve() == wt
        assert fh.STATE_ROOT == primary
        assert fh.PLIST_INSTALLER == primary / "q-system/.q-system/scripts/install-plist.sh"
        assert os.environ["KIPI_LINEAR_LEDGER"] == str(primary / "q-system/output/linear-ledger.jsonl")
        assert os.environ["LINEAR_BYPASS_LEDGER"] == str(primary / "q-system/output/linear-bypass.jsonl")
        monkeypatch.setattr(fh, "HEAL_APPLY", False)
        monkeypatch.setattr(fh, "plist_drift_findings", lambda: [])
        monkeypatch.setattr(fh, "clamped_job_findings", lambda: [])   # reads the real job folder
        assert fh.detect_plist_drift(None) == []        # not render-root-is-a-worktree
    finally:
        os.environ.pop("KIPI_LINEAR_LEDGER", None)
        os.environ.pop("LINEAR_BYPASS_LEDGER", None)


def test_without_the_primary_a_worktree_run_stays_unknown(tmp_path, monkeypatch):
    _primary, wt = _primary_with_worktree(tmp_path, "skel")
    copy = wt / "q-system" / ".q-system" / "scripts" / "fleet-health-daily.py"
    copy.parent.mkdir(parents=True)
    shutil.copy(HEALTH, copy)
    monkeypatch.delenv("KIPI_SKELETON", raising=False)
    fh = _load(copy, "fh_unpinned")
    assert fh.STATE_ROOT == fh.REPO_ROOT
    assert [f["subject"] for f in fh.detect_plist_drift(None)] == ["render-root-is-a-worktree"]

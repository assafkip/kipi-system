#!/usr/bin/env python3
"""ASK-7106 follow-up. lessons-daily.sh runs fleet-unblock.py before the fan-out.

Measured 2026-12-15: the 08:03 run's updater skipped all 9 consulting instances
because one updater-written file sat uncommitted ("blocked by updater exhaust").
fleet-unblock.py clears exactly that class, but no job called it, so one stuck
file stopped the whole fleet sync every day.

Every fixture is in tmp_path: a skeleton repo carrying copies of the real
fleet-unblock.py and fleet-reach-audit.py, two instance repos, and a stub updater
that syncs an instance only when its git tree is clean (the real preflight's
rule). The job opts in with KIPI_UNBLOCK_SKELETON; without it a stubbed fan-out
never reads the live registry, and the last test pins that.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
JOB = SCRIPTS / "lessons-daily.sh"
ROOT = HERE.parents[2]
SUMMARY = json.dumps({"published": ["a-lesson"], "held": []})
EXHAUST = "plugins/prd-os/runner.py"


def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert r.returncode == 0, f"git {args}: {r.stderr}"
    return r.stdout.strip()


def _repo(path):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    for k, v in (("user.email", "t@t.t"), ("user.name", "t"), ("commit.gpgsign", "false")):
        _git(path, "config", k, v)
    return path


def _write(repo, rel, text):
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def _dirty(repo):
    return bool(_git(repo, "status", "--porcelain"))


def _world(tmp_path):
    """Skeleton + one instance blocked by updater exhaust + one by a founder edit."""
    skel = _repo(tmp_path / "skel")
    shutil.copy(ROOT / "fleet-reach-audit.py", skel / "fleet-reach-audit.py")
    shutil.copy(ROOT / "fleet-unblock.py", skel / "fleet-unblock.py")
    _write(skel, "kipi-update.sh", "#!/bin/bash\nINSTANCE_OWNED_SUBTREES=(\n  my-project\n  output\n)\n"
                                   "SYSTEM_NEVER_COMMIT=(\n)\n")
    # A blob the skeleton once shipped at this path, then moved past: attributable.
    _write(skel, EXHAUST, "v1\n")
    _git(skel, "add", "-A"); _git(skel, "commit", "-qm", "ships")
    _write(skel, EXHAUST, "v2\n")
    _git(skel, "add", "-A"); _git(skel, "commit", "-qm", "bumps")
    insts = {}
    for name, dirty_bytes in (("inst-exhaust", "v1\n"), ("inst-founder", "founder was here\n")):
        inst = _repo(tmp_path / name)
        _write(inst, EXHAUST, "old\n")
        _git(inst, "add", "-A"); _git(inst, "commit", "-qm", "base")
        _write(inst, EXHAUST, dirty_bytes)
        insts[name] = inst
    _write(skel, "instance-registry.json", json.dumps({"instances": [
        {"name": n, "path": str(p), "subtree_prefix": "q-system"} for n, p in insts.items()]}))
    _git(skel, "add", "-A"); _git(skel, "commit", "-qm", "registry")
    return skel, insts


def _stub_updater(tmp_path, skel, insts):
    """Syncs an instance only if its tree is clean; the real preflight's rule."""
    out = tmp_path / "synced.txt"
    script = tmp_path / "stub-updater.sh"
    lines = ["#!/bin/bash"]
    for n, p in insts.items():
        lines.append(f"[ -z \"$(git -C '{p}' status --porcelain)\" ] && echo {n} >> '{out}'")
    lines.append("exit 0")
    script.write_text("\n".join(lines) + "\n")
    return script, out


def _run(tmp_path, stub, **extra):
    env = dict(os.environ,
               KIPI_CLAUDE_BIN="/usr/bin/true",
               KIPI_DISTILL_CMD=f"printf '%s' '{SUMMARY}'",
               KIPI_PERSIST_CMD="true",
               KIPI_PROPAGATE_CMD=f"bash '{stub}'",
               KIPI_NOTIFY_CMD=f"echo \"$1\" >> '{tmp_path / 'notify.log'}'",
               KIPI_LESSONS_LOG=str(tmp_path / "lessons-daily.log"),
               KIPI_STREAK_FILE=str(tmp_path / "streak.json"),
               KIPI_ESCALATIONS_FILE=str(tmp_path / "escalations.jsonl"))
    env.pop("KIPI_FLEET_SWEEP_HISTORY", None)
    env.update(extra)
    r = subprocess.run(["/bin/bash", str(JOB)], capture_output=True, text=True, env=env)
    return r, (tmp_path / "lessons-daily.log").read_text()


def test_exhaust_blocked_instance_is_unblocked_and_synced_in_one_run(tmp_path):
    skel, insts = _world(tmp_path)
    stub, synced = _stub_updater(tmp_path, skel, insts)
    assert _dirty(insts["inst-exhaust"]), "precondition: blocked before the run"
    r, log = _run(tmp_path, stub, KIPI_UNBLOCK_SKELETON=str(skel))
    assert r.returncode == 0, r.stderr + log
    assert not _dirty(insts["inst-exhaust"]), "exhaust was not committed\n" + log
    assert "fleet-unblock rc=0" in log, log
    assert synced.read_text().split() == ["inst-exhaust"], \
        "the unblocked instance syncs in the same run\n" + log


def test_a_non_exhaust_dirty_file_is_still_refused(tmp_path):
    """NEGATIVE: bytes the skeleton never shipped stay dirty and unsynced."""
    skel, insts = _world(tmp_path)
    stub, synced = _stub_updater(tmp_path, skel, insts)
    _run(tmp_path, stub, KIPI_UNBLOCK_SKELETON=str(skel))
    assert _dirty(insts["inst-founder"]), "a founder edit was cleared"
    assert (insts["inst-founder"] / EXHAUST).read_text() == "founder was here\n"
    assert not synced.exists() or "inst-founder" not in synced.read_text().split()


def test_an_absent_fleet_unblock_is_skipped_and_the_fanout_still_runs(tmp_path):
    skel, insts = _world(tmp_path)
    (skel / "fleet-unblock.py").unlink()
    stub, synced = _stub_updater(tmp_path, skel, insts)
    r, log = _run(tmp_path, stub, KIPI_UNBLOCK_SKELETON=str(skel))
    assert r.returncode == 0, r.stderr + log
    assert "fleet-unblock skipped" in log
    assert _dirty(insts["inst-exhaust"]), "nothing may be committed without the script"
    assert not synced.exists()


def test_a_stubbed_fanout_without_the_opt_in_never_reads_the_live_registry(tmp_path):
    """The seam that keeps every other lessons-daily suite off live instances."""
    skel, insts = _world(tmp_path)
    stub, synced = _stub_updater(tmp_path, skel, insts)
    _, log = _run(tmp_path, stub)
    assert "fleet-unblock" not in log, log
    assert _dirty(insts["inst-exhaust"])

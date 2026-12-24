#!/usr/bin/env python3
"""deployed_copies.py: keep a launchd job's deployed script copy equal to origin/main (ASK-7790).

THE SCAR, 2026-12-21. com.kipi.disk-janitor and com.kipi.disk-janitor-floor run
~/.config/kipi/disk_janitor.py, a copy that only install-disk-janitor.sh writes.
PR #1351 and PR #1354 merged janitor changes that day and neither ran until an
agent ran the installer by hand. Its .src marker pointed at a throwaway worktree.
On a disk that is a standing problem, a janitor running old code is silent.

WHY THE COPY STAYS (and is not a pinned checkout): see deployed-copies.json.
In short, the janitor must work on a full disk, and a rename-installed copy
survives ENOSPC where a `git checkout` advance can stop half-written.

  --refresh  run by worktree-reaper.py at the start of each --apply run, from the
             reaper's pinned tree, which kipi-job-pinned.sh has just advanced. It
             runs the copy's installer when the copy differs from this tree's
             source. It refuses when this tree is not AT origin/main: an advance
             that was refused leaves an old tree, and installing from it would
             roll the copy back.
  --check    run by launchd-health-check.py. Red (exit 1, one line per copy) when a
             copy differs from origin/main's bytes and origin/main's last change to
             the source is older than the copy's stale_after_s. Stateless, so it
             still goes red when the carrier itself is dead.

Runs under /usr/bin/python3 (3.9): no 3.10+ syntax.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = "q-system/.q-system/deployed-copies.json"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=60)


def _sha(data: bytes | None) -> str:
    return hashlib.sha256(data).hexdigest() if data is not None else "missing"


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def load_manifest(root: Path) -> dict:
    return json.loads((root / MANIFEST).read_text())


def load(root: Path) -> list[dict]:
    return load_manifest(root)["copies"]


def refresh(root: Path, home: Path, dry: bool = False) -> int:
    # Only the carrier's own pinned tree deploys. A test or an agent calling the
    # reaper's main() from a worktree must never overwrite the live copy (the
    # existing reaper tests call main(["--apply"]) under the real HOME).
    carrier = home / ".local/state/kipi/jobs" / load_manifest(root)["carrier"]
    if not str(root.resolve()).startswith(str(carrier.resolve()) + os.sep):
        print(f"deployed-copies: {root} is not the carrier's pinned tree under {carrier}; not refreshing")
        return 0
    head = _git(root, "rev-parse", "HEAD").stdout.decode().strip()
    main = _git(root, "rev-parse", "origin/main").stdout.decode().strip()
    if not head or head != main:
        print(f"deployed-copies: {root} is at {head[:9] or '?'}, origin/main is "
              f"{main[:9] or '?'}; not refreshing, it would deploy old code")
        return 0
    rc = 0
    for c in load(root):
        src, dst = root / c["src"], home / c["dst"]
        old, new = _sha(_read(dst)), _sha(_read(src))
        if old == new:
            print(f"deployed-copies: {c['name']} current {new[:12]} @ {head[:9]}")
            continue
        if dry:
            print(f"deployed-copies: [dry] would refresh {c['name']} {old[:12]} -> {new[:12]}")
            continue
        env = dict(os.environ, **{c["dst_env"]: str(dst)})
        try:
            r = subprocess.run(["/bin/bash", str(root / c["installer"])], env=env,
                               capture_output=True, text=True, timeout=120)
            tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-1:] or [""]
        except (OSError, subprocess.TimeoutExpired) as e:
            tail = [repr(e)]
        got = _sha(_read(dst))
        if got == new:
            print(f"deployed-copies: refreshed {c['name']} {old[:12]} -> {new[:12]} "
                  f"from {root} @ {head[:9]}")
        else:
            rc = 1
            print(f"deployed-copies: refresh FAILED for {c['name']}: copy is {got[:12]}, "
                  f"source is {new[:12]}; installer said: {tail[0][:200]}")
    return rc


def stale(root: Path, home: Path, agents: Path, now: float | None = None) -> list[tuple]:
    """(label, "stale_copy", detail) for each copy still off origin/main past its window.

    Only copies whose job is installed here (a plist in `agents`) are checked: on
    CI or a machine without the job, a missing copy is not a stale one.
    """
    now = time.time() if now is None else now
    out = []
    for c in load(root):
        labels = c["labels"] or [load_manifest(root)["carrier"]]
        label = labels[0]
        if not any((agents / f"{lb}.plist").exists() for lb in labels):
            continue
        shown = _git(root, "show", f"origin/main:{c['src']}")
        if shown.returncode != 0:
            out.append((label, "stale_copy", f"cannot read origin/main:{c['src']}, so the copy is unchecked"))
            continue
        have, want = _sha(_read(home / c["dst"])), _sha(shown.stdout)
        if have == want:
            continue
        ct = _git(root, "log", "-1", "--format=%ct", "origin/main", "--", c["src"]).stdout.decode().strip()
        age = now - int(ct) if ct.isdigit() else float("inf")
        if age > c["stale_after_s"]:
            out.append((label, "stale_copy",
                        f"~/{c['dst']} is {have[:12]}, origin/main is {want[:12]} for "
                        f"{int(age // 60)} min (window {c['stale_after_s'] // 60} min); "
                        f"the refresh in worktree-reaper.py did not land it"))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--refresh", action="store_true")
    g.add_argument("--check", action="store_true")
    ap.add_argument("--dry", action="store_true", help="with --refresh: report, install nothing")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--home", default=str(Path.home()))
    a = ap.parse_args(argv)
    root, home = Path(a.root), Path(a.home)
    if a.refresh:
        return refresh(root, home, a.dry)
    problems = stale(root, home, home / "Library" / "LaunchAgents")
    for label, _, detail in problems:
        print(f"STALE_COPY: {label} -- {detail}")
    if not problems:
        print("deployed-copies: every copy matches origin/main or is inside its window")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

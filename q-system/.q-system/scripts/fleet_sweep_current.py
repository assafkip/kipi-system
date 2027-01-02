#!/usr/bin/env python3
"""Is the whole fleet already synced to the current origin/main SHA? (ASK-6862)

Caller: lessons-daily.sh, right before the kipi-update.sh fan-out. Exit 0 means
"current, skip the fan-out"; exit 1 means "run it". One stdout line says why,
either way, and lessons-daily logs it.

WHY THIS EXISTS. Measured 2026-12-11: a lessons-daily rerun at 08:24 PT, after
the 08:00 run had synced all 14 instances to one SHA, printed "OK (already up to
date)" per instance and still took about 60 minutes.

THE SIGNAL IS THE UPDATER'S OWN LEDGER, not a new tracker. kipi-update.sh appends
one row per run to fleet-sweep-history.jsonl (record_sweep_history, ASK-776).
There is no per-instance SHA stamp anywhere: an instance's sync commit names a
date, not a SHA. A full real run with no failure, no skip and no red gate at SHA
X proves every instance in the row's `population` received X. That is not always
the fleet: the registry carries machine-local rows no SHA names, and a run whose
primary registry was unreadable covered main's rows only (ASK-7953). So the
caller passes --registry, and a row that did not cover all of it is not current.

Every unknown reads as NOT current, so the failure direction is the old
behaviour (the fan-out runs), never a skipped sync:
  - origin unreachable, or HEAD != origin's main (the updater would refuse
    anyway, and its refusal is the alert path);
  - no ledger, unreadable rows, no full real row;
  - a row older than --max-age-hours. Default 20: the daily 08:00 run is always
    a full sweep, so an instance edited by hand is still repaired once a day.
    Only a same-day rerun skips;
  - a row with no gate_failed field. A red capability gate makes the updater
    exit 1 with failed=0 (GATE_FAIL is not an instance failure), so rows
    written before that field existed cannot prove a green fleet;
  - a row whose `outcome` is not 0, or that has none.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def git_out(repo: str, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def origin_main_sha(repo: str) -> str | None:
    # ls-remote, not the local origin/main ref: a failed fetch leaves that ref
    # stale, and a stale ref equal to HEAD would read as "current".
    out = git_out(repo, "ls-remote", "origin", "refs/heads/main")
    parts = (out or "").split()
    return parts[0] if parts else None


def newest_full_real_row(history: Path) -> tuple[dict | None, str]:
    try:
        lines = history.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return None, f"sweep ledger unreadable ({exc.__class__.__name__}: {history})"
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            return None, f"sweep ledger has an unparseable row: {history}"
        if isinstance(row, dict) and row.get("mode") == "real" and row.get("only") == "":
            return row, ""
    return None, f"no full real sweep in {history}"


def row_age_hours(row: dict) -> float | None:
    try:
        ts = datetime.strptime(str(row.get("ts")), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - ts.replace(tzinfo=timezone.utc)).total_seconds() / 3600


def row_problem(row: dict, sha: str, max_age: float) -> str:
    if row.get("skeleton_sha") != sha:
        return f"last full sweep shipped {str(row.get('skeleton_sha'))[:10]}, origin/main is {sha[:10]}"
    if row.get("failed") != 0 or row.get("skipped") != 0:
        return (f"last full sweep at {sha[:10]} had failed={row.get('failed')} "
                f"skipped={row.get('skipped')} {row.get('failed_names') or ''}").rstrip()
    if row.get("gate_failed") != []:
        return f"last full sweep at {sha[:10]} has gate_failed={row.get('gate_failed')!r}"
    # The updater's own verdict on who was reached. A row without it is from before the field
    # and cannot prove a whole run: a half run wrote failed=0 and skipped=0 too.
    if row.get("outcome") != 0:
        return f"last full sweep at {sha[:10]} does not say it reached everyone (outcome={row.get('outcome')})"
    age = row_age_hours(row)
    if age is None or age < 0 or age > max_age:
        return f"last full sweep at {sha[:10]} is not within {max_age:g}h (ts {row.get('ts')})"
    return ""


def missed(row: dict, registry: Path) -> str:
    """Why this row does not prove the registry's whole fleet, or ""."""
    try:
        names = {i["name"] for i in json.loads(registry.read_text(encoding="utf-8"))["instances"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"registry unreadable ({exc.__class__.__name__}: {registry})"
    left = sorted(names - set(row.get("population") or []))
    return f"last full sweep did not cover {', '.join(left)}" if left else ""


def verdict(repo: str, history: Path, max_age: float, registry: Path | None = None) -> tuple[bool, str]:
    sha = origin_main_sha(repo)
    if not sha:
        return False, "origin main SHA unknown (no origin, or ls-remote failed)"
    head = git_out(repo, "rev-parse", "HEAD")
    if head != sha:
        return False, f"skeleton HEAD {str(head)[:10]} is not origin/main {sha[:10]}"
    row, why = newest_full_real_row(history)
    if row is None:
        return False, why
    problem = row_problem(row, sha, max_age) or (missed(row, registry) if registry else "")
    if problem:
        return False, problem
    return True, (f"every instance synced to origin/main {sha[:10]} by the full sweep "
                  f"at {row.get('ts')} ({row.get('updated')} updated, 0 failed, 0 skipped, gates green)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="the skeleton checkout kipi-update.sh ships from")
    ap.add_argument("--history", required=True, type=Path, help="fleet-sweep-history.jsonl")
    ap.add_argument("--max-age-hours", type=float, default=20.0)
    ap.add_argument("--registry", type=Path, help="the fleet the row must have covered")
    args = ap.parse_args()
    current, why = verdict(args.repo, args.history, args.max_age_hours, args.registry)
    print(why)
    return 0 if current else 1


if __name__ == "__main__":
    sys.exit(main())

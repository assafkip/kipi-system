#!/usr/bin/env python3
"""Is this PR approved at its current head and only waiting on GitHub? (ASK-3866)

THE ONE ANSWER for cap-ladder.py, pr-owner.py and stall-sweep.py. Each of them
closes pull requests, and on 2026-12-21 two approved PRs whose only gap was CI
were closed while Skeleton Validation ran (#1346 at 18:51, #1304 at 19:25).
Neither closer looked at the verdict record. Three closers with three private
copies of "approved" is how one of them misses it, so they all ask here.

A PR waits on GitHub when all of these hold:
  - pr-review-agent.sh recorded a usable APPROVE (or APPROVE WITH NITS) for the
    PR's CURRENT head sha (the verdict record; a status can be stale or capped),
  - GitHub does not call it CONFLICTING and it is not a draft,
  - its CI is pending or green.
Anything else (head moved, conflict, CI red, no CI at all) is not waiting: the
closer keeps its own exit for that state, so nothing is kept forever by this.

Stdlib plus ci-redrive.py's slot rule; no I/O but the one verdict file read. Never a write.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

APPROVES = ("APPROVE", "APPROVE WITH NITS")
GREEN_RUN = {"SUCCESS", "NEUTRAL", "SKIPPED"}
RUNNING = {"PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED"}


_SLOT = []


def is_reviewer_slot(name: str) -> bool:
    # IMPORTED, NOT COPIED (pr-owner.py ci_redrive, PR #659 round 1): which contexts are an
    # engine's verdict slot is ci-redrive.py's rule. A hardcoded copy read a third engine's
    # slot as red CI. Loaded from beside this file, so a test's temp tree carries both.
    if not _SLOT:
        spec = importlib.util.spec_from_file_location("ci_redrive_for_approved_waits",
                                                      str(Path(__file__).resolve().parent / "ci-redrive.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SLOT.append(mod.is_reviewer_slot)
    return _SLOT[0](name)


def approved_at(rec: dict, head: str) -> bool:
    """A usable APPROVE recorded for exactly this head sha."""
    rec = rec if isinstance(rec, dict) else {}
    return bool(head) and rec.get("verdict") in APPROVES and rec.get("head_sha") == head


def record(reviews: Path | str | None, slug: str, pr_number) -> dict:
    """The verdict record pr-review-agent.sh wrote for one PR, or {} (unusable counts as none)."""
    if not reviews:
        return {}
    p = Path(reviews) / f"{slug.replace('/', '_')}__pr-{pr_number}.verdict.json"
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and d.get("usable") is True else {}


def ci_word(rollup) -> str:
    """"green" | "pending" | "red" | "none" for a statusCheckRollup. Reviewer slots skipped."""
    red = running = seen = 0
    for c in rollup or []:
        if is_reviewer_slot(c.get("name") or c.get("context") or ""):
            continue
        seen += 1
        if c.get("__typename") == "CheckRun" or "conclusion" in c:
            if (c.get("status") or "COMPLETED") != "COMPLETED":
                running += 1
            elif (c.get("conclusion") or "") not in GREEN_RUN:
                red += 1
        else:
            st = (c.get("state") or "").upper()
            if st in RUNNING:
                running += 1
            elif st != "SUCCESS":
                red += 1
    if red:
        return "red"
    if running:
        return "pending"
    return "green" if seen else "none"


def waits_on(rec: dict, head: str, mergeable: str, ci: str, draft: bool = False) -> str:
    """The one line naming what an approved PR waits on, or "" when it is not waiting.

    `ci` is a ci_word() answer ("running" is read as "pending"). `mergeable` is GitHub's
    MERGEABLE / CONFLICTING / UNKNOWN: only CONFLICTING is a conflict, because UNKNOWN is
    GitHub not having computed it yet, and a close on a guess is the defect itself.
    """
    if not approved_at(rec, head):
        return ""
    if (mergeable or "").upper() == "CONFLICTING" or draft:
        return ""
    ci = "pending" if ci == "running" else ci
    if ci not in ("pending", "green"):
        return ""
    what = "CI to finish" if ci == "pending" else "GitHub to merge it (CI green)"
    return f"approved at its head {head[:8]} ({rec['verdict']}), no conflict, waiting on {what}"

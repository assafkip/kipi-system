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

Stdlib plus ci-redrive.py's slot rule; the approval-head command reads one JSON file. Never a write.
"""
from __future__ import annotations

import importlib.util
import json
import sys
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
        _SLOT.append(mod)
    return _SLOT[0].is_reviewer_slot(name)


def is_not_ci(name: str) -> bool:
    if not _SLOT:
        is_reviewer_slot(name)
    return _SLOT[0].is_not_ci(name)


def approval_head(rec: dict) -> str:
    """The head this verdict stands on: the commit a model read, or the one its approval was carried to.

    ASK-3829: PR 1839 used four review rounds because each reader compared head_sha by itself after an
    order close moved the head. pr-verdict-lib.sh approved_head_from_record asks this for the shell.
    """
    rec = rec if isinstance(rec, dict) else {}
    head = rec.get("head_sha") or ""
    if head and rec.get("verdict") in APPROVES and rec.get("carried_head_of") == head:
        return rec.get("carried_head") or head
    return head


def approved_at(rec: dict, head: str) -> bool:
    """A usable APPROVE recorded for exactly this head sha."""
    rec = rec if isinstance(rec, dict) else {}
    return bool(head) and rec.get("verdict") in APPROVES and approval_head(rec) == head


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
        if is_not_ci(c.get("name") or c.get("context") or ""):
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


GATE = "kipi/reviewer-approved"
HELD_WORD = "is held by the fleet"


def risk_held(rollup) -> str:
    """The gating status text when the fleet's risk hold (ASK-7787) holds this head, else "".

    The hold posts kipi/reviewer-approved PENDING "risk hold ..." over an approval, so the
    record says APPROVE while GitHub can never merge. Read from the status, the only place
    the hold is written. Keyed on the "risk hold" prefix: a cap's pending is not a hold.
    """
    for c in rollup or []:
        if (c.get("context") or c.get("name") or "") != GATE:
            continue
        if (c.get("state") or "").upper() != "SUCCESS" and \
                (c.get("description") or "").startswith("risk hold"):
            return c.get("description") or ""
    return ""


def kept_word(line: str) -> str:
    """The verb a caller prints before a waits_on() line: who the PR really waits on."""
    return HELD_WORD if "risk-hold second seat" in (line or "") else "waits on GitHub"


def _running(rollup) -> list:
    out = []
    for c in rollup or []:
        name = c.get("name") or c.get("context") or ""
        if is_not_ci(name):
            continue
        if c.get("__typename") == "CheckRun" or "conclusion" in c:
            if (c.get("status") or "COMPLETED") != "COMPLETED":
                out.append(name)
        elif (c.get("state") or "").upper() in RUNNING:
            out.append(name)
    return out


def waits_on(rec: dict, head: str, mergeable: str, ci: str, draft: bool = False,
             rollup=None, auto_merge=None) -> str:
    """The one line naming what an approved PR waits on, or "" when it is not waiting.

    `ci` is a ci_word() answer ("running" is read as "pending"). `mergeable` is GitHub's
    MERGEABLE / CONFLICTING / UNKNOWN: only CONFLICTING is a conflict, because UNKNOWN is
    GitHub not having computed it yet, and a close on a guess is the defect itself.

    READ, NOT ASSUMED (ASK-7787). With `rollup` (the PR's statusCheckRollup) and
    `auto_merge` (its autoMergeRequest, None when not armed), the line names what the PR
    really waits on: the fleet's own risk hold, the checks still running by name, or
    GitHub with auto-merge armed or not. #1356 and #1345 read "waiting on GitHub to merge
    it (CI green)" on 2026-12-21 while the fleet's held status was the only thing
    stopping them and neither had auto-merge armed. Without them the old line stands.
    """
    if not approved_at(rec, head):
        return ""
    if (mergeable or "").upper() == "CONFLICTING" or draft:
        return ""
    ci = "pending" if ci == "running" else ci
    if ci not in ("pending", "green"):
        return ""
    held = risk_held(rollup)
    if held:
        what = f"the risk-hold second seat, not GitHub ({GATE} {held[:80]})"
    elif ci == "pending":
        names = _running(rollup)
        what = "CI to finish" + (f" ({', '.join(names[:3])})" if names else "")
    elif any((c.get("name") or c.get("context")) == "kipi/road"
             and (c.get("conclusion") or c.get("state")) != "SUCCESS" for c in rollup or []):
        what = "its work order (kipi/road goes green when the order is closed)"
    else:
        armed = "" if rollup is None else (", auto-merge armed" if auto_merge else ", auto-merge not armed")
        what = f"GitHub to merge it (CI green{armed})"
    return f"approved at its head {head[:8]} ({rec['verdict']}), no conflict, waiting on {what}"


if __name__ == "__main__":   # approval-head <record>
    try:
        found = json.loads(Path(sys.argv[2]).read_text())
    except (OSError, ValueError):
        found = {}
    print(approval_head(found))

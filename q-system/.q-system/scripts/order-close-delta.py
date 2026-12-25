#!/usr/bin/env python3
"""Does the push from an approved head to the new head hold only the close of one work order?

    order-close-delta.py <repo> <approved-sha> <head-sha>

Prints `order-close <id>` or `no: <reason>`. Always exits 0. Its callers are
approval_carry_paths in pr-verdict-lib.sh and receipt-carry-approval.sh's --order-close mode,
and both treat anything but `order-close` as a no.

WHY (ASK-4947). `issue_runner.py close` needs the review, and it writes `status: closed` in the
order file. So the close always lands after the approval, and the changed file cancelled it. PR 1503
paid a review round for that, and PR 1573 a round past its cap, with nothing new to read.

WHAT IS PROVED, all of it from git:
  1. The approved commit is an ancestor of the head.
  2. The paths that differ are one modified order file, its added receipts, added or changed notes
     of the same order under .prd-os/reviews/ (a second review writes over the first one's notes:
     the close of PR 1595), and the standing gate that close registers. A gate holds a command
     that runs later, so its command must be the order's own `bypass_check`, word for word. The
     findings file of the same order may also differ, with rows only added at the end; chief tracks
     it, so on 2026-12-24 its PRs 918 and 942 each paid a second read for a close. When the repo's
     .gitignore makes ledger_fragments write the tracked legacy .prd-os/receipts.jsonl instead of
     a fragment, that file may also differ, with rows only appended. Any other path is something
     no reviewer read.
  3. The order file differs only where the runner writes: `status: in-progress` became
     `status: closed`, boxes got their tick, and amendment records were added at the end. The scope,
     the checks and the run step are the ones the reviewer read.
  4. One receipt is a close row for that order, and its commit is the approved commit. The others
     may only be reopen rows of the same order from before that close. `reopen` wants the repair
     committed first, so its row often lands with the close (ASK-7854), and the reviewer may have
     read the order while it still said `closed` (four closes of ASK-7790). With a reopen row that
     status may stay as it was; without one nothing was closed.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ORDER_RE = re.compile(r"^\.prd-os/issues/([^/]+)\.md$")
# The name ledger_fragments gives a receipt. receipt-carry-approval.sh holds the same pattern, and
# test_order_close_delta.py pins the two equal.
FRAGMENT_RE = re.compile(r"^\.prd-os/receipts\.d/[0-9]{8}T[0-9]{12}Z-receipt-[0-9a-f]{16}\.jsonl$")
GATE_RE = re.compile(r"^\.prd-os/gates\.d/[0-9]{8}T[0-9]{12}Z-gate-[0-9a-f]{16}\.jsonl$")
# ledger_fragments writes here when the repo ignores the fragment directory beside a tracked
# legacy ledger. That writer can only append, so the carry takes an append and nothing else.
LEGACY_RECEIPTS = ".prd-os/receipts.jsonl"
AMENDMENT_RE = re.compile(r"^(## Amendments|### \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)$")


class No(Exception):
    pass


def git(repo: str, *args: str) -> str:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise No(f"git {args[0]} failed")
    return p.stdout


def order_problem(old: str, new: str, reopened: bool = False) -> str:
    """"" when `new` is `old` as the runner's close leaves it, else what differs.
    `reopened`: the push also holds the row that took this order back."""
    before, after = old.splitlines(), new.splitlines()
    if len(after) < len(before):
        return "the order file lost lines"
    closed = 0
    for n, (a, b) in enumerate(zip(before, after), 1):
        if a == b:
            continue
        if a == "status: in-progress" and b == "status: closed" and not closed:
            closed = n
        elif a.startswith("- [ ] ") and b == "- [x] " + a[6:]:
            pass
        else:
            return f"line {n} of the order file changed"
    if not closed and reopened and "status: closed" in old.split("\n---", 1)[0].splitlines():
        pass
    elif not closed or "---" in before[1:closed - 1]:
        return "the order's status did not go from in-progress to closed"
    tail = [line for line in after[len(before):] if line.strip()]
    if tail and not AMENDMENT_RE.match(tail[0]):
        return "text was added to the order file that is not an amendment record"
    return ""


def bypass_check(order_text: str) -> str:
    """The frontmatter's `bypass_check`, which prd_split writes as a JSON string."""
    for line in order_text.split("\n---", 1)[0].splitlines():
        if line.startswith("bypass_check:"):
            raw = line.split(":", 1)[1].strip()
            try:
                return str(json.loads(raw))
            except ValueError:
                return raw
    return ""


def row_at(repo: str, head: str, path: str) -> dict:
    try:
        row = json.loads(git(repo, "show", f"{head}:{path}"))
    except ValueError:
        row = None
    if not isinstance(row, dict):
        raise No(f"{path} is not one row")
    return row


def legacy_rows(repo: str, approved: str, head: str, path: str) -> list:
    """The rows a legacy-ledger close appended. The old file is a prefix, byte for byte."""
    old = git(repo, "show", f"{approved}:{path}")
    new = git(repo, "show", f"{head}:{path}")
    if (old and not old.endswith("\n")) or not new.startswith(old):
        raise No(f"{path} changed a receipt that was there")
    added = new[len(old):]
    if not added:
        return []
    if not added.endswith("\n"):
        raise No(f"{path} has a line that is no receipt")
    rows = []
    for line in added.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not isinstance(row, dict):
            raise No(f"{path} has a line that is no receipt")
        rows.append(row)
    return rows


def is_finding(row: dict) -> bool:
    """The writer's own rule, asked where the writer lives. No writer, no carry (PR 1742 review)."""
    where = str(Path(__file__).resolve().parents[3] / "plugins/kipi-dsse/scripts")
    sys.path.insert(0, where)
    try:
        import issue_findings
        issue_findings._validate(row, "close")
    except (ImportError, AttributeError, TypeError, ValueError):
        return False
    finally:
        sys.path.remove(where)
    return True


def findings_added(repo: str, approved: str, head: str, status: str, path: str, order: str) -> bool:
    """Whether `path` is this order's findings file and the close only adds its rows."""
    if path != f".prd-os/findings/issue/{order}-findings.jsonl" or status not in ("A", "M"):
        return False
    old = "" if status == "A" else git(repo, "show", f"{approved}:{path}")
    new = git(repo, "show", f"{head}:{path}")
    if (old and not old.endswith("\n")) or not new.startswith(old):
        raise No(f"{path} changed a finding that was there")
    for line in new[len(old):].splitlines():
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not isinstance(row, dict) or row.get("issue_id") != order or not is_finding(row):
            raise No(f"{path} got a line that is no finding of {order}")
    return True


def close_of(repo: str, approved: str, head: str) -> str:
    git(repo, "merge-base", "--is-ancestor", approved, head)
    approved = git(repo, "rev-parse", f"{approved}^{{commit}}").strip()
    order, receipts, gates, others = "", [], [], []
    legacy = ""
    for line in git(repo, "diff", "--name-status", "--no-renames", approved, head).splitlines():
        status, _, path = line.partition("\t")
        m = ORDER_RE.match(path)
        if m and status == "M" and not order:
            order = m.group(1)
        elif status == "A" and FRAGMENT_RE.match(path):
            receipts.append(path)
        elif status == "A" and GATE_RE.match(path):
            gates.append(path)
        elif status == "M" and path == LEGACY_RECEIPTS and not legacy:
            legacy = path
        else:
            others.append((status, path))
    if not order:
        raise No("no order file changed")
    for status, path in others:
        if findings_added(repo, approved, head, status, path, order):
            continue
        if status not in ("A", "M") or not re.match(rf"^\.prd-os/reviews/{re.escape(order)}-[^/]+\.md$", path):
            raise No(f"{path} is not part of a close")
    rows = [row_at(repo, head, p) for p in receipts]
    if legacy:
        rows += legacy_rows(repo, approved, head, legacy)
    if any(r.get("issue_id") != order for r in rows):
        raise No(f"a receipt does not close {order}")
    closes = [r for r in rows if r.get("closed_at")]
    reopens = [r for r in rows if r.get("reopened_at") and not r.get("closed_at")]
    if len(closes) != 1 or len(rows) != 1 + len(reopens):
        raise No(f"{len(closes)} close rows in {len(rows)} receipts, not one close and its reopens")
    row = closes[0]
    if any(str(r["reopened_at"]) >= str(row["closed_at"]) for r in reopens):
        raise No(f"{order} was reopened after that close")
    path = f".prd-os/issues/{order}.md"
    read = git(repo, "show", f"{approved}:{path}")
    problem = order_problem(read, git(repo, "show", f"{head}:{path}"), bool(reopens))
    if problem:
        raise No(problem)
    for gate in gates:
        held = row_at(repo, head, gate)
        if held.get("issue_id") != order or not bypass_check(read) or held.get("command") != bypass_check(read):
            raise No(f"{gate} holds a command the order does not name")
    if row.get("commit_sha") != approved:
        raise No("the receipt closes another commit than the approved one")
    return order


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("no: usage: order-close-delta.py <repo> <approved-sha> <head-sha>")
        return 0
    try:
        print(f"order-close {close_of(*argv)}")
    except (No, OSError, UnicodeDecodeError) as exc:
        print(f"no: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""lesson_held_check.py -- a learned-lesson ticket never closes through the
worker's already-done exit (ASK-7734). Its one ending is a reviewed PR.

WHY: "this test enforces this lesson" is a claim about MEANING, and the run
that wants the ticket closed is the one that writes it. Two rounds tried to
check that claim in code and both were broken by an independent verifier:
- PR #1414 accepted a passing test plus a trigger word: any green test closed
  any lesson, and a denial ("no negative case exists") closed.
- PR #1425 ran the run's own held block (green, break, red, restore): 7 of 13
  new attacks closed, among them a break that only stops the test loading
  (a bad import, pytest.ini, conftest.py), and three lessons that are not built
  closed on one true test-and-line pair of an unrelated lesson. "won't-fix: x"
  closed with no reason at all.
Each round added mechanics around a claim the run authors, and a deny list was
growing. The fleet's judge of meaning is the PR reviewer, and the one held
lesson that ended well ended as a small reviewed PR. RCA:
q-system/output/rca/rca-lesson-held-check-two-rounds-2026-12-22.md.

So every learned-lesson claim refuses here, whatever the evidence says (a held
block, prose, or "won't-fix:"), and the line tells the run what to open instead.
The break-and-restore runner of PR #1425 is gone: nothing else called it.

Contract (called from linear-worker.sh already_done_exit, the one call site):
  stdin   the worker's PICKED json (its ready rows carry "text": title + body)
  --issue ASK-n   --tree <issue worktree>   --evidence-file <the run's evidence>
  exit 0  not a learned-lesson ticket, or no ticket text (a WIP rework row):
          stdout empty, so the exit behaves exactly as before.
          A row this check cannot read (no text, null text, empty or broken
          stdin, no matching id) also exits 0, ON PURPOSE: linear-sync.py done,
          the one writer this exit calls next, reads Linear's own title and
          labels and refuses every lesson for every caller (ASK-7734). This
          check is the early, readable line, not the guard.
  exit 1  a learned-lesson ticket, with the refusal on stdout. A crash also
          refuses: a wrong close is the harm this guards.
--tree and --evidence-file are kept for the caller's contract and not read.
stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

# The same mark linear-sync.py LESSON_TITLE_MARK reads, case-blind: a hand-typed
# or upper-case key, a key with no brackets, or a short key is still a lesson.
# The old pattern ([0-9a-f]{6,} in brackets) passed all four (verifier, 2026-12-22).
LESSON_KEY = re.compile(r"learned-lesson:", re.IGNORECASE)

ENDINGS = (
    "a learned-lesson ticket never closes on a run's own evidence (a held block, prose or "
    "won't-fix are all refused). Open one small PR instead, and the reviewer judges it: "
    "(1) build: the check plus the change, and the lesson file gains held_by naming the check; "
    "(2) held: a test already enforces the lesson, so the lesson file gains held_by naming that "
    "test, and the PR body shows a one-line break of the behaviour that makes the test fail, with "
    "the failing output; (3) refused: it must not be built, so the lesson file gains "
    "prose_accepted: <date> <reason naming the ruling it conflicts with, or why no check can hold it>. "
    "The lesson file is in q-system/lessons/ of kipi-system, or docs/lessons/ of any other repo, titled with "
    "the ticket's first line"
)


def ticket_texts(picked: str, issue: str) -> list:
    """Every text this issue's ready rows carry; none for a WIP rework row.

    Every row, not the first: two rows with one id, the first with no text,
    once let the second's lesson title through.
    """
    try:
        rows = json.loads(picked).get("ready", [])
    except (ValueError, AttributeError):
        return []
    return [row["text"] for row in rows
            if isinstance(row, dict) and row.get("id") == issue and row.get("text") is not None]


def is_lesson(text: str) -> bool:
    # The title is the first non-blank line: a row whose text starts with a
    # blank line once hid its title on line 2.
    return bool(LESSON_KEY.search(text.lstrip().split("\n", 1)[0]))


def check(issue: str, picked: str) -> tuple[int, str]:
    if not any(is_lesson(text) for text in ticket_texts(picked, issue)):
        return 0, ""
    return 1, f"{issue}: .sana-already-done refused, {ENDINGS} (ASK-7734)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="learned-lesson refusal for the already-done exit")
    ap.add_argument("--issue", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--evidence-file", required=True)
    a = ap.parse_args(argv)
    try:
        rc, line = check(a.issue, sys.stdin.read())
    except Exception as exc:  # noqa: BLE001 - refuse, never close on a crash
        rc, line = 1, f"{a.issue}: .sana-already-done refused, the lesson check crashed: {type(exc).__name__}: {exc}"
    if line:
        print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

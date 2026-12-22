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

LESSON_KEY = re.compile(r"\[learned-lesson:[0-9a-f]{6,}\]")

ENDINGS = (
    "a learned-lesson ticket never closes on a run's own evidence (a held block, prose or "
    "won't-fix are all refused). Open one small PR instead, and the reviewer judges it: "
    "(1) build: the check plus the change, and the lesson file gains held_by naming the check; "
    "(2) held: a test already enforces the lesson, so the lesson file gains held_by naming that "
    "test, and the PR body shows a one-line break of the behaviour that makes the test fail, with "
    "the failing output; (3) refused: it must not be built, so the lesson file gains "
    "prose_accepted: <date> <reason naming the ruling it conflicts with, or why no check can hold it>. "
    "The lesson file is in q-system/lessons/ of this ticket's repo, titled with the ticket's first line"
)


def ticket_text(picked: str, issue: str) -> str | None:
    """The ready row's text, or None when the row carries none (WIP rework)."""
    try:
        rows = json.loads(picked).get("ready", [])
    except (ValueError, AttributeError):
        return None
    for row in rows:
        if isinstance(row, dict) and row.get("id") == issue:
            return row.get("text") if "text" in row else None
    return None


def is_lesson(text: str) -> bool:
    return bool(LESSON_KEY.search(text.split("\n", 1)[0]))


def check(issue: str, picked: str) -> tuple[int, str]:
    text = ticket_text(picked, issue)
    if text is None or not is_lesson(text):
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

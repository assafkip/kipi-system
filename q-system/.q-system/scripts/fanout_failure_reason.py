#!/usr/bin/env python3
"""One alert line per instance a kipi-update.sh fan-out did not update.

Reads the updater's output on stdin (lessons-daily.sh passes the slice of its log
that this run's fan-out wrote) and prints, for each instance in the summary's
"NOT UPDATED" list, one line: a fixed head naming kipi-update.sh and the
instance, then its "ERROR:" lines, its "verify.sh FAILED" line and up to three
failing test ids. With no NOT UPDATED list it prints one line for the first
top-level ERROR/ABORT. Prints nothing when it finds no reason; the caller then
keeps "see log".

Why (ASK-7491): the alert said "propagation FAILED, see log" for four days while
one instance's pre-commit failed on the same three tests. linear-alert-triage.py
held it three times as "names no code path". The reason was in the log.

Why one line per instance, with the head first and the same words each day:
alert-to-linear.py keys a ticket on the alert's words after it strips numbers,
dates and any token with a slash. The daily summary carried lesson titles, the
hold text and "(streak N, M escalations in 30d)" from day 3 on, so one failure
on 12-18..12-21 hashed as two shapes (ASK-7359, then ASK-7491) and the pre-pass
closed the first. Errors come before tests because pytest prints the failing ids
in a different order each day; every id carries a slash, so the intake drops it.
"""
from __future__ import annotations

import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SECTION = re.compile(r"^--- (\S+) \(")
NOT_UPDATED_ROW = re.compile(r"^\s+- (\S+) \(")
TEST_ID = re.compile(r"^\s*FAILED (\S+::\S+)")
MAX_TESTS = 3
MAX_CHARS = 700


def clean(text: str) -> list[str]:
    return [ANSI.sub("", line).rstrip() for line in text.splitlines()]


def not_updated_names(lines: list[str]) -> list[str]:
    names: list[str] = []
    in_block = False
    for line in lines:
        if "NOT UPDATED" in line:
            in_block = True
            continue
        if not in_block:
            continue
        row = NOT_UPDATED_ROW.match(line)
        if not row:
            break
        names.append(row.group(1))
    return names


def sections(lines: list[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    current = None
    for line in lines:
        head = SECTION.match(line)
        if head:
            current = head.group(1)
            found.setdefault(current, [])
        elif line.startswith("=== "):
            current = None
        elif current:
            found[current].append(line)
    return found


HEAD = "lessons-daily fan-out: kipi-update.sh did not update instance"


def reason_for(body: list[str]) -> str:
    errors: list[str] = []
    verify: list[str] = []
    tests: list[str] = []
    for line in body:
        text = line.strip()
        test = TEST_ID.match(line)
        if test and test.group(1) not in tests:
            tests.append(test.group(1))
        elif text.startswith("verify.sh FAILED") and text not in verify:
            verify.append(text)
        elif (text.startswith("ERROR:") or "BLOCKED" in text) and text not in errors:
            errors.append(text)
    parts = errors + verify
    if tests:
        parts.append("failing tests: " + " ".join(tests[:MAX_TESTS]))
    return "; ".join(parts)


def top_level_error(lines: list[str]) -> str:
    for line in lines:
        text = line.strip()
        if text.startswith(("ABORT", "ERROR:")):
            return text
    return ""


def alert_lines(text: str) -> list[str]:
    lines = clean(text)
    names = not_updated_names(lines)
    if not names:
        top = top_level_error(lines)
        return [f"lessons-daily fan-out: kipi-update.sh stopped before any instance: {top}"[:MAX_CHARS]] if top else []
    bodies = sections(lines)
    rows = []
    for name in names:
        why = reason_for(bodies.get(name, [])) or "its section of the log has no ERROR line"
        rows.append(f"{HEAD} {name}: {why}"[:MAX_CHARS])
    return rows


if __name__ == "__main__":
    for row in alert_lines(sys.stdin.read()):
        print(row)

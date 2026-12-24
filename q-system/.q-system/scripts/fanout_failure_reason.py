#!/usr/bin/env python3
"""One line saying why a kipi-update.sh fan-out failed, read from its own output.

Reads the updater's output on stdin (lessons-daily.sh passes the slice of its log
that this run's fan-out wrote) and prints, for each instance in the summary's
"NOT UPDATED" list, the instance name and the error lines from its section:
the "ERROR:" line, a "verify.sh FAILED" line, and up to three failing test ids.
With no NOT UPDATED list it prints the first top-level ERROR/ABORT line.
Prints nothing when it finds no reason; the caller then keeps "see log".

Why (ASK-7491): the alert said "propagation FAILED, see log" for four days while
one instance's pre-commit failed on the same three tests. linear-alert-triage.py
held it three times as "names no code path". The reason was in the log.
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


def reason_for(body: list[str]) -> str:
    parts: list[str] = []
    tests: list[str] = []
    for line in body:
        text = line.strip()
        test = TEST_ID.match(line)
        if test and test.group(1) not in tests:
            tests.append(test.group(1))
        elif text.startswith("verify.sh FAILED") and text not in parts:
            parts.append(text)
        elif (text.startswith("ERROR:") or "BLOCKED" in text) and text not in parts:
            parts.append(text)
    parts += ["FAILED " + t for t in tests[:MAX_TESTS]]
    return "; ".join(parts)


def top_level_error(lines: list[str]) -> str:
    for line in lines:
        text = line.strip()
        if text.startswith(("ABORT", "ERROR:")):
            return text
    return ""


def result_line(lines: list[str], name: str = "") -> str:
    """The reason on a project's RESULT line, or with no name the first red gate's. A project found
    without the version after the run has no error in its section, so the alert named it and gave
    no reason (ASK-7405)."""
    for line in lines:
        m = re.match(r"^  RESULT (\S+): (?:failed|updated): (.+)$", line)
        if m and name in ("", m.group(1)):
            return m.group(2) if name else f"{m.group(1)}: {m.group(2)}"
    return ""


def failure_reason(text: str) -> str:
    lines = clean(text)
    names = not_updated_names(lines)
    if not names:
        return (top_level_error(lines) or result_line(lines))[:MAX_CHARS]
    bodies = sections(lines)
    rows = []
    for name in names:
        why = reason_for(bodies.get(name, [])) or result_line(lines, name)
        rows.append(f"{name} not updated ({why})" if why else f"{name} not updated")
    return " | ".join(rows)[:MAX_CHARS]


if __name__ == "__main__":
    print(failure_reason(sys.stdin.read()))

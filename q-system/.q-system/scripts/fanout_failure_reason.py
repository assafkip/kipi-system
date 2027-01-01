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

--public and --fleet make the line fit for a ticket (ASK-7953), which nobody can take back.
An instance main's own registry (--public) does not list is counted, never named, and its
error lines stay in the log. So does any line holding the name or folder of a --fleet row
main lacks. An unreadable public list names nobody, so everything is withheld.
"""
from __future__ import annotations

import argparse
import json
import os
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


def failure_reason(text: str, public: set[str] | None = None, private: frozenset[str] = frozenset()) -> str:
    """public None names everyone; otherwise see --public in the module's docstring."""
    lines = clean(text)
    names = not_updated_names(lines)
    # After the names are read: the rows above carry each instance's path.
    said = [l for l in lines if SECTION.match(l) or not any(w in l.lower() for w in private)]
    if not names:
        # An instance's own lines are indented and the updater's verdicts are not.
        return top_level_error([l for l in said if public is None or not l.startswith(" ")])[:MAX_CHARS]
    bodies = sections(said)
    rows = []
    for name in names:
        if public is not None and name not in public:
            continue
        why = reason_for(bodies.get(name, []))
        rows.append(f"{name} not updated ({why})" if why else f"{name} not updated")
    withheld = len(names) - len(rows)
    if withheld:  # first, so the length cap cannot cut it
        rows.insert(0, f"{withheld} instance(s) not updated that main's list does not name")
    return " | ".join(rows)[:MAX_CHARS]


def red_checks(text: str, public: set[str] | None = None, private: frozenset[str] = frozenset()) -> str:
    """Who was updated and has a red list check, with the count and the first finding (ASK-8224)."""
    lines = clean(text)
    names = [n for l in lines if "CAPABILITY GATE RED in:" in l for n in l.split("in:", 1)[1].split()]
    bodies = sections([l for l in lines if SECTION.match(l) or not any(w in l.lower() for w in private)])
    rows = []
    for name in names:
        if public is not None and name.split("(")[0] not in public:
            continue
        body = "\n".join(bodies.get(name, []))
        count, first = re.search(r"capability-gate: RED (\(\d+\))", body), re.search(r"^\s+RED: (.*?)(?: — .*)?$", body, re.M)
        rows.append(name + (f" {count[1]}" if count else "") + (f": {first[1]}" if first else ""))
    if len(names) > len(rows):
        rows.insert(0, f"{len(names) - len(rows)} project(s) that main's list does not name")
    return ("list check RED in " + " | ".join(rows))[:MAX_CHARS] if rows else ""


def registry_rows(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as handle:
            return [r for r in json.load(handle)["instances"] if r.get("name")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--public", help="the registry as main has it: only its names are printed")
    ap.add_argument("--fleet", default="", help="the registry the fan-out used")
    ap.add_argument("--red-checks", action="store_true", help="the red list checks, not the failure")
    args = ap.parse_args()
    told = red_checks if args.red_checks else failure_reason
    if args.public is None:
        print(told(sys.stdin.read()))
        return
    public = {r["name"] for r in registry_rows(args.public)}
    # The folder too: on the one such row the fleet has today it differs from the name.
    private = frozenset(
        w.lower() for r in registry_rows(args.fleet) if r["name"] not in public
        for w in (r["name"], os.path.basename(str(r.get("path", "")).rstrip("/"))) if w)
    print(told(sys.stdin.read(), public, private))


if __name__ == "__main__":
    main()

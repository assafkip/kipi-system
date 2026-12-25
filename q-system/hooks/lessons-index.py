#!/usr/bin/env python3
"""SessionStart consumer for the cross-instance lessons corpus.

Reads q-system/lessons/*.md frontmatter titles and injects them (titles only,
newest first, bodies on demand) via hookSpecificOutput.additionalContext so every
instance sees the available lessons. When the list would pass PAYLOAD_CEILING_CHARS it
stops there and its second line says how many titles are left out and how to search them. Part of PRD prd-cross-instance-learning-2026-06-19.

Fail-closed and never-blocks: any error -> emit nothing, exit 0. The QROOT
resolution mirrors session-start.py get_qroot (flat + nested q-system/q-system/
subtree layout); the additionalContext shape mirrors voice-dna-loader.py:152 /
token-guard.py:336 (hookSpecificOutput.additionalContext); the SessionStart form additionally sets hookEventName. stdlib only.
"""
import json
import os
import sys
from pathlib import Path

# CAP IS GONE. It was 20, and the corpus is 146, so 126 lessons (86%) were
# invisible in every session. Worse than the cap was HOW it chose: the sort key is
# date only, so at the cutoff date a group of same-day lessons competes for the
# remaining slots and Python's stable sort breaks the tie by ALPHABETICAL FILENAME.
# Measured 2026-08-21 in the consulting instance (153 lessons): the four lessons
# that exactly describe that week's failures ranked 93, 27, 57 and 24 against a
# cutoff of 20. All four had aged out. Write rate is 2.61/day, giving any lesson a
# 7.7-day shelf life.
#
# No relevance ranking replaced it, deliberately: a wrong rank looks identical to a
# right one and fails silently, which is the same class of failure as the
# alphabetical tiebreak it would replace.
#
# MEASURED COST, not estimated: 146 titles is 9,933 chars, about 2,483 tokens
# (chars/4). The old cap cost 379. So full injection costs roughly +2,100 tokens
# per session, once, at SessionStart.
#
# WHAT THE CEILING DOES NOW (2026-12-23, ASK-6909). From 2026-08-21 until then it
# failed a test, "so the growth becomes a decision someone makes on purpose". Nobody
# made it. The red test sat on the daily lessons PR, which adds lessons and cannot
# decide anything, and it stopped the lessons job twice (below, and PR #1522 at 616
# lessons and 42,016 chars, 12 days after the raise that was to last 2 to 4 months).
# So the list now shortens itself, and the ceiling can no longer refuse a lesson.
#
# This is a cut by age again, so the two things that made the old one harmful stay out:
#   - it is not SILENT: the second line of the list gives the number left out and the
#     search command. test_lessons_index.py holds that number to the truth.
#   - what is left out can be FOUND: lessons_recall.py search reads titles and bodies of
#     the whole corpus, and lessons-inject.py puts matching bodies in front of a prompt.
#
# RAISED 20000 -> 40000 on 2026-12-11 (ASK-6878), deliberately, by measurement.
# The 2026-12-05 lessons batch (121 lessons, PR #1011) took the payload from
# 17,723 to 26,950 chars (~6,700 tokens) and turned this test red. Nobody owned
# the decision, so pr-owner closed the PR and the unmerged-branch guard held
# lessons-daily for 6 days with 0 distilled. A ceiling whose only exit is a
# person making a call is a cap with extra steps. Measured: about 67 chars per
# title, 402 lessons. 40000 is about 600 lessons (~10,000 tokens at SessionStart),
# roughly 2 to 4 months of growth at the 2026-09..12 rate. The structural fix
# (an exit that is not a red PR) is build_body below, ASK-6909.
#
# It limits this list only: the text every session pays for at its start.
PAYLOAD_CEILING_CHARS = 40000

HEAD = ("# Cross-instance lessons (titles only; read q-system/lessons/<file> "
        "for detail)\n")


def left_out_line(count):
    return ("%d older lessons are not in this list. Find them before you build: python3 "
            "q-system/.q-system/scripts/lessons_recall.py search \"<what you are about to do>\"\n"
            % count)


def get_qroot(project_dir):
    nested = Path(project_dir) / "q-system" / "q-system" / "canonical"
    if nested.exists():
        return Path(project_dir) / "q-system" / "q-system"
    return Path(project_dir) / "q-system"


def frontmatter(path):
    try:
        text = path.read_text()
    except Exception:
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    fm = {}
    for line in text[3:end].splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, _, v = line.partition(":")
        fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm


def build_body(titles):
    """The SessionStart payload. One place, so the test measures what ships.

    `titles` come newest first. Whole titles only: at 1,000 lessons, cutting every line to
    fit would leave 37 characters each, which names nothing (measured 2026-12-23)."""
    lines = ["- " + t for t in titles]
    body = HEAD + "\n".join(lines)
    if len(body) <= PAYLOAD_CEILING_CHARS:
        return body
    # Room for the widest count this list could need, so the count cannot push it over.
    used, shown = len(HEAD) + len(left_out_line(len(lines))), 0
    for line in lines:
        if used + len(line) + 1 > PAYLOAD_CEILING_CHARS:
            break
        used += len(line) + 1
        shown += 1
    return HEAD + left_out_line(len(lines) - shown) + "\n".join(lines[:shown])


def collect_titles(lessons_dir):
    """Every lesson title, newest first, ties broken by title.

    Split out from main so the ceiling test can measure the REAL corpus rather
    than a fixture. A fixture I invent would test my assumption about how big the
    payload is; the corpus is the thing that actually grows.
    """
    items = []
    for f in sorted(Path(lessons_dir).glob("*.md")):
        if f.name == "README.md":
            continue
        fm = frontmatter(f)
        title = fm.get("title")
        if title:
            items.append((fm.get("date", ""), title))
    items.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [t for _, t in items]


def main():
    try:
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())
        lessons = get_qroot(project_dir) / "lessons"
        if not lessons.is_dir():
            sys.exit(0)
        # ONE reader, called by both the hook and its test. main() used to carry
        # its own copy of this loop, which is two readers free to drift: the
        # ceiling test would have measured collect_titles while the hook shipped
        # main's version, and the number in the test would stop describing the
        # payload without anything going red. Same defect class the rest of this
        # PRD kept finding (two heading regexes, two marker predicates).
        titles = collect_titles(lessons)
        if not titles:
            sys.exit(0)
        body = build_body(titles)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": body}}))
        sys.exit(0)
    except Exception:
        sys.exit(0)  # never block session start


if __name__ == "__main__":
    main()

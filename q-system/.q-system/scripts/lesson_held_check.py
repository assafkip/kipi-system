#!/usr/bin/env python3
"""lesson_held_check.py -- a learned-lesson ticket never closes through the
worker's already-done exit (ASK-7734) on the run's own word. Its one ending is a
reviewed PR. A lesson already landed on main under another ticket's reviewed PR
is the exception (ASK-7974).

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

So every learned-lesson claim refuses here on the run's own evidence (a held
block, prose, or "won't-fix:"). landed_proof reads the one thing the run cannot
author: a lesson file on origin/main whose held_by or prose_accepted line was
last changed by a merged, reviewed PR. That proof is the only way through.

Contract (called from linear-worker.sh already_done_exit, and linear-sync.py
done reads the same proof before it writes):
  stdin   the worker's PICKED json (its ready rows carry "text": title + body)
  --issue ASK-n   --tree <repo checkout>   --evidence-file <the run's evidence>
  exit 0  not a learned-lesson ticket, no ticket text, or a landed proof:
          stdout is empty for the first two, and the proof line for the third,
          so the worker appends it to the evidence. A row this check cannot
          read (no text, null text, empty or broken stdin, no matching id) also
          exits 0, ON PURPOSE: linear-sync.py done, the one writer this exit
          calls next, reads Linear's own title, description and labels and
          refuses a lesson with no proof for every caller (ASK-7734).
  exit 1  a learned-lesson ticket with no landed proof, with the refusal on
          stdout. A crash also refuses: a wrong close is the harm this guards.
--evidence-file is kept for the caller's contract and never read. --tree is the
repo_dir every git and gh read uses. stdlib only.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys

# The same mark linear-sync.py LESSON_TITLE_MARK reads, case-blind: a hand-typed
# or upper-case key, a key with no brackets, or a short key is still a lesson.
# The old pattern ([0-9a-f]{6,} in brackets) passed all four (verifier, 2026-12-22).
LESSON_KEY = re.compile(r"learned-lesson:", re.IGNORECASE)
LESSON_PATH = re.compile(r"\b((?:q-system|docs)/lessons/[A-Za-z0-9][A-Za-z0-9._-]*\.md)\b")
REVIEW_CONTEXT = "kipi/reviewer-approved"
FILES_LINE = re.compile(r"^\s*(?:[-*+]\s+)?\*\*Files:?\*\*", re.IGNORECASE)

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


def run(argv, timeout=60):
    """The one command runner: list argv, no shell, bounded, no stdin."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, shell=False, check=False)
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _call(runner, argv):
    """(rc, stdout) of one command, or None when the runner itself failed."""
    try:
        rc, out, _err = runner(argv)
        return int(rc), out or ""
    except Exception:  # noqa: BLE001 - an unreadable proof is no proof
        return None


def _show(runner, repo_dir, path):
    """A file on origin/main, or None when it cannot be read."""
    got = _call(runner, ["git", "-C", str(repo_dir), "show", f"origin/main:{path}"])
    return got[1] if got and got[0] == 0 else None


def _frontmatter(text):
    values = {}
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return values
    for line in lines[1:]:
        if line.strip() in ("---", "..."):
            break
        match = re.match(r"^(held_by|prose_accepted)\s*:\s*(.*?)\s*$", line)
        if not match or match.group(1) in values:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[match.group(1)] = value
    return values


def _prose_date(value):
    match = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", (value or "").strip())
    if not match or not match.group(2).strip():
        return ""
    try:
        datetime.date.fromisoformat(match.group(1))
    except ValueError:
        return ""
    return match.group(1)


def _repo_slug(url):
    match = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", (url or "").strip())
    return f"{match.group(1)}/{match.group(2)}" if match else ""


def _pulls(runner, slug, sha):
    got = _call(runner, ["gh", "api", f"repos/{slug}/commits/{sha}/pulls"])
    if not got or got[0] != 0:
        return None
    try:
        data = json.loads(got[1] or "[]")
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def _is_merged_main(pr):
    base = (pr.get("base") or {}).get("ref") or pr.get("baseRefName") or ""
    if base != "main":
        return False
    return bool(pr.get("merged_at") or pr.get("mergedAt") or pr.get("merged") is True
                or pr.get("state") == "merged")


def _reviewed(runner, slug, head):
    got = _call(runner, ["gh", "api", f"repos/{slug}/commits/{head}/statuses"])
    if not got or got[0] != 0:
        return False
    try:
        data = json.loads(got[1] or "[]")
    except ValueError:
        return False
    if isinstance(data, dict):
        data = data.get("statuses") or []
    mine = [s for s in data if isinstance(s, dict) and s.get("context") == REVIEW_CONTEXT]
    if not mine:
        return False
    # GitHub returns statuses newest first. Honor timestamps or ids when a
    # caller hands a different order; without either, the first one is newest.
    def created(status):
        return status.get("created_at") or status.get("createdAt") or ""
    if all(created(s) for s in mine):
        newest = max(mine, key=lambda s: str(created(s)))
    elif all(isinstance(s.get("id"), (int, float)) for s in mine):
        newest = max(mine, key=lambda s: s.get("id"))
    else:
        newest = mine[0]
    return str(newest.get("state") or "").lower() == "success"


def landed_proof(description, title, repo_dir, run=None):
    """One line proving a reviewed PR landed the lesson on main, else "".

    The run's evidence is never an input. Only origin/main, the lesson's own
    frontmatter, the PR that last changed it, and that PR's review status count.
    """
    try:
        _ = title  # the description names the file; the title only identifies the ticket
        runner = run if run is not None else globals().get("run")
        if runner is None or not repo_dir:
            return ""
        # The Files line only: a lesson cited elsewhere in the text is another lesson.
        files = [x for x in (description or "").splitlines() if FILES_LINE.match(x)]
        paths = sorted(set(LESSON_PATH.findall("\n".join(files))))
        if len(paths) != 1:
            return ""
        lesson_path = paths[0]
        fetched = _call(runner, ["git", "-C", str(repo_dir), "fetch", "-q", "origin", "main"])
        if not fetched or fetched[0] != 0:
            return ""
        lesson = _show(runner, repo_dir, lesson_path)
        if lesson is None:
            return ""
        values = _frontmatter(lesson)
        proof_tail = ""
        held_by = (values.get("held_by") or "").strip()
        if held_by and _show(runner, repo_dir, held_by) is not None:
            proof_tail = f"held_by {held_by}"
        if not proof_tail:
            accepted = _prose_date(values.get("prose_accepted", ""))
            if accepted:
                proof_tail = f"prose_accepted {accepted}"
        if not proof_tail:
            return ""
        logged = _call(runner, ["git", "-C", str(repo_dir), "log", "origin/main", "-1",
                                "--format=%H", "-G^(held_by|prose_accepted):", "--", lesson_path])
        if not logged or logged[0] != 0:
            return ""
        shas = [line.strip() for line in logged[1].splitlines() if line.strip()]
        if not shas:
            return ""
        sha = shas[0]
        remote = _call(runner, ["git", "-C", str(repo_dir), "remote", "get-url", "origin"])
        if not remote or remote[0] != 0:
            return ""
        slug = _repo_slug(remote[1])
        if not slug:
            return ""
        pulls = _pulls(runner, slug, sha)
        if not pulls:
            return ""
        for pr in pulls:
            if not isinstance(pr, dict) or not _is_merged_main(pr):
                continue
            number = pr.get("number")
            head = (pr.get("head") or {}).get("sha") if isinstance(pr.get("head"), dict) else pr.get("head")
            head = head or pr.get("headRefOid") or ""
            if number is None or not head:
                continue
            if not _reviewed(runner, slug, head):
                continue
            return (f"{lesson_path} is on main at {sha[:7]} by PR #{number}, reviewed; "
                    f"{proof_tail}")
        return ""
    except Exception:  # noqa: BLE001 - any unreadable input is no proof
        return ""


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


def check(issue: str, picked: str, repo_dir=None, run=None) -> tuple[int, str]:
    lessons = [text for text in ticket_texts(picked, issue) if is_lesson(text)]
    if not lessons:
        return 0, ""
    repo = repo_dir if repo_dir is not None else "."
    for text in lessons:
        title, _sep, description = text.lstrip().partition("\n")
        if run is None:
            proof = landed_proof(description, title, repo)
        else:
            proof = landed_proof(description, title, repo, run=run)
        if not proof:
            return 1, f"{issue}: .sana-already-done refused, {ENDINGS} (ASK-7734)"
        first_proof = proof
    return 0, first_proof


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="learned-lesson refusal for the already-done exit")
    ap.add_argument("--issue", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--evidence-file", required=True)
    a = ap.parse_args(argv)
    try:
        rc, line = check(a.issue, sys.stdin.read(), a.tree)
    except Exception as exc:  # noqa: BLE001 - refuse, never close on a crash
        rc, line = 1, f"{a.issue}: .sana-already-done refused, the lesson check crashed: {type(exc).__name__}: {exc}"
    if line:
        print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

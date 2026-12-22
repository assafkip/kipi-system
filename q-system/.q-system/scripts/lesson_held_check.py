#!/usr/bin/env python3
"""lesson_held_check.py -- a learned-lesson ticket closes as already held only
on a test the worker ran itself (ASK-7734).

WHY: the worker's .sana-already-done exit (ASK-7448) closes a ticket on any
non-empty evidence text. For a learned-lesson ticket the Definition of Ready
says done is "a committed hook, script or test" that holds the lesson. Prose
("the lesson file already covers this") is not that. Measured 2026-12-21:
- By hand, 8 of 10 kipi-system lesson tickets were held by an existing test
  with a negative case (PR #1406); each closed on the test's own output.
- improve_ground's lesson match is topical, not a holder: of the 5 step-0
  "already-built on a lesson match" tickets among the 24 merged fleet lesson
  PRs, the cited lesson named the real holder 0 times, and three cited lessons
  point at one catch-all test. So step 0 stays advisory, and the proof has to
  be a test the run names and the worker re-runs. That is this check.

Contract (called from linear-worker.sh already_done_exit, the one call site):
  stdin   the worker's PICKED json (its ready rows carry "text": title + body)
  --issue ASK-n   --tree <issue worktree>   --evidence-file <the run's evidence>
  exit 0  not a learned-lesson ticket, no ticket text to read (a WIP rework
          row), or evidence that opens "won't-fix: <reason>" (the lesson DoR's
          own second exit): stdout empty, the exit behaves as before. Or a lesson ticket
          whose evidence names a test file the tree tracks and a negative case
          or mutant, and that test exits 0 when the worker runs it here: stdout
          is the proof line (command, exit, output tail) for the comment.
  exit 1  a lesson ticket the evidence does not prove: stdout says why. The
          worker then treats the run as a normal no-PR run, so a held claim
          that cannot be shown builds as today. A crash here also refuses:
          a wrong close is the harm this guards, a missed close costs a run.

HONEST BOUNDARY: the negative case is the run's own claim (NEGATIVE_CLAIM on
the evidence), recorded on the ticket, not re-proven: no mutation is run here.
What the worker proves itself is that the named test exists and passes. Which test holds the lesson stays the
run's judgment; this only refuses a claim with no runnable test behind it.
stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LESSON_KEY = re.compile(r"\[learned-lesson:[0-9a-f]{6,}\]")
TEST_PATH = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*(?:test_[\w-]+\.py|test-[\w-]+\.sh|[\w-]+_test\.py))(?![\w/-])")
# A test that cannot say no is not a holder, so the evidence must name its
# negative case or mutant (PR #1406: "mutant 9a ran PASS", "with a
# STARTED_STALE_HOURS mutant"). Read from the EVIDENCE, not the test file:
# a text match on test files missed real negatives in 2 of 6 held tests
# (test-verify-throttle.sh, test-dispatch-pacer-route.sh), measured 2026-12-21.
NEGATIVE_CLAIM = re.compile(r"mutant|negative|control|goes red|turns? [\w ]{0,40}red|red on|can fail|caught",
                            re.I)
MAX_CANDIDATES = 3
WONT_FIX = re.compile(r"\s*won['\u2019]t-fix:\s*\S", re.I)


def _timeout() -> float:
    try:
        return float(os.environ.get("KIPI_LESSON_HELD_TIMEOUT", "300"))
    except ValueError:
        return 300.0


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


def tracked(tree: Path) -> list[str]:
    p = subprocess.run(["git", "-C", str(tree), "ls-files"], capture_output=True, text=True, timeout=60)
    return p.stdout.splitlines() if p.returncode == 0 else []


def resolve(raw: str, tree: Path, files: list[str]) -> str | None:
    """A named test as a tree-relative path. Evidence often gives a bare file
    name (all 8 held closes in PR #1406 did), so a name with no directory
    resolves when exactly one tracked file carries it."""
    rel = raw[len(str(tree)) + 1:] if raw.startswith(str(tree) + "/") else raw.lstrip("./")
    # TRACKED, not merely present (PR #1414 round 1, major): an ignored or
    # untracked file passes the worker's clean-tree check, so a run could
    # write its own green "test" and close the lesson on it.
    if rel in files:
        return rel
    if "/" not in rel:
        hits = [f for f in files if f.rsplit("/", 1)[-1] == rel]
        return hits[0] if len(hits) == 1 else None
    return None


def candidates(evidence: str, tree: Path) -> list[str]:
    """Test files the evidence names that exist in the tree, in order, deduped."""
    seen: list[str] = []
    files = None
    for m in TEST_PATH.finditer(evidence):
        if files is None:
            files = tracked(tree)
        rel = resolve(m.group(1), tree, files)
        if rel and rel not in seen:
            seen.append(rel)
    return seen[:MAX_CANDIDATES]


def command_for(tree: Path, rel: str) -> list[str]:
    if rel.endswith(".sh"):
        return ["bash", rel]
    body = (tree / rel).read_text(errors="replace")
    if re.search(r"^\s*def test_", body, re.M):
        return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", rel]
    return [sys.executable, rel]


def run(tree: Path, rel: str) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    try:
        p = subprocess.run(command_for(tree, rel), cwd=tree, capture_output=True, text=True,
                           timeout=_timeout(), env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {_timeout():.0f}s"
    except OSError as exc:
        return 127, f"did not start: {exc}"
    tail = (p.stdout + p.stderr).strip().splitlines()[-3:]
    return p.returncode, " | ".join(tail)[-400:]


def check(issue: str, picked: str, tree: Path, evidence: str) -> tuple[int, str]:
    text = ticket_text(picked, issue)
    if text is None or not is_lesson(text):
        return 0, ""
    if WONT_FIX.match(evidence):
        # The lesson DoR's second exit: "closes as won't-fix with a comment that
        # starts 'won't-fix:' and gives the reason". ASK-7645 closed that way on
        # 2026-12-22 under RULE-2026-11-13-A; a test is not what that exit owes.
        return 0, ""
    found = candidates(evidence, tree)
    if not found:
        return 1, (f"{issue}: .sana-already-done refused, a learned-lesson ticket closes as held only "
                   "on a test file the evidence names and the tree has; this evidence names none (ASK-7734)")
    neg = NEGATIVE_CLAIM.search(evidence)
    if not neg:
        return 1, (f"{issue}: .sana-already-done refused, the evidence names {', '.join(found)} but no "
                   "negative case or mutant it ran; a test that cannot say no does not hold a lesson (ASK-7734)")
    notes = []
    for rel in found:
        rc, tail = run(tree, rel)
        cmd = " ".join(["python3" if c == sys.executable else c for c in command_for(tree, rel)])
        if rc == 0:
            return 0, (f"Held check (ASK-7734), re-run by the worker in the issue tree: "
                       f"`{cmd}` exit 0. Output tail: {tail}. "
                       f"Negative case, as the run reported it: ...{evidence[max(0, neg.start() - 60):neg.end() + 60]}...")
        notes.append(f"{rel} exited {rc}: {tail[-160:]}")
    return 1, f"{issue}: .sana-already-done refused, no named test held the lesson (ASK-7734): {'; '.join(notes)}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="learned-lesson held check for the already-done exit")
    ap.add_argument("--issue", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--evidence-file", required=True)
    a = ap.parse_args(argv)
    try:
        evidence = Path(a.evidence_file).read_text(errors="replace")
        rc, line = check(a.issue, sys.stdin.read(), Path(a.tree).resolve(), evidence)
    except Exception as exc:  # noqa: BLE001 - refuse, never close on a crash
        rc, line = 1, f"{a.issue}: .sana-already-done refused, the held check crashed: {type(exc).__name__}: {exc}"
    if line:
        print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

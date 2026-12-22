#!/usr/bin/env python3
"""lesson_held_check.py -- a learned-lesson ticket closes as already held only
when the worker itself sees the named test go red on a break of the behaviour
(ASK-7734).

WHY: "held" is a claim about a RELATION: this test fails when this lesson's
behaviour is broken. The first version (PR #1414) checked only that SOME named
tracked test passed and that the evidence said a trigger word. Measured
2026-12-21 by an independent verifier on the pinned dispatch copy:
- ASK-7634 closed on a test that stayed "5 passed" while the real holder went
  "2 failed" with the behaviour broken; ASK-7631 the same (82 passed vs 6 failed).
- Three tickets whose lesson is not built (ASK-7711, ASK-7679, ASK-7674) and
  ASK-7684 returned held. A DENIAL closed: "it does not cover this lesson; no
  negative case exists" matched the word "negative".
- 24 of 37 one-line mutants survived the tests, fail-open ones among them
  (a timeout read as a pass, a crash closed).
A word match cannot establish the relation in either direction. Running the
break can: green, then red on the break, then restored byte-identical.

The evidence carries one fixed block, each key at the start of its own line,
each exactly once (the worker's .sana-already-done text):
  held-by: <tree-relative path of a tracked test file>
  break-file: <tree-relative path of the tracked code the test holds>
  break-line: <one existing line of break-file, as it is (whitespace aside)>
  break-with: <the line that breaks the behaviour; may be empty>

Contract (called from linear-worker.sh already_done_exit, the one call site):
  stdin   the worker's PICKED json (its ready rows carry "text": title + body)
  --issue ASK-n   --tree <issue worktree>   --evidence-file <the run's evidence>
  exit 0  not a learned-lesson ticket, no ticket text (a WIP rework row), or
          evidence that opens "won't-fix: <reason>" (the lesson DoR's own second
          exit): stdout empty, the exit behaves as before. Or the held block
          proved: the test exits 0, exits non-zero with the break applied, and
          the file is back byte-identical with git showing no change. stdout is
          the proof (both commands, exits and output tails) for the comment.
  exit 1  anything else, with the reason on stdout. Every abnormal path refuses:
          a timeout, a test that did not start, a git failure, a crash, a file
          not restored. A wrong close is the harm this guards; a refusal is a
          normal no-PR run and costs one run.

BOUNDARY: this proves the named test holds the named line. Whether that line is
THIS lesson's behaviour is still the run's choice of break, now written on the
ticket where anyone can read it, and checked to be code: never a test, a doc or
the lessons injector (those make a delivery test go red for every lesson).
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
WONT_FIX = re.compile(r"\s*won['\u2019]t-fix:\s*\S", re.I)
KEYS = ("held-by", "break-file", "break-line", "break-with")
FIELD = re.compile(r"^(held-by|break-file|break-line|break-with):[ \t]?(.*?)[ \t\r]*$", re.M | re.I)
TEST_NAME = re.compile(r"(?:^|/)(?:test_[\w-]+\.py|test-[\w-]+\.sh|[\w-]+_test\.py)$")
# A break in one of these turns a DELIVERY test red for every lesson at once
# (test_memory_lessons_held.py, test_memory_rulings_held_f2.py: four tickets
# closed held on them, 2026-12-21). Text reaching the model is not code holding
# the behaviour, so neither the lesson's words nor the injector is a break.
DOC_SUFFIXES = (".md", ".txt", ".rst")
DELIVERY_FILES = frozenset({"q-system/.q-system/scripts/lessons-inject.py"})


def _timeout() -> float:
    try:
        return float(os.environ.get("KIPI_LESSON_HELD_TIMEOUT", "300"))
    except ValueError:
        return 300.0


class Refuse(Exception):
    """A reason the evidence does not prove the lesson held."""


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


def fields(evidence: str) -> dict[str, str]:
    """The held block. A structured field, not a trigger word: a denial or a
    "No mutant was run" sentence carries no block and so cannot pass."""
    got: dict[str, list[str]] = {}
    for m in FIELD.finditer(evidence):
        got.setdefault(m.group(1).lower(), []).append(m.group(2))
    missing = [k for k in KEYS if k not in got]
    if missing:
        raise Refuse(f"the evidence has no held block (missing {', '.join(missing)}); a learned-lesson "
                     "ticket closes as held only on a held-by test plus a break-file, break-line and "
                     "break-with the worker runs")
    twice = [k for k in KEYS if len(got[k]) > 1]
    if twice:
        raise Refuse(f"the held block names {', '.join(twice)} more than once; which one holds is ambiguous")
    return {k: got[k][0] for k in KEYS}


def git(tree: Path, *args: str) -> str:
    try:
        p = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refuse(f"git {args[0]} did not run: {exc}")
    if p.returncode != 0:
        raise Refuse(f"git {args[0]} failed (exit {p.returncode}): {p.stderr.strip()[-200:]}")
    return p.stdout


def command_for(tree: Path, rel: str) -> list[str]:
    if rel.endswith(".sh"):
        return ["bash", rel]
    body = (tree / rel).read_text(errors="replace")
    if re.search(r"^\s*def test_", body, re.M):
        return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", rel]
    return [sys.executable, rel]


def shown(cmd: list[str]) -> str:
    return " ".join("python3" if c == sys.executable else c for c in cmd)


def run(tree: Path, rel: str, phase: str) -> tuple[int, str]:
    """(exit, output tail). A test that timed out or never started proves
    nothing either way, so both refuse here and never read as an exit code."""
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    cmd = command_for(tree, rel)
    try:
        # cwd IS the issue tree: a test run from the caller's checkout would
        # exercise that checkout's code, not the file the break went into.
        p = subprocess.run(cmd, cwd=tree, capture_output=True, text=True,
                           timeout=_timeout(), env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Refuse(f"`{shown(cmd)}` timed out after {_timeout():.0f}s on the {phase} run")
    except OSError as exc:
        raise Refuse(f"`{shown(cmd)}` did not start on the {phase} run: {exc}")
    tail = (p.stdout + p.stderr).strip().splitlines()[-3:]
    return p.returncode, " | ".join(tail)[-400:]


def syntax_ok(path: Path, rel: str) -> None:
    """A break that does not parse makes every test that loads the file red,
    a holder or not. It must change behaviour, not crash the load."""
    if rel.endswith(".py"):
        try:
            compile(path.read_bytes(), rel, "exec")
        except (SyntaxError, ValueError) as exc:
            raise Refuse(f"the break leaves {rel} unparseable ({exc.__class__.__name__}); a holder "
                         "must fail on changed behaviour, not on a file that cannot load")
    elif rel.endswith((".sh", ".bash")):
        p = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        if p.returncode != 0:
            raise Refuse(f"the break leaves {rel} unparseable (bash -n exit {p.returncode}); a holder "
                         "must fail on changed behaviour, not on a file that cannot load")


def prove(tree: Path, f: dict[str, str]) -> str:
    files = set(git(tree, "ls-files", "-z").split("\0"))
    test, code = f["held-by"].strip(), f["break-file"].strip()
    # EXACT tracked paths, no bare-name lookup: the first version resolved an
    # ambiguous name to its first hit. Tracked, because an ignored file passes
    # the worker's clean-tree check (PR #1414 round 1).
    if test not in files or not TEST_NAME.search(test):
        raise Refuse(f"held-by {test!r} is not a test file git tracks at that path in the tree")
    if code not in files:
        raise Refuse(f"break-file {code!r} is not a file git tracks at that path in the tree")
    if code == test or TEST_NAME.search(code):
        raise Refuse(f"break-file {code} is a test; breaking the test proves nothing about the behaviour")
    if code.endswith(DOC_SUFFIXES) or code in DELIVERY_FILES:
        raise Refuse(f"break-file {code} is lesson text or its injector, which a delivery test holds for "
                     "every lesson at once; the break must be in the code that enforces this one")
    if git(tree, "status", "--porcelain", "--", code).strip():
        raise Refuse(f"break-file {code} already has uncommitted changes; the break needs a clean file")
    path = tree / code
    original = path.read_bytes()
    lines = original.decode("utf-8", errors="surrogateescape").split("\n")
    want = f["break-line"].strip()
    if not want:
        raise Refuse("break-line is empty; name the one existing line the break replaces")
    at = [i for i, line in enumerate(lines) if line.strip() == want]
    if len(at) != 1:
        raise Refuse(f"break-line matches {len(at)} lines of {code}; it must match exactly one")
    if f["break-with"].strip() == want:
        raise Refuse("break-with is the same line as break-line; that changes nothing")
    cmd = shown(command_for(tree, test))

    rc_green, tail_green = run(tree, test, "green")
    if rc_green != 0:
        raise Refuse(f"`{cmd}` exited {rc_green} before any break: {tail_green[-200:]}")
    old = lines[at[0]]
    broken = list(lines)
    broken[at[0]] = old[:len(old) - len(old.lstrip())] + f["break-with"].strip()
    refused = None
    try:
        path.write_bytes("\n".join(broken).encode("utf-8", errors="surrogateescape"))
        syntax_ok(path, code)
        rc_red, tail_red = run(tree, test, "broken")
    except Refuse as why:
        refused = why
    finally:
        path.write_bytes(original)
    # Checked on EVERY path out of the break, a refused one too: a tree left
    # broken would be the next run's starting code.
    if path.read_bytes() != original or git(tree, "status", "--porcelain", "--", code).strip():
        raise Refuse(f"{code} did not come back byte-identical after the break; the tree is not clean")
    if refused is not None:
        raise refused
    if rc_red == 0:
        raise Refuse(f"`{cmd}` stayed green (exit 0) with line {at[0] + 1} of {code} broken, so it does "
                     f"not hold that behaviour: {tail_red[-200:]}")
    return (f"Held check (ASK-7734), run by the worker in the issue tree. "
            f"Green: `{cmd}` exit 0. Output tail: {tail_green}. "
            f"Broken ({code} line {at[0] + 1}: `{want[:160]}` -> `{f['break-with'].strip()[:160]}`): "
            f"`{cmd}` exit {rc_red}. Output tail: {tail_red}. "
            f"Restored: {code} byte-identical, git status clean.")


def check(issue: str, picked: str, tree: Path, evidence: str) -> tuple[int, str]:
    text = ticket_text(picked, issue)
    if text is None or not is_lesson(text):
        return 0, ""
    if WONT_FIX.match(evidence):
        # The lesson DoR's second exit: "closes as won't-fix with a comment that
        # starts 'won't-fix:' and gives the reason". ASK-7645 closed that way on
        # 2026-12-22 under RULE-2026-11-13-A; a test is not what that exit owes.
        return 0, ""
    try:
        return 0, prove(tree, fields(evidence))
    except Refuse as why:
        return 1, f"{issue}: .sana-already-done refused, {why} (ASK-7734)"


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

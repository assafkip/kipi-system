#!/usr/bin/env python3
"""Is a refused commit the ticket's fault, or is the same test red on clean main (ASK-7814)?

The scar, 2026-12-22: 12 finished builds in 24 hours were refused by a test that also failed
on clean main. Nothing compared the two, so the worker charged the ticket, stashed the build,
picked the ticket again and paid for the same build again.
rca-paid-builds-on-a-red-base-2026-12-22.md has the counts.

Two callers:
  converge.sh      `refusal`, after a run ended on a refused commit. The failing tests are
                   run again on a clean tree of that repo's main. All red there, twice: the
                   ticket is held, its attempt is given back, and the test is named once.
  ticket_step0.py  held_line(), before any build. A held ticket waits for its test to turn
                   green, never for a clock: the test is run again when main moves, and at
                   most hourly when it does not (a test can read state outside the repo).

THE SAFE DIRECTION IS TODAY'S BEHAVIOUR. Anything unreadable here (no failing test named, a
timeout, a check that is not pytest, a change that edits the red test) is NOT base-red: the
ticket is charged as before. A flaky test must fail twice on main to excuse a refusal.

SAME FILES, NOT ONLY THE FAILING TEST. Chief's bots.probe test was green alone and red beside
test_bot_dirs.py, so a one-test replay would have blamed ticket and builder. The failing file
runs first (seconds); if it is green alone, the files the refusal listed run together.

The one writer of ~/.config/kipi/base-red.json.

CLI:  base_red.py refusal --issue ASK-n --repo CHECKOUT --refusal FILE
        exit 0 = base-red, already known; 10 = base-red, new (the caller alerts);
        exit 1 = not base-red or not readable. One line on stdout either way.
      base_red.py held --issue ASK-n
        exit 0 = this ticket is held, one line; exit 1 = not held. No test is run.
      base_red.py list
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RECHECK_S = 3600
REPLAY_TIMEOUT_S = int(os.environ.get("KIPI_BASE_RED_TIMEOUT") or 600)
RECHECK_TIMEOUT_S = 240  # inside the dispatcher's pick; the slowest real pair took 128 s
NEW, KNOWN, NOT_BASE_RED = 10, 0, 1

FAILED = re.compile(r"^\s*FAILED (\S+\.py)((?:::.*?)?)(?: - .*)?$")
# A collection/setup error names a .py file. An application log that merely
# starts with ERROR (for example "ERROR ordinary application diagnostic") is
# not a pytest error and must not disable a replayable FAILED node.
ERROR = re.compile(r"^\s*ERROR\s+\S+\.py(?:::\S+)?(?:\s+-.*)?\s*$")
# verify.sh's say() pads a short name to 28 columns. A suite may be one file, which
# verify.sh runs from the repo root, and its name ends in .py.
SUITE = re.compile(r"^  pytest:(\S+)(?: \([^)]*\))? +(ok|FAILED)\b")
LISTED = re.compile(r"^ {8}(\S*test_\S+\.py|\S+_test\.py)$")
CHECK = re.compile(r"^🥊 ([A-Za-z0-9_.-]{1,40})[: (]")
# A verify.sh refusal lists every failed check after "verify.sh FAILED (n/m): ".
# A pytest suite may be a directory, one file, or bare "pytest" for the root
# fallback, with an optional parenthesized note. Anything left after those
# names is a non-pytest check: not replayable.
VERIFY_FAILED = re.compile(r"^verify\.sh FAILED \(\d+/\d+\): (.*?)(?:; then the clock ended the run)?$")
PYTEST_SUITE_NAME = re.compile(r"\bpytest(?::(\S+))?(?:\s+\([^)]*\))?")
# run_check prints a failed non-pytest check as "  <name> ... FAILED"; pytest
# suite lines (including the root fallback's bare "pytest") are excluded here.
FAILED_CHECK = re.compile(r"^  (?!pytest(?::|\s+)).*?\S\s+FAILED\s*$")


def ledger_path() -> Path:
    state = os.environ.get("KIPI_STATE_DIR") or os.path.expanduser("~/.config/kipi")
    return Path(os.environ.get("KIPI_BASE_RED_LEDGER") or Path(state) / "base-red.json")


def read() -> dict:
    try:
        d = json.loads(ledger_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"tests": dict(d.get("tests") or {}), "held": dict(d.get("held") or {})}


@contextlib.contextmanager
def ledger():
    """Read, change, replace, under one lock. Never held across a test run."""
    p = ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_suffix(".lock"), "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        d = read()
        yield d
        tmp = p.with_suffix(f".tmp{os.getpid()}")
        tmp.write_text(json.dumps(d, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)


def _env() -> dict:
    # A hook's GIT_DIR would point the replay's git calls at the caller's repo.
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(repo, *args, timeout: int = 60) -> str | None:
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                           timeout=timeout, env=_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def main_ref(repo) -> str:
    return git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "origin/main"


def parse_refusal(text: str) -> list | None:
    """[{suite, failed: [node ids], listed: [files]}], or None when a check other than
    pytest refused, or no failing test is named."""
    lines = text.splitlines()
    # A non-pytest check failed beside pytest (mcp-denylist-namespaces, python syntax,
    # ...): the refusal is not replayable, even when its name has no colon for the
    # summary scan below.
    if any(FAILED_CHECK.match(line) for line in lines):
        return None
    # A collection ERROR has no FAILED node id to replay, so one failed test must
    # not make another suite's build-caused error look like a red base.
    if any(ERROR.match(line) for line in lines):
        return None
    checks = {m.group(1) for m in map(CHECK.match, lines) if m}
    if not checks or not checks <= {"pytest", "verify"}:
        return None
    failed_suites = []
    for line in lines:
        if line.startswith("verify.sh FAILED"):
            m = VERIFY_FAILED.match(line)
            if not m:
                return None
            rest = m.group(1)
            named = [s.group(1) or "." for s in PYTEST_SUITE_NAME.finditer(rest)]
            if not named or PYTEST_SUITE_NAME.sub("", rest).strip():
                return None
            failed_suites += named
    groups, listed, cur = {}, [], None
    for line in text.splitlines():
        s, l, f = SUITE.match(line), LISTED.match(line), FAILED.match(line)
        if s:
            name = s.group(1) or "."  # a file suite runs from the repo root
            cur = groups.setdefault(name, {"suite": "." if name.endswith(".py") else name, "failed": [], "listed": []}) \
                if s.group(2) == "FAILED" else None
            if cur is not None:
                cur["listed"] += [x for x in listed if x not in cur["listed"]]
            listed = []
        elif l:
            listed.append(l.group(1))
        elif f:
            if cur is None:  # a repo whose hook runs pytest at its root prints no suite line
                cur = groups.setdefault(".", {"suite": ".", "failed": [], "listed": listed})
            node = f.group(1) + f.group(2)
            if node not in cur["failed"]:
                cur["failed"].append(node)
    out = [g for g in groups.values() if g["failed"]]
    # verify.sh's summary names every failed suite. Match those names against
    # the groups' suite names, not their replay directories: every file-valued
    # suite runs from ".", so a set of replay directories would let one file's
    # red test hide another file suite's "no tests ran".
    if failed_suites:
        have = {name for name, g in groups.items() if g["failed"]}
        missing = set(failed_suites) - have
        if missing:
            return None
    return out or None


def changed_files(repo, issue: str) -> tuple[set | None, str]:
    """What the refused build changed (its branch plus its saved edits), and where they are.

    The worker no longer leaves refused edits in the shared stash (ASK-7872). It writes a
    parentless commit under refs/kipi/refused/<issue>/ and records the HEAD it built on in
    the message, so the diff is that commit against that HEAD, never the whole tree.
    """
    branch = f"sana/{issue.lower()}"
    kept = ""
    files = set((git(repo, "diff", "--name-only", f"{main_ref(repo)}...{branch}") or "").split("\n"))
    refs = (git(repo, "for-each-ref", "--sort=-refname", "--format=%(refname)",
                f"refs/kipi/refused/{issue}/") or "").splitlines()
    if refs:
        kept = refs[0]
        msg = git(repo, "show", "-s", "--format=%B", kept)
        base = re.search(r"\bbuilt on ([0-9a-f]{7,64})\b", msg or "")
        changed = git(repo, "diff", "--name-only", f"{base.group(1)}..{kept}") if base else None
        if changed is None:
            return None, kept
        files |= set(changed.split("\n"))
    else:
        # Older workers left them in the shared stash; a stale one is still evidence.
        for row in (git(repo, "stash", "list", "--format=%H %gs") or "").split("\n"):
            if f"{issue}: pre-commit refusal" in row:
                kept = row.split()[0]
                files |= set((git(repo, "stash", "show", "--include-untracked", "--name-only", kept) or "").split("\n"))
                break
    files.discard("")
    return (files or None), kept


def _python(repo) -> str:
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    venv = str(Path(common).parent / ".venv" / "bin" / "python") if common else ""
    for c in (os.environ.get("KIPI_VERIFY_PYTHON"), venv, shutil.which("python3"), "/opt/homebrew/bin/python3"):
        if c and os.access(c, os.X_OK) and subprocess.run(
                [c, "-c", "import pytest"], capture_output=True, timeout=60).returncode == 0:
            return c
    return ""


@contextlib.contextmanager
def clean_tree(repo):
    """A throwaway detached worktree of the repo's main, or None. Removed on the way out."""
    root = Path(tempfile.mkdtemp(prefix="base-red-"))
    tree = root / "t"
    made = git(repo, "worktree", "add", "-q", "--detach", str(tree), main_ref(repo), timeout=300)
    try:
        yield tree if made is not None else None
    finally:
        if made is not None:
            git(repo, "worktree", "remove", "--force", str(tree), timeout=300)
        with contextlib.suppress(OSError):
            root.rmdir()


def _resolve(tree: Path, suite: str, rel: str) -> str:
    """Chief lists test files by name and reports them under tests/."""
    for c in (rel, f"tests/{rel}"):
        if (tree / suite / c).is_file():
            return c
    return ""


def run_files(repo, tree: Path, suite: str, files: list, timeout: int = REPLAY_TIMEOUT_S) -> set | None:
    """The node ids that failed, or None when the run says nothing readable."""
    py = _python(repo)
    files = [f for f in dict.fromkeys(_resolve(tree, suite, x) for x in files) if f]
    if not py or not files:
        return None
    env = dict(_env(), PYTHONDONTWRITEBYTECODE="1")
    try:
        p = subprocess.run([py, "-m", "pytest", "-q", "--no-header", "--tb=no", "-p", "no:cacheprovider", *files],
                           cwd=tree / suite, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode not in (0, 1):
        return None
    got = {m.group(1) + m.group(2) for m in map(FAILED.match, p.stdout.splitlines()) if m}
    return got if (p.returncode == 1) == bool(got) else None


def red_on_main(repo, group: dict) -> tuple[bool, list]:
    """(every failing test failed twice on clean main, the files that show it)."""
    want = set(group["failed"])
    alone = list(dict.fromkeys(n.split("::", 1)[0] for n in group["failed"]))
    with clean_tree(repo) as tree:
        if tree is None:
            return False, []
        for files in (alone, list(dict.fromkeys(group["listed"] + alone))):
            first = run_files(repo, tree, group["suite"], files)
            if first is not None and want <= first:
                again = run_files(repo, tree, group["suite"], files)
                return (again is not None and want <= again), files
            if set(files) == set(alone) and not group["listed"]:
                break
    return False, []


def refusal(issue: str, repo: str, text: str, now: float | None = None) -> tuple[int, str]:
    now = time.time() if now is None else now
    groups = parse_refusal(text)
    if not groups:
        return NOT_BASE_RED, f"{issue}: base check: the refusal names no failing test that can be replayed; charged as before"
    changed, kept = changed_files(repo, issue)
    if changed is None:
        return NOT_BASE_RED, f"{issue}: base check: the refused build's changed files could not be read; charged as before"
    rows = {}
    for g in groups:
        paths = {os.path.normpath(os.path.join(g["suite"], n.split("::", 1)[0])) for n in g["failed"]}
        if paths & changed:
            return NOT_BASE_RED, f"{issue}: base check: the build edits the failing test file ({sorted(paths & changed)[0]}); charged as before"
        ok, files = red_on_main(repo, g)
        if not ok:
            return NOT_BASE_RED, f"{issue}: base check: {g['failed'][0]} is not red on clean main; the refusal is this build's"
        name = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or repo).parent
        rows[f"{name.name}|{g['suite']}|{'|'.join(sorted(g['failed']))}"] = {
            "repo": str(name), "suite": g["suite"], "failed": sorted(g["failed"]), "files": files,
            "head": git(repo, "rev-parse", main_ref(repo)) or "", "checked_at": now}
    with ledger() as d:
        new = [k for k in rows if k not in d["tests"]]
        for k, v in rows.items():
            d["tests"][k] = dict(v, red_since=(d["tests"].get(k) or v).get("red_since", now))
        d["held"][issue] = {"tests": sorted(rows), "at": now, "kept": kept}
    said = "; ".join(f"{Path(r['repo']).name} {os.path.normpath(os.path.join(r['suite'], r['failed'][0]))}" for r in rows.values())
    kept_at = kept if kept.startswith("refs/") else kept[:12]
    return (NEW if new else KNOWN), (
        f"base-red: {said} fails on clean main, twice. {issue} is held with no attempt charged until it is green; "
        f"its build is kept at {kept_at or 'none'}")


def still_red(key: str, now: float) -> bool | None:
    """Run one known-red test again when main moved or the last look is an hour old.
    Green removes it, and every hold it was the last reason for. So does a run that cannot
    be read: the ticket is built and a next refusal asks again, so a hung test costs one
    look and never holds the fleet. None = git could not name main."""
    row = read()["tests"].get(key)
    if not row:
        return False
    git(row["repo"], "fetch", "-q", "origin", timeout=60)
    head = git(row["repo"], "rev-parse", main_ref(row["repo"]))
    if head is None:
        return None
    if head == row["head"] and now - row["checked_at"] < RECHECK_S:
        return True
    with clean_tree(row["repo"]) as tree:
        got = run_files(row["repo"], tree, row["suite"], row["files"], RECHECK_TIMEOUT_S) if tree else None
    # ALL of them, as when the hold was made (PR #1482 round 1). A result that changed is not
    # the evidence this hold rests on: build it, and a next refusal names what is red now.
    red = got is not None and set(row["failed"]) <= got
    with ledger() as d:
        if red:
            if key in d["tests"]:
                d["tests"][key].update(head=head, checked_at=now)
        else:
            d["tests"].pop(key, None)
            for issue in list(d["held"]):
                left = [t for t in d["held"][issue]["tests"] if t != key]
                if left:
                    d["held"][issue]["tests"] = left
                else:
                    del d["held"][issue]
    return red


def held_line(issue: str, now: float | None = None) -> str:
    """Why this ticket waits, or "" to build it. An answer that cannot be had lets it build:
    a broken check must never hold the fleet."""
    now = time.time() if now is None else now
    for key in (read()["held"].get(issue) or {}).get("tests", []):
        if still_red(key, now):
            repo, suite, node = key.split("|", 2)
            return (f"step 0 {issue}: HELD, not built: {repo} {os.path.normpath(os.path.join(suite, node.split('|')[0]))}"
                    "is red on clean main, so the commit check would refuse this build too (base_red.py; "
                    "it runs that test again when main moves and releases the ticket when it is green)")
    return ""


def held_refusal(issue: str) -> str:
    """Why converge must not charge this ticket this round, or "" when it is not held.

    Read-only: no test runs. The hold was made from two red runs on clean main, and
    ticket_step0.py is what skips the worker on a later dispatch, so converge reads
    the same ledger rather than this round's refusal file (which a step-0 skip never
    writes).
    """
    row = read()["held"].get(issue)
    if not row or not row.get("tests"):
        return ""
    first = str(row["tests"][0]).split("|")
    repo = first[0] if first else "?"
    suite = first[1] if len(first) > 1 else "."
    node = first[2] if len(first) > 2 else ""
    where = os.path.normpath(os.path.join(suite, node)) if node else suite
    kept = str(row.get("kept") or "")
    kept_at = kept if kept.startswith("refs/") else kept[:12]
    return (f"base-red: {repo} {where} is red on clean main, twice; {issue} is held with no attempt charged until it is green; "
            f"its build is kept at {kept_at or 'none'}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="is a refused commit red on clean main too")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refusal")
    r.add_argument("--issue", required=True)
    r.add_argument("--repo", required=True)
    r.add_argument("--refusal", required=True)
    h = sub.add_parser("held")
    h.add_argument("--issue", required=True)
    sub.add_parser("list")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        print(json.dumps(read(), indent=1, sort_keys=True))
        return 0
    if a.cmd == "held":
        line = held_refusal(a.issue)
        if line:
            print(line)
            return 0
        return 1
    try:
        text = Path(a.refusal).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"{a.issue}: base check: no refusal output to read ({exc.strerror}); charged as before")
        return NOT_BASE_RED
    rc, line = refusal(a.issue, a.repo, text)
    print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())

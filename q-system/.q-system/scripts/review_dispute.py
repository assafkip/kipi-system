#!/usr/bin/env python3
"""Settle a disputed review finding with a test on the finding's own input.

The builder of a rework writes the claim beside the review record (see
linear-worker.sh). cap-ladder.py calls this script with that claim, the PR's
checkout and the review directory. For each claim:

  * write the claim's optional test files into a throwaway worktree of the head;
  * run the test. Green, then apply the break and run it again;
  * green then red is a false finding, and review-rounds.strike gives the round
    back. Red without the break is true. Green with the break, an unusable test,
    or a bad path settles nothing.

The PR checkout itself is never used. The worktree is removed on every exit.
This script writes no verdict, status or ticket.
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEST_TIMEOUT_S = 300
CANNOT_RUN = {5, 126, 127}
BREAK_TEST_WHY = "the break must change the code under review, not a test"


def _rounds():
    spec = importlib.util.spec_from_file_location("review_rounds_dispute", HERE / "review-rounds.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _inside(root: str, rel: str) -> bool:
    """True for a repo-relative path that stays inside root."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        return False
    if rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        return False
    parts = Path(rel).parts
    if any(part in ("..", ".git", ".claude") for part in parts):
        return False
    root_real = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root_real, rel))
    try:
        if os.path.commonpath([root_real, full]) != root_real:
            return False
    except ValueError:
        return False
    return True


def _is_test_path(rel: str) -> bool:
    """True for a path the break may not use as its proof."""
    parts = Path(rel).parts
    if any(part in ("test", "tests", "fixtures") for part in parts[:-1]):
        return True
    name = parts[-1] if parts else ""
    return (name.startswith("test_") or name.startswith("test-")
            or name.endswith("_test.py"))


def _tracked_at_head(worktree: str, head: str, rel: str) -> bool:
    """True only for a file in the head commit, not a test the claim wrote."""
    try:
        proc = subprocess.run(["git", "-C", worktree, "ls-tree", "-r", "--name-only",
                               head, "--", rel],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and rel in proc.stdout.splitlines()


def _test_env(tmp: str) -> dict:
    home = os.path.join(tmp, "home")
    os.makedirs(home, exist_ok=True)
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": home,
            "TMPDIR": tmp,
            "LANG": os.environ.get("LANG", "C.UTF-8")}


def _run_test(command: str, cwd: str, env: dict) -> tuple[int, bool, str]:
    """(exit, timed_out, output). The command gets its own process group."""
    try:
        proc = subprocess.Popen(command, shell=True, cwd=cwd, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, stdin=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError as exc:
        return 127, False, str(exc)
    try:
        out, _ = proc.communicate(timeout=TEST_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass
        out, _ = proc.communicate()
        return 124, True, out or ""
    return proc.returncode, False, out or ""


def _result(finding, outcome: str, why: str) -> dict:
    return {"finding": finding if isinstance(finding, str) else "",
            "outcome": outcome, "why": why}


def _cannot_run(rc: int, timed_out: bool) -> str:
    if timed_out:
        return "timeout"
    if rc == 5:
        return "pytest collected no tests"
    return f"exit {rc}"


def _break_syntax_problem(path: str, rel: str) -> str:
    """Why the applied break cannot be run, or "" for a parseable file."""
    if rel.endswith(".py"):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                ast.parse(fh.read(), filename=rel)
        except SyntaxError as exc:
            return f"the break leaves {rel} with invalid Python syntax: {exc.msg}"
        except (OSError, ValueError) as exc:
            return f"the break in {rel} could not be parsed: {exc}"
    elif rel.endswith(".sh"):
        try:
            proc = subprocess.run(["bash", "-n", path], capture_output=True,
                                  text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"bash -n could not check {rel}: {exc}"
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()[:160]
            return f"bash -n refuses the broken shell file {rel}: {detail}"
    return ""


def _settle_one(claim: dict, worktree: str, tmp: str, reviews: str,
                slug: str, pr: str, review: str, head: str) -> dict:
    if not isinstance(claim, dict):
        return _result("", "unsettled", "claim is not an object")
    finding = claim.get("finding")
    rr = _rounds()
    open_now = rr.open_blocking(reviews, slug, review)
    if not isinstance(finding, str) or finding not in open_now:
        return _result(finding, "unsettled", "no such open finding")
    command = claim.get("test")
    if not isinstance(command, str) or not command.strip():
        return _result(finding, "unsettled", "the claim has no test command")
    test_files = claim.get("test_files", {})
    if test_files is None:
        test_files = {}
    if not isinstance(test_files, dict):
        return _result(finding, "unsettled", "test_files is not an object")
    brk = claim.get("break")
    if not isinstance(brk, dict):
        return _result(finding, "unsettled", "the claim has no break")
    break_file = brk.get("file")
    anchor = brk.get("anchor")
    replacement = brk.get("replacement")
    if not isinstance(anchor, str) or not isinstance(replacement, str):
        return _result(finding, "unsettled", "the break needs an anchor and a replacement")
    for rel, content in test_files.items():
        if not _inside(worktree, rel) or not isinstance(content, str):
            return _result(finding, "unsettled", f"test_files path is outside the worktree: {rel}")
    if not _inside(worktree, break_file):
        return _result(finding, "unsettled", "break.file is outside the worktree")
    break_file = os.path.normpath(break_file)
    test_keys = {os.path.normpath(rel) for rel in test_files}
    if break_file in test_keys or _is_test_path(break_file) \
            or not _tracked_at_head(worktree, head, break_file):
        return _result(finding, "unsettled", BREAK_TEST_WHY)

    env = _test_env(tmp)
    for rel, content in test_files.items():
        target = os.path.join(worktree, rel)
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(content)
        except OSError as exc:
            return _result(finding, "unsettled", f"a test file could not be written: {exc}")
    rc, timed_out, _out = _run_test(command, worktree, env)
    if timed_out or rc in CANNOT_RUN:
        return _result(finding, "unsettled", f"the test cannot run: {_cannot_run(rc, timed_out)}")
    if rc == 1:
        return _result(finding, "true",
                       f"the test failed without the break (exit {rc}); the finding stays")
    if rc != 0:
        return _result(finding, "unsettled",
                       f"the test cannot run: {_cannot_run(rc, timed_out)}")
    target = os.path.join(worktree, break_file)
    try:
        with open(target, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return _result(finding, "unsettled", "the break file is missing")
    if not anchor or text.count(anchor) != 1:
        return _result(finding, "unsettled",
                       f"the break anchor occurs {text.count(anchor)} times, not once")
    try:
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text.replace(anchor, replacement, 1))
    except OSError as exc:
        return _result(finding, "unsettled", f"the break could not be applied: {exc}")
    problem = _break_syntax_problem(target, break_file)
    if problem:
        return _result(finding, "unsettled", problem)
    rc, timed_out, _out = _run_test(command, worktree, env)
    if timed_out or rc in CANNOT_RUN:
        return _result(finding, "unsettled",
                       f"the test cannot run after the break: {_cannot_run(rc, timed_out)}")
    if rc == 0:
        return _result(finding, "unsettled", "the test stayed green with the break")
    if rc != 1:
        return _result(finding, "unsettled",
                       f"the test exited {rc} with the break; only exit 1 is red")
    evidence = json.dumps({"test": command, "without_break": 0, "with_break": rc},
                          sort_keys=True)[:300]
    try:
        rr.strike(reviews, slug, pr, review, head, finding, evidence)
    except Exception as exc:  # noqa: BLE001 - an unwritable strike settles nothing
        return _result(finding, "unsettled", f"the strike could not be recorded: {exc}")
    return _result(finding, "false",
                   f"the test exited 0, then {rc} with the break: {command}")


def _add_worktree(repo: str, worktree: str, head: str) -> bool:
    try:
        proc = subprocess.run(["git", "-C", repo, "worktree", "add", "--detach",
                               worktree, head], capture_output=True, text=True,
                              timeout=120)
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _drop_worktree(repo: str, worktree: str) -> None:
    for args in (["worktree", "remove", "--force", worktree], ["worktree", "prune"]):
        try:
            subprocess.run(["git", "-C", repo, *args], capture_output=True,
                           text=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            pass


def settle(repo: str, reviews: str, claim_path: str) -> dict:
    try:
        with open(claim_path, encoding="utf-8") as fh:
            claim = json.load(fh)
    except (OSError, ValueError):
        claim = {}
    if not isinstance(claim, dict):
        claim = {}
    head = str(claim.get("head") or "")
    claims = claim.get("claims")
    if not isinstance(claims, list):
        claims = []
    slug = str(claim.get("slug") or "")
    pr = str(claim.get("pr") or "")
    review = str(claim.get("review") or "")
    tmp = tempfile.mkdtemp(prefix="review-dispute-")
    results = []
    try:
        for index, item in enumerate(claims):
            if not isinstance(item, dict):
                results.append(_result("", "unsettled", "claim is not an object"))
                continue
            claim_tmp = os.path.join(tmp, f"claim-{index}")
            os.makedirs(claim_tmp, exist_ok=True)
            worktree = os.path.join(claim_tmp, "worktree")
            made = bool(head) and _add_worktree(repo, worktree, head)
            try:
                if not made:
                    results.append(_result(item.get("finding") if isinstance(item, dict) else "",
                                           "unsettled",
                                           "the worktree of the head could not be created"))
                else:
                    results.append(_settle_one(item, worktree, claim_tmp, reviews,
                                               slug, pr, review, head))
            finally:
                _drop_worktree(repo, worktree)
                shutil.rmtree(claim_tmp, ignore_errors=True)
        return {"head": head, "results": results}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("settle")
    p.add_argument("--repo", required=True)
    p.add_argument("--reviews", required=True)
    p.add_argument("--claim", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "settle":
        out = settle(args.repo, args.reviews, args.claim)
        print(json.dumps(out, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

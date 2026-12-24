#!/usr/bin/env python3
"""Does GitHub test this branch again before it can reach main? (ASK-7719)

Usage: tests_on_github.py [--repo DIR] [--branch NAME] [--rev SHA]

WHY. A one-line PR on 2026-12-23 waited 8 minutes in the commit check, 5.5 minutes in
the push check and 25 minutes on GitHub, and GitHub found the two failures the local
runs had not. Eight commits stood in line for the one machine lock. Founder, the same
day: "Shouldn't that not happen because they shouldn't have as many tests?"

Exit 0: yes. One line per entry of the repo's `.tests-on-github` whose check GitHub
requires right now: "<entry>\\t<check>\\t<marker or ->". verify.sh --staged and
prepush-capability-gate.sh leave those tests to GitHub.
Exit 1: no, or not known. The reason is on stderr and the tests run here. Each doubt
ends here: no declaration, a detached HEAD, a commit on the default branch, a remote
that is not GitHub, no gh, no answer, a check that binds only some people.

NO CACHE, on purpose. A remembered "protected" would skip tests after somebody took
the protection away. One call took 0.9 s at load 45.

The declaration is read from the index (or from --rev), never from the working tree:
the commit being made is what has to carry it.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys

DECLARATION = ".tests-on-github"
GH_TIMEOUT_S = 15


class RunHere(Exception):
    """The tests run on this machine; the message says why."""


def _git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def declared(repo, rev=""):
    rows = []
    for line in _git(repo, "show", "%s:%s" % (rev, DECLARATION)).splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) in (2, 3):
            rows.append((parts[1], parts[0], parts[2] if len(parts) == 3 else "-"))
    if not rows:
        raise RunHere("no %s in this commit" % DECLARATION)
    return rows


def default_branch(repo):
    ref = _git(repo, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    return ref.split("/", 1)[1] if "/" in ref else "main"


def required_checks(repo, branch):
    """The checks GitHub requires of everyone before `branch` moves."""
    url = _git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    if not m:
        raise RunHere("origin is not a GitHub repo")
    gh = shutil.which("gh") or shutil.which("gh", path="/opt/homebrew/bin:/usr/local/bin")
    if not gh:
        raise RunHere("gh is not installed")
    try:
        r = subprocess.run([gh, "api", "repos/%s/branches/%s" % (m.group(1), branch)],
                           capture_output=True, text=True, timeout=GH_TIMEOUT_S)
        if r.returncode != 0:
            raise RunHere("GitHub did not answer for %s" % branch)
        checks = (json.loads(r.stdout).get("protection") or {}).get("required_status_checks") or {}
        # "non_admins" lets the owner's own token merge past a red check, and every
        # agent here pushes with the owner's token.
        if checks.get("enforcement_level") != "everyone":
            raise RunHere("%s has no check that binds everyone" % branch)
        return set(checks.get("contexts") or [])
    except (subprocess.TimeoutExpired, OSError, ValueError, AttributeError) as e:
        raise RunHere("GitHub's answer could not be read (%s)" % type(e).__name__)


def answer(repo, branch="", rev=""):
    rows = declared(repo, rev)
    branch = branch or _git(repo, "symbolic-ref", "-q", "--short", "HEAD")
    if not branch:
        raise RunHere("detached HEAD, so no branch to look up")
    base = default_branch(repo)
    if branch in (base, "main", "master"):
        raise RunHere("a commit on %s goes there directly" % branch)
    required = required_checks(repo, base)
    rows = [r for r in rows if r[1] in required]
    if not rows:
        raise RunHere("%s requires none of the declared checks" % base)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--branch", default="")
    ap.add_argument("--rev", default="")
    a = ap.parse_args(argv)
    try:
        rows = answer(a.repo, a.branch, a.rev)
    except RunHere as e:
        print("tests run on this machine: %s" % e, file=sys.stderr)
        return 1
    for row in rows:
        print("\t".join(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())

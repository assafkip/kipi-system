#!/usr/bin/env python3
"""pr_open_work.py -- one answer for "may a Done ticket's open PR close?".

other_tickets reads the ASK ids a title names. holds_work answers whether merging
the PR would change the base. Every failure to tell means the PR holds work: a PR
is never closed on a guess. The CLI is what linear-worker.sh and pr-owner.py use.
"""
import re
import subprocess
import sys

TIMEOUT_S = 120
_ID = re.compile(r"(?<![A-Za-z0-9])ASK-(\d+)(?!\d)", re.IGNORECASE)


def other_tickets(title, ticket):
    """ASK ids in the title, in order, without repeats, unless ticket is one of them."""
    ids = []
    for match in _ID.finditer(title or ""):
        ident = "ASK-" + match.group(1)
        if ident not in ids:
            ids.append(ident)
    if (ticket or "").strip().upper() in ids:
        return []
    return ids


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=TIMEOUT_S)


def holds_work(repo, number, base, head=""):
    """True when merging the PR would change origin/base, or when that cannot be told."""
    try:
        if not repo or not number or not base:
            return True
        pulled = _git(repo, "fetch", "--quiet", "origin", "refs/pull/%s/head" % number)
        if pulled.returncode != 0:
            return True
        tip = (head or "").strip()
        if not tip:
            got = _git(repo, "rev-parse", "FETCH_HEAD")
            if got.returncode != 0:
                return True
            tip = got.stdout.strip()
        if not tip:
            return True
        fetched = _git(repo, "fetch", "--quiet", "origin", str(base))
        if fetched.returncode != 0:
            return True
        base_tree = _git(repo, "rev-parse", "origin/%s^{tree}" % base)
        if base_tree.returncode != 0:
            return True
        tree = base_tree.stdout.strip()
        if not tree:
            return True
        merged = _git(repo, "merge-tree", "--write-tree", "origin/%s" % base, tip)
        lines = merged.stdout.splitlines()
        first = lines[0] if lines else ""
        if merged.returncode == 0 and first == tree:
            return False
        return True
    except Exception:
        return True


def _work(args):
    try:
        holds = holds_work(args[0], args[1], args[2], args[3] if len(args) > 3 else "")
    except Exception as exc:
        print("WARN pr_open_work: could not tell, treating the PR as holding work: %s" % exc,
              file=sys.stderr)
        return 0
    return 0 if holds else 1


def _other(args):
    try:
        ids = other_tickets(args[1], args[0])
    except Exception as exc:
        print("WARN pr_open_work: could not read the title: %s" % exc, file=sys.stderr)
        return 1
    if not ids:
        return 1
    sys.stdout.write(" ".join(ids) + "\n")
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "work" and len(args) in (4, 5):
        return _work(args[1:])
    if args and args[0] == "other" and len(args) == 3:
        return _other(args[1:])
    print("usage: pr_open_work.py work <repo> <n> <base> [head] | other <ticket> <title>",
          file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main())
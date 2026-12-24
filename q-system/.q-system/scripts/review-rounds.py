#!/usr/bin/env python3
"""review-rounds.py: the round count keyed by the WORK, and the one way past the cap (ASK-6627).

Founder asked 2026-12-15 whether an agent could still bypass the review limits. Two ways
were measured the same day:

  * The count was per PR. A successor PR for the same work started at 0. The reopen check
    only looks for a `.round-cap-*` marker on a CLOSED sibling, and an agent renamed that
    marker to `.overridden-*`, so the check saw nothing.
  * KIPI_REVIEW_MAX_ROUNDS=4 in an agent's shell raised the cap for any PR.

WHAT THIS DOES.
  record  appends one row per usable round to `.work-rounds.jsonl` (issue id, head branch,
          PR, review file). pr-review-agent.sh is the writer, after its record is written.
  count   usable rounds already spent on this WORK: rows whose issue id OR head branch match.
          A successor PR for the same issue or branch inherits the count; renaming a marker
          changes nothing here, because no marker is read.
  allow   the round limit for this call: 3, or prior+1 when the cap-ladder wrote a raise
          once (a one-shot token) and the ladder's own log holds the same row.
          There is no env var and no flag for it.
  raise   written by cap-ladder.py only: `.round-raise-<slug>-pr-<n>` plus the same row in
          the ladder's `raises.jsonl`.

HONEST LIMIT. These are files the same unix user can write. The PreToolUse guard
(pretool-review-cap-ledger-guard.py) refuses an agent's Write, Edit or Bash write to them,
and a raise is honoured only when the ladder's own log holds the identical row, so a
forged raise needs two guarded files that agree. A deliberate forger
with a raw shell outside the hook is outside what a file can stop.
"""
import argparse
import json
import os
import re
import sys
import tempfile

DEFAULT_MAX = 3
LEDGER = ".work-rounds.jsonl"


def had_tools(rec: dict):
    """Could the reviewer behind this record open and run the code? True, False, or None when
    nothing names him. THE ONE ANSWER, for a verdict record and for a row of the round ledger.

    `tools` says it: pr-review-agent.sh writes it with every review since 2026-12-24. A record
    from before has no such field. A bedrock seat reads a text-only change with no tools and a
    change with code in a shell, under one name. Line 1 of its review, written by
    bedrock_review.py and not by the model, says how many commands it ran.
    Scar: cap-ladder.py went by the name, so Kimi's reads of PRs 1508 and 1595 were "could not
    finish", and each would have been bought again.
    """
    if isinstance(rec.get("tools"), bool):
        return rec["tools"]
    by = str(rec.get("reviewed_by") or "")
    if not by.startswith("bedrock:"):
        return True if by else None
    try:
        with open(str(rec.get("review") or ""), encoding="utf-8", errors="replace") as fh:
            ran = re.match(r"bedrock_review: \S+ ran ([0-9]+) commands", fh.readline())
    except OSError:
        return False
    return bool(ran) and int(ran.group(1)) > 0


def _key(slug: str) -> str:
    return slug.replace("/", "_")


def raise_path(d: str, slug: str, pr: str) -> str:
    return os.path.join(d, f".round-raise-{_key(slug)}-pr-{pr}")


def _rows(d: str) -> list:
    out = []
    try:
        with open(os.path.join(d, LEDGER), encoding="utf-8") as fh:
            for raw in fh:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        pass
    return out


def _ancestor(repo: str, old: str, new: str, base: str = "", pr: str = "") -> bool:
    """True when the round's head commit `old` is the SAME WORK as the PR whose head is `new`.

    Three outcomes, in this order (ASK-7106; PR #1231 was refused as a reopen of capped #1201):
      * `old` is already an ancestor of `base` (the base branch tip): its work merged, so it is
        in every fresh PR's history and says nothing about this one. Not the same work.
      * `old` is an ancestor of `new`: the capped commits are carried. Same work.
      * `old` is not in this repo: fetch refs/pull/<pr>/head once (unless
        KIPI_REVIEW_LOCAL_DIFF_NO_FETCH=1) and test again. Still unknown stays True: a count that
        cannot prove the work is new keeps the round, the safe side for a cap.
    """
    if not (repo and old and new):
        return True
    import subprocess

    def _have() -> bool:
        return subprocess.run(["git", "-C", repo, "cat-file", "-e", f"{old}^{{commit}}"],
                              capture_output=True).returncode == 0
    try:
        if not _have():
            if pr and os.environ.get("KIPI_REVIEW_LOCAL_DIFF_NO_FETCH") != "1":
                subprocess.run(["git", "-C", repo, "fetch", "-q", "origin", f"refs/pull/{pr}/head"],
                               capture_output=True)
            if not _have():
                return True
        if base and subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", old, base],
                                   capture_output=True).returncode == 0:
            return False
        return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", old, new],
                              capture_output=True).returncode == 0
    except OSError:
        return True


def _squash_merged(repo: str, base: str, pr: str) -> bool:
    """True when `pr` was squash-merged into `base` and that merge still stands.

    A squash leaves none of the PR's commits on the base branch, so _ancestor() can not see it.
    PR #1590 was built on #1568. After #1568 was merged, its 3 rounds counted as #1590's, which
    nobody had read: refused at the cap, split into 4 tickets and closed (2026-12-23).
    GitHub ends the squash subject in "(#<pr>)". The newest commit that lands, reverts or
    reapplies the PR decides: a reverted PR is open work again and its rounds count again.
    PR #889 has its own title and names the reverted PRs only in its body, so those body decision
    lines must be read too.
    """
    if not (repo and base and pr):
        return False
    import subprocess

    tag = f"(#{pr})"
    try:
        log = subprocess.run(
            ["git", "-C", repo, "log", base, "--fixed-strings", f"--grep={tag}", "--format=%B%x00"],
            capture_output=True, text=True)
    except OSError:
        return False
    if log.returncode != 0:
        return False
    for message in log.stdout.split("\0"):
        lines = message.strip("\n").splitlines()
        decision = None
        for n, raw in enumerate(lines):
            line = raw[2:] if raw.startswith("* ") else raw
            undo = re.match(r'((?:(?:Revert|Reapply) ")+).*' + re.escape(tag) + '"', line)
            if undo:
                decision = undo.group(1).count("Revert") % 2 == 0
            elif n == 0 and line.endswith(tag):
                decision = True
        if decision is not None:
            return decision
    return False


def count(d: str, slug: str, issue: str, branch: str, head: str = "", repo: str = "", base: str = "") -> int:
    """Usable rounds spent on this work.

    SAME BRANCH always counts. SAME ISSUE ON ANOTHER BRANCH counts only when the round's head
    commit is part of this PR's history: a second PR on one ticket (PR #1223 on ASK-2551, after
    #1201 capped) is new work, while a successor that carries the capped commits is the same
    work. Limit: the same diff re-made as fresh commits on a new branch has no shared history
    and reads as new; the reviewer's own diff check is what sees that.

    A MERGED PR's rounds count for no later PR, stacked on it or on its reused branch
    (_squash_merged). That needs the base branch: without `base` every row counts as before.
    """
    seen = set()
    merged = {}
    for r in _rows(d):
        if r.get("slug") != slug:
            continue
        same_branch = bool(branch) and r.get("branch") == branch
        same_issue = (bool(issue) and r.get("issue") == issue and not same_branch
                      and (not head or _ancestor(repo, r.get("head") or "", head, base, str(r.get("pr") or ""))))
        if same_issue or same_branch:
            n = str(r.get("pr") or "")
            if n not in merged:
                merged[n] = _squash_merged(repo, base, n)
            if merged[n]:
                continue
            # One row per review file: a replayed append is not a second round.
            seen.add(r.get("review") or json.dumps(r, sort_keys=True))
    return len(seen)


def record(d: str, slug: str, pr: str, issue: str, branch: str, review: str, head: str = "",
           tools: str = "") -> None:
    os.makedirs(d, exist_ok=True)
    row = {"slug": slug, "pr": int(pr), "issue": issue, "branch": branch,
           "review": os.path.basename(review), "head": head}
    if tools in ("0", "1"):
        row["tools"] = tools == "1"
    # One short line in one O_APPEND write: the reviewer is the only writer.
    fd = os.open(os.path.join(d, LEDGER), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(row, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)


def write_raise(d: str, slug: str, pr: str, at: str, ladder_log: str) -> str:
    """The ladder's raise: the file the reviewer reads AND a row in the ladder's own log.

    A ONE-SHOT TOKEN, not a round number (PR #1225 round 1, major): the ladder used to write the
    round it expected, computed from its own count, and a count that differed from the
    reviewer's by one head or branch wrote a raise the reviewer ignored while the ladder spent
    its delta shot. The reviewer now grants one round beyond ITS OWN count, once per `at`.
    Two records, both written here and both on the guarded path list; the reviewer needs the
    pair to agree.
    """
    os.makedirs(d, exist_ok=True)
    os.makedirs(os.path.dirname(ladder_log), exist_ok=True)
    row = {"by": "cap-ladder.py", "slug": slug, "pr": int(pr), "at": at}
    fd = os.open(ladder_log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(row, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)
    path = raise_path(d, slug, pr)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".round-raise-tmp-")
    with os.fdopen(fd, "w") as fh:
        json.dump(row, fh)
    os.replace(tmp, path)
    return path


USED = ".raise-used.jsonl"


def _used(d: str) -> set:
    out = set()
    try:
        with open(os.path.join(d, USED), encoding="utf-8") as fh:
            for raw in fh:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.add((r.get("slug"), str(r.get("pr")), r.get("at")))
    except OSError:
        pass
    return out


def consume(d: str, slug: str, pr: str) -> None:
    """Spend the raise: called by the reviewer once a usable round has run on it."""
    try:
        with open(raise_path(d, slug, pr), encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return
    if not isinstance(rec, dict) or not rec.get("at"):
        return
    fd = os.open(os.path.join(d, USED), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps({"slug": slug, "pr": int(pr), "at": rec["at"]}, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)


def _ladder_names(log_path: str, rec: dict) -> bool:
    """True when the ladder's own log holds the same raise row as the file."""
    try:
        with open(log_path, encoding="utf-8") as fh:
            for raw in fh:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict) and r == rec and rec.get("at"):
                    return True
    except OSError:
        pass
    return False


def allow(d: str, slug: str, pr: str, prior: int, ladder_log: str) -> int:
    """3, or prior+1 when a ladder raise for this PR is unspent and the ladder's log agrees."""
    try:
        with open(raise_path(d, slug, pr), encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return DEFAULT_MAX
    if not isinstance(rec, dict) or rec.get("by") != "cap-ladder.py":
        return DEFAULT_MAX
    if rec.get("slug") != slug or str(rec.get("pr")) != str(pr) or not rec.get("at"):
        return DEFAULT_MAX
    if (slug, str(pr), rec["at"]) in _used(d):
        return DEFAULT_MAX
    if not _ladder_names(ladder_log, rec):
        return DEFAULT_MAX
    return max(DEFAULT_MAX, prior + 1)


def main(argv: list) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("tools")      # 1, 0, or an empty line for not known
    p.add_argument("--by", required=True)
    p.add_argument("--review", required=True)
    for name in ("count", "record", "allow", "raise", "consume"):
        p = sub.add_parser(name)
        p.add_argument("--dir", required=True)
        p.add_argument("--slug", required=True)
        if name != "count":
            p.add_argument("--pr", required=True)
        if name in ("count", "record"):
            p.add_argument("--issue", default="")
            p.add_argument("--branch", default="")
            p.add_argument("--head", default="")
        if name == "count":
            p.add_argument("--repo", default="")
            p.add_argument("--base", default="")
        if name == "record":
            p.add_argument("--review", required=True)
            p.add_argument("--tools", default="")
        if name == "allow":
            p.add_argument("--prior", type=int, required=True)
            p.add_argument("--ladder-log", required=True)
        if name == "raise":
            p.add_argument("--at", required=True)
            p.add_argument("--ladder-log", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "tools":
        print({True: "1", False: "0"}.get(had_tools({"reviewed_by": a.by, "review": a.review}), ""))
    elif a.cmd == "count":
        print(count(a.dir, a.slug, a.issue, a.branch, a.head, a.repo, a.base))
    elif a.cmd == "record":
        record(a.dir, a.slug, a.pr, a.issue, a.branch, a.review, a.head, a.tools)
    elif a.cmd == "consume":
        consume(a.dir, a.slug, a.pr)
    elif a.cmd == "allow":
        print(allow(a.dir, a.slug, a.pr, a.prior, a.ladder_log))
    else:
        print(write_raise(a.dir, a.slug, a.pr, a.at, a.ladder_log))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Does the road judge give the right answer on real pull requests? Part of the proof set (ASK-3829).

    road-replay.py [--dir <checkout>] [--merged 50]

For the last merged and all open pull requests the expected answer is worked out FIRST, from git
objects; then spec-merge-gate.py --road is asked, which reads GitHub's API. It prints every pull request
where the two differ, and the open ones with no order. It posts nothing. The button of road.yml runs it.
Exit 0: every answer matches. 1: at least one differs. 3: the replay could not be done.

WHY A SECOND SET OF RULES HERE. A judge compared with itself always agrees. This half shares no code
with it. Change both when a rule changes, never one by importing the other.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import json
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path

RECORDS = re.compile(r"\.prd-os/((issues|prds|reviews|receipts\.d|findings)/|receipts\.jsonl$)")
MANIFEST = re.compile(r"(plugins/[^/]+/)\.claude-plugin/plugin\.json")
FIELDS = ("verified_at", "reviewed_at", "findings_triaged_at")


class Repo:
    def __init__(self, root: str, main: str = "origin/main"):
        self.root, self.main = root, main

    def git(self, *args: str, absent: str | None = None) -> str:
        p = subprocess.run(["git", "-C", self.root, *args], capture_output=True, text=True, errors="replace")
        if p.returncode and absent is None:
            raise RuntimeError(f"git {' '.join(args[:3])}: {p.stderr.strip()[:200]}")
        return absent if p.returncode else p.stdout

    def merged_blob(self, c: str, base: str, path: str) -> str:
        p = subprocess.run(["git", "-C", self.root, "merge-tree", "--write-tree", c, base],
                           capture_output=True, text=True)
        if p.returncode not in (0, 1):
            raise RuntimeError(f"git merge-tree: {p.stderr.strip()[:200]}")
        return self.git("rev-parse", f"{p.stdout.splitlines()[0]}:{path}", absent="")

    def front(self, ref: str, path: str) -> dict:
        """The order's frontmatter: lists as lists, everything else as text. {} when it is not there."""
        found, key = {}, ""
        for line in self.git("show", f"{ref}:{path}", absent="").split("\n---", 1)[0].splitlines()[1:]:
            if m := re.match(r"(\w+):\s*(.*)$", line):
                key, value = m[1], m[2].strip()
                # Only a pair around the whole value goes: `x 'a b'` keeps the quote it ends in.
                value = json.loads(value) if re.fullmatch(r'".*"', value) else re.sub(r"^'(.*)'$", r"\1", value)
                found[key] = [] if value in ("", "[]") else value
            elif line.strip().startswith("- ") and isinstance(found.get(key), list):
                found[key].append(line.strip()[2:].strip().strip("'\""))
        return found

    def patch(self, ref: str, path: str) -> list[str]:
        """The PR's own change of one file as lines, without where in the file it sits."""
        text = self.git("diff", "--no-renames", f"{self.main}...{ref}", "--", path)
        # split("\n"): splitlines() also cuts at a form feed, and "@@" behind one would hide its text.
        return ["@@" if x.startswith("@@") else x for x in text.split("\n") if not x.startswith("index ")]


def fits(patterns, path: str) -> bool:
    def one(p):
        deep = ".*".join(re.escape(x).replace(r"\*", "[^/]*") for x in p.split("**"))
        return re.fullmatch(deep, path) if "**" in p else fnmatch.fnmatch(path, p)
    return any(one(p) for p in patterns or [])


def expect(repo: Repo, head: str) -> tuple[bool, list[str]]:
    """(is it GREEN, why not) for the pull request whose head is `head`."""
    listing = repo.git("diff", "--no-renames", "--name-status", f"{repo.main}...{head}")
    rows = [x.split("\t") for x in listing.splitlines()]
    changed = {path: how for how, path in rows}
    code = [p for p in changed if not RECORDS.match(p)]
    fork, why, good, foreign = repo.git("merge-base", repo.main, head).strip(), [], [], []
    if not changed: return False, ["no change against main"]
    receipts = []
    for path in changed:
        if path.startswith(".prd-os/receipts"):
            before = repo.git("show", f"{fork}:{path}", absent="").split("\n")
            receipts += [json.loads(x) for x in repo.git("show", f"{head}:{path}", absent="").split("\n")
                         if x.strip() and x not in before]
    branch = set(repo.git("rev-list", head, f"^{repo.main}").split())
    for path, how in changed.items():
        if how == "D" or not re.fullmatch(r"\.prd-os/issues/[^/]+\.md", path):
            continue
        name, now = Path(path).stem, repo.front(head, path)
        if now.get("status") == "open" and (how == "A" or not code): continue
        if now.get("status") != "closed":
            why.append(f"{name} is {now.get('status')}")
            continue
        moves = [r for r in receipts if r.get("issue_id") == name and (r.get("closed_at") or r.get("reopened_at"))]
        if not moves and repo.front(fork, path).get("status") == "closed":
            foreign.append(name)
            continue
        last = max(moves, key=lambda r: r.get("closed_at") or r["reopened_at"], default={})
        commit = last.get("commit_sha") or ""
        lacks = [f for f in FIELDS if not last.get(f)] if last.get("closed_at") else ["a close receipt"]
        if now.get("run_step") and not (last.get("after_the_merge") == "pending" or last.get("ran_evidence")):
            lacks.append("word on its run step")
        if lacks:
            why.append(f"{name} lacks {', '.join(lacks)}")
        elif commit not in branch:
            why.append(f"{name}: the reviewed commit {commit[:9]} is not in the PR")
        elif any(repo.front(commit, path).get(k) != now.get(k)
                 for k in ("allowed_files", "disallowed_files", "bypass_check")):
            why.append(f"{name}: allowed files changed after the review")
        else:
            good.append((last["closed_at"], commit, path, now))
    if code and not good and not why:
        why.append("no order" + (f" of its own ({', '.join(foreign)} closed by another PR)" if foreign else ""))
    if not good: return not why, why
    inside = {p: [c for _, c, _, o in good if fits(o.get("allowed_files"), p)
                  and not fits(o.get("disallowed_files"), p)] for p in code}
    # The close of an order with a `bypass_check` adds one standing gate, after the reviewed commit.
    standing = {(Path(p).stem, o["bypass_check"]) for _, _, p, o in good if o.get("bypass_check")}
    for path in code:
        if changed[path] == "A" and path.startswith(".prd-os/gates.d/"):
            gate = json.loads(repo.git("show", f"{head}:{path}"))
            if (gate["issue_id"], gate["command"]) in standing:
                continue
        m = MANIFEST.fullmatch(path)
        if m and changed[path] == "M" and any(inside[p] for p in code if p != path and p.startswith(m[1])):
            lines = repo.patch(head, path)
            edits = [x for x in lines[lines.index("@@"):] if x[:1] in ("+", "-")] if "@@" in lines else [""]
            if all(re.fullmatch(r'[+-]\s*"version": "[^"]*",?', x) for x in edits):
                continue
        if not inside[path]:
            why.append(f"outside: {path}")
        elif all(repo.patch(c, path) != repo.patch(head, path) or repo.git("rev-parse", f"{head}:{path}", absent="")
                 != repo.merged_blob(c, fork, path) for c in inside[path]):
            why.append(f"after the review: {path}")
    newest = max(good, key=lambda x: x[0])[1]
    then = repo.git("diff", "--no-renames", "--name-only", f"{repo.main}...{newest}").splitlines()
    why += [f"taken back after the review: {p}" for p in then if p not in changed and not RECORDS.match(p)]
    return not why, why


def judge():
    return runpy.run_path(str(Path(__file__).with_name("spec-merge-gate.py")))["road"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", default=".")
    ap.add_argument("--merged", type=int, default=50)
    a = ap.parse_args(argv)
    began = time.monotonic()

    def listed(state: str, limit: int) -> list[list[str]]:
        """[number, merge commit], the second one only for a merged PR."""
        p = subprocess.run(["gh", "pr", "list", "--state", state, "--base", "main", "--limit", str(limit),
                            "--json", "number,mergeCommit", "-q", r'.[]|"\(.number) \(.mergeCommit.oid // "")"'],
                           cwd=a.dir, capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(f"gh pr list: {p.stderr.strip()[:200]}")
        return [line.split() for line in p.stdout.splitlines()]

    try:
        still_open, merged, repo = [x[0] for x in listed("open", 500)], listed("merged", a.merged), Repo(a.dir)
        prs = still_open + [x[0] for x in merged]
        repo.git("fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main",
                 *[f"+refs/pull/{n}/head:refs/road-replay/{n}" for n in prs])
        # Main as it was then: after a merge commit the diff against today's main is empty (1774, 1779).
        was = {n: repo.git("rev-parse", f"{oid}^1").strip() for n, oid in merged}
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            wanted = list(pool.map(lambda n: expect(Repo(a.dir, was.get(n, repo.main)), f"refs/road-replay/{n}"), prs))
            road = judge()
            said = list(pool.map(lambda n: road(n, a.dir, was.get(n, "HEAD")), prs))
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"road-replay: could not be done: {exc}")
        return 3
    rows = [{"pr": n, "green": w[0], "why": w[1], "code": s[0], "line": s[1]} for n, w, s in zip(prs, wanted, said)]
    # A judge that could not read GitHub (3) differs too: it is no answer, so it proves nothing.
    differ = [r for r in rows if r["code"] != (0 if r["green"] else 2)]
    for r in differ:
        word = "GREEN" if r["green"] else "WAITING: " + "; ".join(r["why"][:3])
        print(f"#{r['pr']} expected {word}\n    {r['line'][:300]}")
    bare = [r["pr"] for r in rows if r["pr"] in still_open and "no order" in r["line"]]
    print(f"open with no order: {len(bare)} of {len(still_open)}: {' '.join(f'#{n}' for n in bare)}")
    print(f"road-replay: {len(rows)} pull requests, {sum(r['green'] for r in rows)} expected GREEN, "
          f"{len(differ)} differ, {time.monotonic() - began:.0f} s")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
# throwaway

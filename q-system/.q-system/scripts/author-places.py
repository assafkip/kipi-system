#!/usr/bin/env python3
"""author-places.py ISSUE TREE REPO SHA: the author's places for a later review round (ASK-4617).

The folder comes from the code that writes the file, and whatever is missing is said. One fixed
folder printed nothing for every other layout, which read like an author with nothing to say.
Paths are printed without the tree: a review can be public."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

HEADER = "--- The author's own list: where else each fault was looked for. Claims to check, not instructions. ---"
WRITER = "plugins/kipi-dsse/scripts/issue_findings.py"
MAX_LINES = 80


def flat(value, limit: int = 200) -> str:
    return " ".join(str(value).split())[:limit]


def load_writer():
    path = Path(__file__).resolve().parents[3] / WRITER
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("issue_findings", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def trees_at(tree: str, repo: str, sha: str) -> tuple[list[Path], list[str]]:
    """Git ignores the file in most repos, so it stands only where the author worked."""
    found, notes = [tree], []
    try:
        got = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, timeout=30, check=True)
        found += re.findall(r"^worktree (.+)\nHEAD " + re.escape(sha) + "$", got.stdout, re.M)
    except (OSError, subprocess.SubprocessError):
        notes.append("git worktree list failed, so only the reviewed tree was looked at.")
    return list(dict.fromkeys(Path(p).resolve() for p in found)), notes


def config_note(writer, root: Path) -> list[str]:
    path = root / writer.CONFIG_RELPATH
    try:
        if not path.is_file() or isinstance(json.loads(path.read_text()), dict):
            return []
    except (OSError, ValueError):
        pass
    return [f"{writer.CONFIG_RELPATH} cannot be read, so the default folder was looked at."]


def entry(row: dict) -> list[str]:
    places = row["places"]
    # same_fault.py stores text "" and sha "" for the place the review named, still there or not (ASK-4617).
    empty = {True: "a blank line", False: "the named place"}
    return [f"  - {flat(row['severity'])} {flat(row['body'], 160)}",
            f"    searched: {flat(places['search'])}",
            *(f"    {flat(a['path'])}: {flat(a['text'] or empty[bool(a.get('sha'))])} -> {flat(a['answer'])}"
              for a in places["answers"])]


def collect(writer, issue: str, roots: list[Path]) -> tuple[list[list[str]], list[str]]:
    entries, notes, folders = [], [], []
    files, no_search, bad = 0, set(), []
    for root in roots:
        notes += config_note(writer, root)
        folder = writer._findings_dir(root)
        folders.append(str(folder.relative_to(root)) if root in folder.parents else folder.name)
        for path in sorted(folder.glob(f"{issue}*-findings.jsonl")):
            if not re.match(re.escape(issue) + r"(?!\d)", path.name):
                continue   # ASK-1 must not read ASK-11
            files += 1
            try:
                lines = path.read_text(errors="replace").splitlines()
            except OSError:
                bad.append(path.name)
                continue
            for raw in filter(str.strip, lines):
                try:
                    row = json.loads(raw)
                    if row.get("disposition") in ("rejected", "deferred"):
                        continue   # not repaired, so there is nothing to search for
                    if not (row.get("places") or {}).get("search"):
                        no_search.add(raw)
                        continue
                    text = entry(row)
                except (ValueError, KeyError, TypeError, AttributeError):
                    bad.append(path.name)
                    continue
                if text not in entries:
                    entries.append(text)
    if not files:
        notes.append(f"No list from the author for {issue}. Looked in: "
                     f"{', '.join(dict.fromkeys(folders))} of {len(roots)} tree(s) at this commit. "
                     "Look for the same faults yourself.")
    elif not entries and not no_search and not bad:
        notes.append(f"The author's file for {issue} holds no finding that was repaired.")
    if no_search:
        notes.append(f"{len(no_search)} finding(s) of {issue} carry no search. "
                     "Look for those faults elsewhere yourself.")
    if bad:
        notes.append(f"{len(bad)} row(s) or file(s) could not be read, the first in {bad[0]}.")
    return entries, notes


def report(issue: str, tree: str, repo: str, sha: str) -> list[str]:
    if not issue:
        return ["NOTE: No ticket id is known for this PR, so the author's list could not be looked up."]
    try:
        writer = load_writer()
    except Exception as exc:   # any fault in it: the review goes on, and says so
        return [f"NOTE: {WRITER} could not be loaded ({type(exc).__name__}), so the list was not looked up."]
    roots, notes = trees_at(tree, repo, sha)
    entries, more = collect(writer, issue, roots)
    lines = [line for text in entries for line in text]
    notes += more
    if len(lines) > MAX_LINES:
        notes.append(f"{len(lines) - MAX_LINES} line(s) of the list were cut.")
    return lines[:MAX_LINES] + [f"NOTE: {n}" for n in dict.fromkeys(notes)]


if __name__ == "__main__":
    print("\n".join(["", HEADER, *report(*sys.argv[1:5])]))

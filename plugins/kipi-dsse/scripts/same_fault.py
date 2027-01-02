#!/usr/bin/env python3
"""A repaired finding carries the search for the same fault everywhere (ASK-4617)."""
from __future__ import annotations

import os
import re
import subprocess
import sys

_LINE_RE = re.compile(r":(\d+)(?:[-,]\d+)*$")
_BODY_RE = re.compile(
    r"\([^()]*:(\d+)(?:-\d+)?\)(?:[.\s]|\[reviewer marked nonblocking\])*$"
)
_ANSWER_RE = re.compile(r"(?is)(?:fixed|not the same)\s*(?::|,|because\b)?\s*\S.{9,}")
_PLACE_RE = re.compile(r"(.+?):(\d+)=(.*)", re.S)
_PLACE_HELP = (
    "a --place names one line, 'path:line=fixed: <why it still matches>' or "
    "'path:line=not the same: <reason>'"
)


def named_place(rec):
    value = str(rec.get("affected_path") or "").strip()
    path, line = value, None
    match = _LINE_RE.search(value)
    if match:
        path = value[:match.start()]
        line = int(match[1])
    if line is None:
        # A review may put its only line reference at the end of the prose.
        match = _BODY_RE.search(str(rec.get("body") or ""))
        line = int(match[1]) if match else None
    return path.removeprefix("./"), line


def _git(root, *args):
    """Drop caller GIT_ settings so they cannot change the repository or pathspec search.
    Any stderr is a refusal because it can make the search incomplete; grep's no-match 1 is allowed."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        run = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, shell=False,
            timeout=20, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"git {args[0]} timed out after 20s") from exc
    except OSError as exc:
        raise ValueError(str(exc)) from exc
    if run.stderr or run.returncode not in (0, 1):
        words = (run.stderr or run.stdout).decode("utf-8", errors="replace").strip()
        raise ValueError(words or f"git {args[0]} exited {run.returncode}")
    return run.stdout


def search(root, pattern, *where, spec=":(top)"):
    """Use -a so binary files are searched instead of silently hiding a matching fault."""
    out = _git(
        root, "grep", "-n", "-a", "-z", "--no-color", "--full-name", "-P", "-e", pattern,
        *(where or ("--untracked",)), "--", spec,
    )
    versioned = bool(where) and where[0] != "--untracked"
    rows = []
    for name, number, text in re.findall(rb"([^\0]+)\0(\d+)\0([^\n]*)\n", out):
        path = os.fsdecode(name)
        if versioned:
            path = path.split(":", 1)[1]
        rows.append((path, int(number), text.decode("utf-8", errors="backslashreplace").strip()))
    return rows


def upstream(top):
    """The remote's default branch by the name this checkout has for it, or None: 8 fleet repos have no main (ASK-8339)."""
    names = ["refs/remotes/origin/HEAD", "refs/remotes/origin/main", "refs/remotes/origin/master"]
    known = os.fsdecode(_git(top, "for-each-ref", "--format=%(refname)", *names)).split()
    return next((name for name in names if name in known), None)


def _submodules_of_main(top):
    """{path: commit} of the submodules where this branch left main. Their code is another repository's:
    no change here can repair it. One that this branch adds or moves is not in it, so it stays refused."""
    main = upstream(top)
    base = main and os.fsdecode(_git(top, "merge-base", "HEAD", main)).strip()
    rows = _git(top, "ls-tree", "-r", "-z", base).split(b"\0") if base else []
    split = (row.split(b"\t", 1) for row in rows if row.startswith(b"160000 "))
    return {os.fsdecode(name): header.split()[2] for header, name in split}


def hits(root, pattern, ledger):
    """Bind each answer to committed content, not merely to bytes on the disk.
    A guard added on the disk and never committed made the gate say yes for a commit without the guard.
    PR 1858, 2026-12-28: seal ticks a box in the order before the close; the order's own text matched
    the search, so the close was refused as "changed on the disk", the tick was committed, and the
    receipt then named a commit that no reviewer had approved."""
    top = os.fsdecode(_git(root, "rev-parse", "--show-toplevel")).removesuffix("\n")
    committed, theirs = {}, None
    listing = _git(top, "ls-tree", "-r", "-z", "HEAD")
    for entry in filter(None, listing.split(b"\0")):
        header, name = entry.split(b"\t", 1)
        kind, blob = header.split()[1:]
        path = os.fsdecode(name)
        if kind == b"commit":
            theirs = _submodules_of_main(top) if theirs is None else theirs
            if theirs.get(path) == blob: continue
            raise ValueError(f"the search cannot look inside submodule {path}")
        committed[path] = os.fsdecode(blob)
    rows = search(top, pattern) + search(top, pattern, "HEAD")
    omitted = os.path.relpath(os.path.realpath(ledger), os.path.realpath(top))
    order = os.path.basename(ledger).removesuffix("-findings.jsonl")
    ident = re.escape(order)
    own = re.compile(
        rf"\.prd-os/(?:issues/{ident}\.md|reviews/{ident}-"
        rf"(?:(?:standard|adversarial)-r\d+\.md|runtime-receipt\.json)|reviews/[^/]+-answers\.json)"
    )
    rows = [row for row in rows if row[0] != omitted and not own.fullmatch(row[0])]
    on_disk = sorted(
        {path for path, _, _ in rows if os.path.lexists(os.path.join(top, path))}
    )
    blobs = {}
    if on_disk:
        hashed = _git(top, "hash-object", "--", *on_disk).decode().splitlines()
        blobs = dict(zip(on_disk, hashed))
    for path, blob in blobs.items():
        if path in committed and committed[path] != blob:
            raise ValueError(f"{path} is changed on the disk; commit the repair first")
    return {
        f"{path}:{number}": (text[:200], blobs[path] if path in blobs else committed[path])
        for path, number, text in rows
    }


def _valid(answer):
    return isinstance(answer, str) and _ANSWER_RE.fullmatch(answer) is not None


def _around(root, key, blob):
    """A line with the three before and after it. An answer such as "the caller checks it" rests on those too."""
    try:
        lines, at = _git(root, "cat-file", "blob", blob).split(b"\n"), int(key.rpartition(":")[2])
    except ValueError:   # the blob is not in this clone, or the answer names no line
        return None
    return lines[max(0, at - 4):at + 3]


def _open_places(root, found, answers):
    """The places no answer is good for. A later repair in the same file made every answer there old, and an approved
    PR never closed (ASK-3829). So a place that only moved keeps its answer; one answer serves one place."""
    left, moved, opened = [a for a in answers if a.get("sha")], [], []
    for key, (text, sha) in found.items():
        same = next((a for a in left if a.get("path") == key and a["sha"] == sha), None)
        left.remove(same) if same else moved.append((key, text, sha))
    for key, text, sha in moved:
        now, file = _around(root, key, sha), key.rpartition(":")[0]
        same = now and next((a for a in left if str(a.get("path")).rpartition(":")[0] == file
                             and _around(root, a["path"], a["sha"]) == now), None)
        left.remove(same) if same else opened.append((key, text))
    return opened


def unanswered(root, rec, ledger):
    if rec.get("disposition") != "accepted" or not (rec.get("places_due") or "places" in rec):
        return None
    places = rec.get("places")
    pattern = places.get("search") if isinstance(places, dict) else None
    if not isinstance(pattern, str) or not pattern.strip():
        return "no search recorded"
    try:
        found = hits(root, pattern, ledger)
    except ValueError as exc:
        return f"the same-fault search could not run: {exc}"
    answers = places.get("answers") if isinstance(places.get("answers"), list) else []
    good = [answer for answer in answers if isinstance(answer, dict) and _valid(answer.get("answer"))]
    path, line = named_place(rec)
    shown = f"{path}:{line}" if line is not None else path
    named = any(answer.get("path") == shown and answer.get("sha") == "" for answer in good)
    if not named:
        return f"nothing says what was repaired at {shown}: --rationale '<10 characters or more>'"

    opened = _open_places(root, found, good)
    answered = len(found) - len(opened)
    if opened:
        detail = "; ".join(f"{key} ({text})" for key, text in opened[:20])
        return (
            f"the search finds {len(found)} line(s), {answered} answered for the file as it is now; "
            f"open: {detail}. {_PLACE_HELP}"
        )
    sys.stderr.write(f"{rec.get('id', '?')}: the search finds {len(found)} line(s), {answered} answered\n")


def _check_pattern(root, pattern, path, line):
    escaped = re.sub(r"([*?[\\])", r"\\\1", path)
    shown = path if line is None else f"{path}:{line}"
    for spec in (f":(top,literal){path}", f":(top,glob)**/{escaped}"):
        known = _git(root, "ls-files", "-c", "-o", "--", spec).strip()
        if not known:
            known = _git(root, "rev-list", "--all", "--max-count=1", "--", spec).strip()
        if not known:
            continue
        if any(line is None or abs(number - line) <= 3 for _, number, _ in search(root, pattern, spec=spec)):
            return
        commits = _git(root, "rev-list", "--max-count=50", "--full-history", "HEAD", "--", spec)
        rows = search(root, pattern, *commits.decode().split(), spec=spec) if commits else []
        if any(line is None or abs(number - line) <= 3 for _, number, _ in rows):
            return
        raise ValueError(
            f"the search does not find the place the review named ({shown}), "
            "so it cannot find the same fault elsewhere"
        )


def answer_places(root, rec, pattern, places, sentence, ledger):
    path, line = named_place(rec)
    shown = f"{path}:{line}" if line is not None else path
    if not path:
        raise ValueError("the finding names no path")
    _check_pattern(root, pattern, path, line)
    found = hits(root, pattern, ledger)
    result = {
        "search": pattern,
        "answers": [{"path": shown, "text": "", "answer": "fixed: " + sentence, "sha": ""}],
    }
    for raw in places or []:
        match = _PLACE_RE.fullmatch(raw)
        if not match:
            raise ValueError(_PLACE_HELP)
        answer = match[3].strip()
        where = match[1].strip().removeprefix("./")
        key = f"{where}:{match[2]}"
        if key not in found:
            raise ValueError(f"the search finds nothing at {key}")
        text, sha = found[key]
        result["answers"].append({"path": key, "text": text, "answer": answer, "sha": sha})
    message = unanswered(root, {**rec, "disposition": "accepted", "places": result}, ledger)
    if message:
        raise ValueError(message)
    return result

#!/usr/bin/env python3
"""A repaired finding carries the search for the same fault everywhere."""
from __future__ import annotations

import re
import subprocess
from collections import Counter

_LINE_RE = re.compile(r":(\d+)(?:-\d+)?$")
_BODY_LINE_RE = re.compile(r"\([^()]*:(\d+)(?:-\d+)?\)(?:\s*\[reviewer marked nonblocking\])?\s*$")
_ANSWER_RE = re.compile(r"(?is)(fixed|not the same)(?:\s*[:,]?\s*(?:because\b)?\s*(\S.{9,}))?$")
_PLACE_HELP = ("a line the search still finds needs its reason, 10 characters or more: "
               "'path:line=fixed: <why it still matches>' or 'path:line=not the same: <reason>'; "
               "a path or a folder ending in / covers every hit under it")


def _split_line(value: str) -> tuple[str, int | None]:
    m = _LINE_RE.search(value)
    if m and value[:m.start()].strip():
        return value[:m.start()], int(m.group(1))
    return value, None


def named_place(rec: dict) -> tuple[str, int | None]:
    path, line = _split_line(str(rec.get("affected_path") or "").strip())
    path = path.removeprefix("./")
    if line is None:
        m = _BODY_LINE_RE.search(str(rec.get("body") or ""))
        line = int(m.group(1)) if m else None
    return path, line


def _git(root, args: list[str], timeout: int = 20):
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"git {args[0]} timed out after {timeout}s") from exc
    except OSError as exc:
        raise ValueError(str(exc)) from exc


def search(root, pattern: str, rev: str | None = None, path: str | None = None) -> list[tuple[str, int, str]]:
    args = ["grep", "-n", "-I", "-z", "--no-color", "--full-name", "-P", "-e", pattern]
    if rev:
        args.append(rev)
    args += ["--", f":(literal){path}" if path else ".", ":(exclude).prd-os"]
    r = _git(root, args)
    if r.returncode == 1:
        return []
    if r.returncode != 0:
        raise ValueError((r.stderr or r.stdout).strip() or f"git grep exited {r.returncode}")
    rows = [raw.split("\0", 2) for raw in r.stdout.split("\n") if raw]
    return [(p.removeprefix(rev + ":") if rev else p, int(n), t.strip()[:200])
            for p, n, t in rows]


def _missing(hits: list, answers: list) -> list:
    """The hits no answer covers. One answer covers ONE line of a text: a second line with
    the same words is the same fault again, so it needs its own answer."""
    answers = [a for a in answers if isinstance(a, dict) and isinstance(a.get("path"), str)]
    whole = tuple(a["path"] for a in answers if a.get("text") is None)
    left = Counter((a["path"], a["text"]) for a in answers if isinstance(a.get("text"), str))
    out = []
    for p, n, t in hits:
        if any(p == w or (w.endswith("/") and p.startswith(w)) for w in whole):
            continue
        if left[(p, t)] > 0:
            left[(p, t)] -= 1
            continue
        out.append((p, n, t))
    return out


def answer_places(root, rec: dict, pattern: str, places: list[str]) -> dict:
    path, line = named_place(rec)
    revs = _git(root, ["rev-list", "--max-count=50", "HEAD", "--", f":(literal){path}"]).stdout.split()
    found_named = not revs
    for rev in revs:
        for found, hit_line, _ in search(root, pattern, rev, path):
            if found == path and (line is None or abs(hit_line - line) <= 3):
                found_named = True
                break
        if found_named:
            break
    if not found_named:
        shown = f"{path}:{line}" if line is not None else path
        raise ValueError(f"the search does not find the place the review named ({shown}), "
                         "so it cannot find the same fault elsewhere")
    hits = search(root, pattern)
    answers, seen = [], set()
    for raw in places or []:
        where, _, answer = (part.strip() for part in raw.partition("="))
        where = where.removeprefix("./")
        found, line = _split_line(where)
        said = _ANSWER_RE.match(answer)
        covers = [h for h in hits if (h[0] == found and line in (None, h[1]))
                  or (found.endswith("/") and h[0].startswith(found))]
        # "fixed" alone is only for a line the search no longer finds. A line it still finds was
        # not visibly changed, and the author's bare word closed such findings before.
        if not where.strip("./") or not said or not (said[2] or (said[1].lower() == "fixed" and not covers)):
            raise ValueError(f"--place {raw}: {_PLACE_HELP}")
        if not covers:
            answers.append({"path": where, "text": "", "answer": answer})
        elif line is None:
            answers.append({"path": found, "text": None, "answer": answer})
        elif (found, line) not in seen:   # a place named twice is still one answer
            answers.append({"path": found, "text": covers[0][2], "answer": answer})
            seen.add((found, line))
    missing = _missing(hits, answers)
    if missing:
        shown = "\n".join(f"  --place '{p}:{n}=not the same: '   # {t}" for p, n, t in missing[:20])
        raise ValueError(f"the search still finds {len(missing)} place(s) with no answer. Repair each one, "
                         f"or answer it. {_PLACE_HELP}\n{shown}")
    return {"search": pattern, "answers": answers}


def unanswered(root, rec: dict) -> str | None:
    if not rec.get("places_due") or rec.get("disposition") != "accepted":
        return None
    places = rec.get("places")
    if not isinstance(places, dict) or not places.get("search"):
        return "no search recorded"
    try:
        hits = search(root, places["search"])
    except ValueError as exc:
        return f"the same-fault search could not run: {exc}"
    answers = places.get("answers") if isinstance(places.get("answers"), list) else []
    missing = _missing(hits, answers)
    if not missing:
        return None
    shown = "; ".join(f"{p}:{n}: {t}" for p, n, t in missing[:5])
    return f"same fault with no answer: {shown}"
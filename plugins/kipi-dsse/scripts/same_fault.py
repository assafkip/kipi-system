#!/usr/bin/env python3
"""A repaired finding carries the search for the same fault everywhere (ASK-4617)."""
from __future__ import annotations

import re
import subprocess
from collections import Counter
from pathlib import Path

_LINE_RE = re.compile(r":(\d+)(?:-\d+)?$")
_BODY_LINE_RE = re.compile(r"\([^()]*:(\d+)(?:-\d+)?\)(?:\s*\[reviewer marked nonblocking\])?\s*$")
_ANSWER_RE = re.compile(r"(?is)(fixed|not the same)(?:\s*[:,]?\s*(?:because\b)?\s*(\S.{9,}))?$")
_PLACE_HELP = ("a --place names one line: 'path:line=fixed: <why it still matches>' or "
               "'path:line=not the same: <reason>', 10 characters or more; the bare word fixed "
               "is only for a line the search no longer finds")


def _split_line(value: str) -> tuple[str, int | None]:
    m = _LINE_RE.search(value)
    if m and value[:m.start()].strip():
        return value[:m.start()], int(m.group(1))
    return value, None


def named_place(rec: dict) -> tuple[str, int | None]:
    path, line = _split_line(str(rec.get("affected_path") or "").strip())
    if line is None:
        m = _BODY_LINE_RE.search(str(rec.get("body") or ""))
        line = int(m.group(1)) if m else None
    return path.removeprefix("./"), line


def _git(root, args: list[str], timeout: int = 20):
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"git {args[0]} timed out after {timeout}s") from exc
    except OSError as exc:
        raise ValueError(str(exc)) from exc


def search(root, pattern: str, rev: str | None = None, path: str | None = None) -> list[tuple[str, int, str]]:
    """[(path, line, text)] in the whole repo, or in one path. New files git does not track yet
    are read too: a copy of the fault in one was unseen until its commit. The whole-repo search
    leaves out the findings and orders, because they quote the pattern. Binary files are skipped."""
    where = [f":(top,literal){path}"] if path else [
        ":(top)", ":(top,exclude,glob)**/.prd-os/**", ":(top,exclude,glob)**/*-findings.jsonl"]
    r = _git(root, ["grep", "-n", "-I", "-z", "--no-color", "--full-name", "-P", "-e", pattern,
                    rev or "--untracked", "--", *where])
    if r.returncode == 1:
        return []
    if r.returncode != 0:
        raise ValueError((r.stderr or r.stdout).strip() or f"git grep exited {r.returncode}")
    rows = [raw.split("\0", 2) for raw in r.stdout.split("\n") if raw]
    return [(p.removeprefix(rev + ":") if rev else p, int(n), t.strip()[:200])
            for p, n, t in rows]


def _hits(root, rec: dict, pattern: str) -> list[tuple[str, int, str]]:
    """Every current hit. The place the review named counts also where the search leaves it out."""
    path, _ = named_place(rec)
    named = search(root, pattern, path=path) if path else []
    return list(dict.fromkeys(search(root, pattern) + named))


def _finds_place(root, pattern: str, path: str, line: int | None, working: bool = True) -> bool:
    """True only for a hit: in the tree, or in one of the path's last 50 commits, because the
    repair may have removed it. An unknown path, no history or a failed git is never a yes."""
    folder = path.rstrip("/") + "/"

    def hit(rows):
        return any((p == path or p.startswith(folder)) and (line is None or abs(n - line) <= 3)
                   for p, n, _ in rows)

    if working and hit(search(root, pattern, path=path)):
        return True
    r = _git(root, ["rev-list", "--max-count=50", "HEAD", "--", f":(top,literal){path}"])
    return r.returncode == 0 and any(hit(search(root, pattern, rev, path)) for rev in r.stdout.split())


def _path_known(root, path: str) -> bool:
    top = _git(root, ["rev-parse", "--show-toplevel"])
    past = _git(root, ["rev-list", "--all", "--max-count=1", "--", f":(top,literal){path}"])
    if top.returncode or past.returncode:
        raise ValueError(f"git cannot say whether {path} was ever in this repo: "
                         + (top.stderr or past.stderr).strip())
    return bool(past.stdout.strip()) or (Path(top.stdout.strip()) / path).exists()


def _missing(hits: list, answers: list) -> list:
    """The hits no answer covers. One answer covers ONE line of a text: a second line with
    the same words is the same fault again, so it needs its own answer."""
    left = Counter((a["path"], a["text"]) for a in answers
                   if isinstance(a, dict) and isinstance(a.get("path"), str)
                   and isinstance(a.get("text"), str))
    out = []
    for p, n, t in hits:
        if left[(p, t)] > 0:
            left[(p, t)] -= 1
        else:
            out.append((p, n, t))
    return out


def answer_places(root, rec: dict, pattern: str, places: list[str]) -> dict:
    path, line = named_place(rec)
    if not path:
        raise ValueError("the finding names no path")
    shown = f"{path}:{line}" if line is not None else path
    owed = ""
    if not _finds_place(root, pattern, path, line):
        if _path_known(root, path):
            raise ValueError(f"the search does not find the place the review named ({shown}), "
                             "so it cannot find the same fault elsewhere")
        # A finding about the PR text names no file, so no search can find its place. The author
        # says so for that place in his own words; it is never taken as found.
        owed = (f"{path} is in no commit and not in the tree, so the search cannot find it; "
                f"say what was repaired: --place '{shown}=fixed: <sentence>'")
    hits = _hits(root, rec, pattern)
    answers, seen = [], set()
    for raw in places or []:
        where, _, answer = (part.strip() for part in raw.partition("="))
        where = where.removeprefix("./")
        found, at = _split_line(where)
        said = _ANSWER_RE.match(answer)
        if owed and found == path and at in (None, line):
            if not said or said[1].lower() != "fixed" or not said[2]:
                raise ValueError(owed)
            answers.append({"path": where, "text": "", "answer": answer})
            owed = ""
            continue
        if at is None or not said:
            raise ValueError(f"--place {raw}: {_PLACE_HELP}")
        text = next((t for p, n, t in hits if p == found and n == at), None)
        if text is not None:
            if not said[2]:
                raise ValueError(f"--place {raw}: {_PLACE_HELP}")
            if (found, at) not in seen:   # a place named twice is still one answer
                answers.append({"path": found, "text": text, "answer": answer})
                seen.add((found, at))
        elif said[1].lower() == "fixed" and _finds_place(root, pattern, found, at, working=False):
            # No text: it tells the next reader what was repaired, and covers no hit.
            answers.append({"path": where, "text": "", "answer": answer})
        else:
            raise ValueError(f"--place {raw}: the search finds nothing at {where}")
    if owed:
        raise ValueError(owed)
    missing = _missing(hits, answers)
    if missing:
        lines = "\n".join(f"  --place '{p}:{n}=not the same: '   # {t}" for p, n, t in missing[:20])
        raise ValueError(f"the search still finds {len(missing)} place(s) with no answer. Repair each one, "
                         f"or answer it. {_PLACE_HELP}\n{lines}")
    return {"search": pattern, "answers": answers}


def unanswered(root, rec: dict) -> str | None:
    """Why this accepted finding may not close, else None. Only a finding recorded before the
    rule (no places_due) and never given a search is exempt."""
    if rec.get("disposition") != "accepted" or not (rec.get("places_due") or "places" in rec):
        return None
    places = rec.get("places")
    pattern = places.get("search") if isinstance(places, dict) else None
    if not isinstance(pattern, str) or not pattern.strip():
        return "no search recorded"
    try:
        hits = _hits(root, rec, pattern)
    except ValueError as exc:
        return f"the same-fault search could not run: {exc}"
    answers = places.get("answers")
    missing = _missing(hits, answers if isinstance(answers, list) else [])
    if not missing:
        return None
    shown = "; ".join(f"{p}:{n}: {t}" for p, n, t in missing[:5])
    return f"same fault with no answer: {shown}"

#!/usr/bin/env python3
"""A repaired finding carries the search for the same fault everywhere."""
import re
import subprocess
from collections import Counter

_LINE_RE = re.compile(r":(\d+)(?:-\d+)?$")
_BODY_LINE_RE = re.compile(r"\([^()]*:(\d+)(?:-\d+)?\)(?:\s*\[reviewer marked nonblocking\])?\s*$")
_PLACE_HELP = ("a place is 'path:line=fixed' or 'path:line=not the same: <reason>'; "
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
    seen = {(p, n) for p, n, _ in hits if p == path and (line is None or abs(n - line) <= 3)}
    answers = [{"path": p, "text": t, "answer": "fixed"} for p, n, t in hits if (p, n) in seen]
    for raw in places or []:
        where, sep, answer = raw.partition("=")
        where, answer = where.strip(), answer.strip()
        if not sep or not where:
            raise ValueError(_PLACE_HELP)
        low = answer.lower()
        if low != "fixed":
            prefix = next((p for p in ("not the same:", "not the same, because",
                                       "not the same because") if low.startswith(p)), None)
            if prefix is None or len(answer[len(prefix):].strip(" :")) < 10:
                raise ValueError(_PLACE_HELP)
        if where.endswith("/"):
            if not where.strip("./"):   # one answer for the whole repo is no answer
                raise ValueError(_PLACE_HELP)
            answers.append({"path": where.removeprefix("./"), "text": None, "answer": answer})
            continue
        found, hit_line = _split_line(where)
        found = found.removeprefix("./")
        if hit_line is None:
            answers.append({"path": found, "text": None, "answer": answer})
            continue
        text = next((t for p, n, t in hits if p == found and n == hit_line), None)
        if text is None:
            raise ValueError(f"--place {where}: the search has no hit at {found}:{hit_line}")
        if (found, hit_line) not in seen:   # a place named twice is still one answer
            answers.append({"path": found, "text": text, "answer": answer})
            seen.add((found, hit_line))
    missing = _missing(hits, answers)
    if missing:
        shown = "\n".join(f"  --place '{p}:{n}=fixed'   # {t}" for p, n, t in missing[:20])
        raise ValueError(f"the search found {len(missing)} place(s) with no answer:\n{shown}")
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
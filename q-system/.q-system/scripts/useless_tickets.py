#!/usr/bin/env python3
"""Who raises tickets no builder can fix? One ledger, one report (ASK-7789).

Founder, 2026-12-22, by voice: "we need a way to track useless tickets that are
being opened so we can identify what's opening them."

Two doors file tickets, and both refuse a line nobody can fix
(RULE-2026-12-21-NOUNBUILDABLE). A refusal alone hides its producer: noise.log held
257 refused lines and named none of the files that raised them. Here every refused
line, and every ticket canceled as unbuildable, is one row with the producer's file.

How rows get in, one way per door so no line is counted twice:
  * Chief's door (chief/linear.py) calls `append` when it refuses.
  * alert-to-linear.py already writes each refusal to noise.log. `ingest` copies the
    new ones and finds the file with that script's own source_emitter(). Only tagged
    rows count: an untagged row is routine progress that was never ticket-shaped.
  * A cleanup pass calls `append` with action="canceled" and the ticket id.

Who reads it: `kipi useless-tickets`, and fleet-health-daily.py's useless-lines
detector, which files one ticket per producer that keeps doing it."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import fcntl
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

LEDGER_ENV = "KIPI_USELESS_TICKETS_LEDGER"
NOISE_ENV = "KIPI_USELESS_TICKETS_NOISE_LOG"
HERE = Path(__file__).resolve().parent

#: A line whose file could not be found. Reported, never ticketed: a ticket that names
#: no file is the thing this module exists to stop.
UNNAMED = "unnamed"

# Chosen on noise.log 2026-12-13..22, lines per producer in 7 days: kipi-dispatch.sh 35,
# pr-review-agent.sh 26, then disk_janitor.py 6 (one a day), findings_writer.py 4 and
# singles. 10 splits the two that repeat from every once-a-day line.
WINDOW_DAYS = 7
MIN_LINES = 10
#: A producer that stopped was fixed, or its cause passed. kipi-dispatch.sh raised 35
#: and then none: a ticket for it would ask for work already done.
STILL_RAISING_DAYS = 1

_NOISE_ROW = re.compile(r"^(\d{9,}) \[(no-consumer|not-a-failure|no-builder)\] (.*)$")
_TAG = re.compile(r"^\[([^\]]+)\]\s*")


def _in_test() -> bool:
    """fleet-health-daily.py's own three-part answer: a test-*.py run by plain python3
    has no pytest in it, and test-fleet-health-daily.py runs every shipped detector."""
    argv0 = os.path.basename((getattr(sys, "argv", None) or [""])[0])
    return "_pytest" in sys.modules or os.environ.get("KIPI_TEST") == "1" or argv0.startswith("test")


def ledger_path() -> Path:
    env = os.environ.get(LEDGER_ENV)
    if env:
        return Path(env)
    if _in_test():
        raise RuntimeError(f"a test must set {LEDGER_ENV}; the default is the live ledger")
    return Path.home() / ".local" / "state" / "kipi" / "useless-tickets.jsonl"


def noise_log_path() -> Path:
    env = os.environ.get(NOISE_ENV)
    if env:
        return Path(env)
    if _in_test():
        raise RuntimeError(f"a test must set {NOISE_ENV}; the default is the live log")
    return Path.home() / ".cache" / "kipi" / "alert-to-linear" / "noise.log"


def _iso(at) -> str:
    if at is None:
        at = dt.datetime.now(dt.timezone.utc)
    elif isinstance(at, (int, float)):
        at = dt.datetime.fromtimestamp(at, dt.timezone.utc)
    elif isinstance(at, str):
        at = dt.datetime.fromisoformat(at.replace("Z", "+00:00"))
    return at.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def _id(row: dict) -> tuple:
    """A ticket is canceled once; a refused line is one door, one moment, one text."""
    if row.get("ticket"):
        return ("ticket", row["ticket"])
    return (row.get("door"), row.get("at"), row.get("line"))


def read(path: Path | None = None) -> list[dict]:
    try:
        text = (path or ledger_path()).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue  # a torn last line is one lost row, never a lost report
        if isinstance(row, dict) and row.get("at"):
            rows.append(row)
    return rows


def _write(rows: list[dict]) -> int:
    """The only writer. Locked, because Chief's jobs and the daily health run append
    from different processes; a row already there is not written twice."""
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        have = {_id(r) for r in read(path)}
        new = []
        for r in rows:
            if _id(r) not in have:
                have.add(_id(r))
                new.append(r)
        fh.write("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in new))
        fh.flush()
    return len(new)


def row(door: str, producer: str, line: str, cause: str, job: str | None = None,
        ticket: str | None = None, action: str = "refused", at=None) -> dict:
    return {"at": _iso(at), "door": door, "producer": producer or UNNAMED, "job": job,
            "line": " ".join((line or "").split())[:300], "cause": " ".join((cause or "").split())[:300],
            "ticket": ticket, "action": action}


def append(**fields) -> int:
    return _write([row(**fields)])


def _alert_module():
    spec = importlib.util.spec_from_file_location("alert_to_linear_for_ledger", HERE / "alert-to-linear.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def producer_of(line: str, find=None) -> str:
    """"kipi-system:kipi-dispatch.sh" for the script whose source holds these words."""
    path = (find or _alert_module().source_emitter)(line)
    if path and os.path.isabs(path):
        p = Path(path)
        root = next((d for d in p.parents if (d / ".git").exists()), None)
        # This checkout is kipi-system whatever its folder is called: the job runs from
        # a pinned checkout and a builder from a worktree.
        name = "kipi-system" if root == HERE.parents[2] else root.name if root else ""
        return f"{name}:{p.relative_to(root).as_posix()}" if root else p.as_posix()
    tag = _TAG.match(line)
    return f"{UNNAMED}:{tag.group(1)}" if tag else UNNAMED


def ingest(find=None) -> int:
    """Copy alert-to-linear.py's refusals out of noise.log. Safe to run any time: a
    line already in the ledger is skipped before its (slow) source search."""
    try:
        text = noise_log_path().read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return 0
    have = {_id(r) for r in read()}
    if find is None:
        found: dict = {}
        mod = None

        def find(line):
            nonlocal mod
            mod = mod or _alert_module()
            if line not in found:
                found[line] = mod.source_emitter(line)
            return found[line]
    new = []
    for raw in text.splitlines():
        m = _NOISE_ROW.match(raw)
        if not m:
            continue
        line, _, why = m.group(3).partition(" :: ")
        if line.startswith("spillover sp-"):
            continue  # a real defect the spillover ledger holds; the door only stops a second copy
        job = _TAG.match(line)
        r = row("kipi", UNNAMED, line, f"{m.group(2)}: {why}", job=job.group(1) if job else None, at=int(m.group(1)))
        if _id(r) not in have:
            r["producer"] = producer_of(line, find)
            new.append(r)
    return _write(new) if new else 0


def shape(line: str) -> str:
    """The line with what changes from day to day, and the repo it was about, taken out."""
    line = _TAG.sub("", line)
    return re.sub(r"\d[\d.:,]*", "N", re.sub(r"\bASK-\d+\b", "ASK-N", line))[:160].rstrip()


def rank(rows: list[dict], days: float, now: dt.datetime | None = None) -> list[dict]:
    """[{producer, lines, refused, canceled, last, shapes, causes, jobs}], most first."""
    since = _iso((now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(days=days))
    until = _iso(now)
    by = collections.defaultdict(list)
    for r in rows:
        if since <= r["at"] <= until:
            by[r.get("producer") or UNNAMED].append(r)
    out = []
    for producer, rs in by.items():
        out.append({"producer": producer, "lines": len(rs),
                    "refused": sum(r.get("action") == "refused" for r in rs),
                    "canceled": sum(r.get("action") == "canceled" for r in rs),
                    "last": max(r["at"] for r in rs),
                    "shapes": collections.Counter(shape(r.get("line") or "") for r in rs),
                    "causes": collections.Counter((r.get("cause") or "")[:90] for r in rs),
                    "jobs": sorted({str(r["job"]) for r in rs if r.get("job")})})
    return sorted(out, key=lambda x: (-x["lines"], x["producer"]))


def findings(rows: list[dict] | None = None, now: dt.datetime | None = None) -> list[dict]:
    """One finding per producer that raised MIN_LINES in WINDOW_DAYS and still does.

    The body holds only what stays the same while nothing changes, so the ticket is
    rewritten when the producer raises a NEW kind of line and not each morning. The
    title leaves the full path out on purpose: fleet-health bundles findings whose
    title names their subject, and here each producer is its own fix."""
    now = now or dt.datetime.now(dt.timezone.utc)
    fresh = _iso(now - dt.timedelta(days=STILL_RAISING_DAYS))
    out = []
    for r in rank(read() if rows is None else rows, WINDOW_DAYS, now):
        if r["producer"].startswith(UNNAMED) or r["lines"] < MIN_LINES or r["last"] < fresh:
            continue
        repo, _, path = r["producer"].partition(":")
        kinds = "\n".join(f"- `{s.replace('`', chr(39))}`" for s in sorted(r["shapes"])[:12])
        out.append({
            "subject": r["producer"],
            "title": f"{os.path.basename(path)} keeps raising alerts no builder can fix",
            "body": (f"`{path}` in {repo} raises lines the ticket door refuses, {MIN_LINES} or more in "
                     f"{WINDOW_DAYS} days (RULE-2026-12-21-NOUNBUILDABLE).\n\n"
                     f"## Lines it raised\n{kinds}\n\n"
                     f"## Action\nChange `{path}` so it does not raise these lines: write its own log with the "
                     "cause, and raise an alert only when the line names the code to change.\n\n"
                     f"## Done when\nA test of `{path}` is red on main and green after: the condition above writes a "
                     f"log line and calls no alert. One day after the merge `kipi useless-tickets --days 1` exits 0 "
                     f"and does not list `{path}`."),
            "volatile": f"\nNow: {r['lines']} lines in {WINDOW_DAYS} days ({r['refused']} refused at the door, "
                        f"{r['canceled']} tickets canceled).\n",
        })
    return out


def report(rows: list[dict], days: float, now: dt.datetime | None = None) -> str:
    ranked = rank(rows, days, now)
    out = [f"{sum(r['lines'] for r in ranked)} lines no builder can fix in the last {days:g} days, "
           f"from {len(ranked)} producers", "", "lines  refused  canceled  producer"]
    for r in ranked:
        out.append(f"{r['lines']:5}  {r['refused']:7}  {r['canceled']:8}  {r['producer']}")
        out.append(f"{'':25}  {r['causes'].most_common(1)[0][0]}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kipi useless-tickets", description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=float, default=WINDOW_DAYS, help=f"window (default {WINDOW_DAYS})")
    ap.add_argument("--json", action="store_true", help="the same ranking as JSON")
    args = ap.parse_args(argv)
    ingest()
    rows = read()
    if args.json:
        print(json.dumps(rank(rows, args.days), indent=1, ensure_ascii=False))
    else:
        print(report(rows, args.days))
    return 0


if __name__ == "__main__":
    sys.exit(main())

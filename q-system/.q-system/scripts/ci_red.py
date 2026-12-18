#!/usr/bin/env python3
"""A reviewer that refused a red head says CI is red, never "no verdict" (ASK-7321).

THE SCAR. chief #604 (ASK-6867), 2026-12-17: pr-review-agent.sh's light lane refused
to review because CI was red (validate's docs-pr-close-guard step wanted a `skip`
line in the PR body). It exited 1 and wrote no record, so every reader saw a review
with no verdict: converge paged "review produced no verdict on round 1" (filed as
ASK-7314, a review problem), and review-redrive.py spent its one re-review per head
on it. The PR sat until its body was fixed by hand; CI then passed and the review
came back APPROVE. The cause was one CI line that nobody was shown.

ONE RECORD, ONE WRITER, TWO READERS.
  write  pr-review-agent.sh, at its red-CI refusal: <key>.ci-red.json beside the
         verdict record, naming the head, the failing checks and the first error
         line of the first failing one.
  read   converge.sh, at its no-verdict stop: pages "CI red: <check>: <line>".
  skip   review-redrive.py candidates(): a head with this record is not offered, so
         no retry is spent; a red build is ci-redrive's event, not a review's.
The record is keyed on the head sha: a push makes it stale, and every reader
ignores a record for another head.

Usage:
  ci_red.py write --records DIR --slug OWNER/REPO --pr N --head SHA --checks a,b [--repo OWNER/REPO]
  ci_red.py read  --records DIR --slug OWNER/REPO --pr N --head SHA   # exit 0 + "check: line", else 1
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SLUG_LIB = os.path.join(HERE, "repo-slug-lib.sh")
SUFFIX = ".ci-red.json"
# A GitHub Actions log line: "<job>\t<step>\t2026-12-17T21:00:00.0000000Z <text>".
_LOG_PREFIX = re.compile(r"^(?:[^\t]*\t){0,2}\d{4}-\d\d-\d\dT[\d:.]+Z\s?")
_ERROR = re.compile(r"##\[error\]|\berror\b|\bfail(ed|s|ure)?\b|\brefus|\bmissing\b|traceback", re.I)
_NOISE = re.compile(r"^##\[(group|endgroup)\]|^Process completed with exit code", re.I)


def path_for(records_dir: str, slug: str, pr) -> str:
    """Beside the verdict record, through the lib's one key rule (verdict_record_write_path)."""
    p = subprocess.run(
        ["bash", "-c", '. "$1" >/dev/null 2>&1 || exit 2; verdict_record_write_path "$2" "$3" "$4"',
         "_", SLUG_LIB, records_dir, slug, str(pr)], capture_output=True, text=True)
    out = p.stdout.strip()
    if p.returncode != 0 or not out.endswith(".verdict.json"):
        raise RuntimeError(f"verdict_record_write_path failed (rc {p.returncode})")
    return out[: -len(".verdict.json")] + SUFFIX


def first_error_line(log: str) -> str:
    """The first line of a failed log that reads as the error, else its last non-blank line."""
    last = ""
    for raw in (log or "").splitlines():
        line = _LOG_PREFIX.sub("", raw).strip()
        if not line or _NOISE.search(line):
            continue
        last = line
        if _ERROR.search(line):
            return re.sub(r"^##\[error\]\s*", "", line)[:240]
    return last[:240]


def _job_log(repo: str, link: str) -> str:
    m = re.search(r"/actions/runs/(\d+)/job/(\d+)", link or "")
    if not m:
        return ""
    p = subprocess.run(["gh", "run", "view", m.group(1), "-R", repo, "--job", m.group(2), "--log-failed"],
                       capture_output=True, text=True, timeout=60)
    return p.stdout if p.returncode == 0 else ""


def failing_checks(repo: str, pr) -> list:
    """[{name, link}] for the PR's failing or cancelled checks."""
    p = subprocess.run(["gh", "pr", "checks", str(pr), "-R", repo, "--json", "name,bucket,link"],
                       capture_output=True, text=True, timeout=60)
    try:
        rows = json.loads(p.stdout or "[]")
    except ValueError:
        return []
    return [r for r in rows if r.get("bucket") in ("fail", "cancel")]


def build(pr, head: str, checks: list, fetch_log) -> dict:
    """Pure: the record. `checks` are names in order; `fetch_log(name)` -> its failed log."""
    first = checks[0] if checks else ""
    line = first_error_line(fetch_log(first)) if first else ""
    return {"pr": int(pr), "head_sha": head, "checks": list(checks), "check": first,
            "first_error": line or "no error line read from its log",
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def summary(rec: dict) -> str:
    return f"{rec.get('check') or '?'}: {rec.get('first_error') or '?'}"


def read(path: str, head: str):
    """The record when it names this head, else None (absent, unreadable or stale)."""
    try:
        with open(path) as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or not head or rec.get("head_sha") != head:
        return None
    return rec


def main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=("write", "read"))
    ap.add_argument("--records", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--pr", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--checks", default="")
    ap.add_argument("--repo", default="")
    a = ap.parse_args(argv)
    path = path_for(a.records, a.slug, a.pr)
    if a.op == "read":
        rec = read(path, a.head)
        if rec is None:
            return 1
        print(summary(rec))
        return 0
    repo = a.repo or a.slug
    names = [n for n in a.checks.split(",") if n]
    links = {}
    try:
        for r in failing_checks(repo, a.pr):
            links.setdefault(r.get("name"), r.get("link") or "")
        names = names or list(links)
    except Exception:  # noqa: BLE001 - the record still names the checks it was handed
        pass
    rec = build(a.pr, a.head, names, lambda name: _job_log(repo, links.get(name, "")))
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(rec, fh, indent=2)
    os.replace(tmp, path)
    print(summary(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

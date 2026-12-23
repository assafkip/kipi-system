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
ignores a record for another head. A reader that can see the checks also retires
the record when they have all turned green on the SAME head (a re-run, not a push),
so a recovered PR is reviewed instead of suppressed.

Usage:
  ci_red.py write --records DIR --slug OWNER/REPO --pr N --head SHA --checks a,b [--repo OWNER/REPO]
  ci_red.py read  --records DIR --slug OWNER/REPO --pr N --head SHA [--repo OWNER/REPO]
                                                        # exit 0 + "check: line", else 1
"""
from __future__ import annotations

import argparse
import importlib.util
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


def record_checks(rec: dict) -> list:
    """The check names a record is about. A record always names at least one."""
    names = [n for n in (rec.get("checks") or []) if n]
    if not names and rec.get("check"):
        names = [rec["check"]]
    return names


def recovered(rec: dict, buckets: dict) -> bool:
    """True only when every check the record names is present and green.

    `buckets` maps check name to gh's bucket (pass/fail/pending/skipping/cancel).
    A missing name, a pending check or an unreadable board is NOT green: the
    record keeps suppressing until the checks are observed passing, so a gh
    hiccup cannot turn into a page that says CI recovered when it did not.
    """
    names = record_checks(rec)
    if not names:
        return False
    return all(buckets.get(n) in ("pass", "skipping") for n in names)


def clear(path: str) -> None:
    """Remove a record whose red is over, so a later red on this head writes fresh."""
    try:
        os.unlink(path)
    except OSError:
        pass


def current_buckets(repo: str, pr) -> dict:
    """{check name: bucket} from gh, or {} when gh cannot answer.

    Empty is deliberately the safe answer: recovered() then keeps the record,
    which is the old behaviour, not a false "CI is green".
    """
    try:
        p = subprocess.run(["gh", "pr", "checks", str(pr), "-R", repo,
                            "--json", "name,bucket"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    try:
        rows = json.loads(p.stdout or "[]")
    except ValueError:
        return {}
    if not isinstance(rows, list):
        return {}
    return {r.get("name"): r.get("bucket") for r in rows
            if isinstance(r, dict) and r.get("name")}


_CI_REDRIVE = None


def _ci_redrive():
    """ci-redrive's module, imported not copied: it owns what counts as CI."""
    global _CI_REDRIVE
    if _CI_REDRIVE is None:
        spec = importlib.util.spec_from_file_location(
            "ci_redrive", os.path.join(HERE, "ci-redrive.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CI_REDRIVE = mod
    return _CI_REDRIVE


def is_ci_check(name: str) -> bool:
    """True when a check name is real CI, not a review slot or a review gate.

    ci-redrive owns the rules and they are imported, not copied: it is the one
    place that decides what a red CI check is.
    """
    redrive = _ci_redrive()
    return not (redrive.is_reviewer_slot(name) or redrive.is_review_gate(name))


def record_ci_checks(rec: dict) -> list:
    """The record's check names that are real CI, not a review slot or gate."""
    return [n for n in record_checks(rec) if is_ci_check(n)]


def any_ci_red(buckets: dict) -> bool:
    """True when any current CI check is failing or cancelled.

    A record names only the checks red when the reviewer refused. A re-run can
    turn those green while another check is red on the same head, and that head
    still must not be reviewed. The reviewer's own verdict slots and a required
    review gate are not CI (ci-redrive's rules, imported not copied), so neither
    a REQUEST CHANGES status nor p1-gate's P1 can hold a recovered record open.
    """
    return any(bucket in ("fail", "cancel") and is_ci_check(name)
               for name, bucket in buckets.items())


def rollup_buckets(rollup, failed_states, failed_conclusions) -> dict:
    """{check name: bucket} from a gh pr list statusCheckRollup, both halves.

    The constants are passed in (ci-redrive's) so this does not become a second
    copy of the vocabulary that decides what red means.
    """
    out = {}
    for check in rollup or []:
        if not isinstance(check, dict):
            continue
        if check.get("__typename") == "StatusContext":
            name = check.get("context") or ""
            state = (check.get("state") or "").upper()
            if state in failed_states:
                bucket = "fail"
            elif state == "PENDING":
                bucket = "pending"
            elif state == "SUCCESS":
                bucket = "pass"
            else:
                bucket = state.lower()
        else:
            name = check.get("name") or ""
            if (check.get("status") or "").upper() != "COMPLETED":
                bucket = "pending"
            else:
                conclusion = (check.get("conclusion") or "").upper()
                if conclusion in failed_conclusions:
                    bucket = "fail"
                elif conclusion == "SKIPPED":
                    bucket = "skipping"
                elif conclusion in ("SUCCESS", "NEUTRAL"):
                    bucket = "pass"
                else:
                    bucket = conclusion.lower()
        if name:
            out[name] = bucket
    return out


def read_live(path: str, head: str, repo: str, pr):
    """read(), but a record whose CI checks have all turned green is cleared and None.

    Clearing needs the whole head to be clear, not only the checks the record
    happened to name: a re-run can move the red to another check, and that head
    still must not be reviewed. The reviewer's own verdict slots and a required
    review gate are not CI, so a record naming only those is not a CI-red record
    at all, and neither can hold a recovered one open.
    """
    rec = read(path, head)
    if rec is None:
        return None
    buckets = current_buckets(repo, pr)
    if any_ci_red(buckets):
        return rec
    ci_names = record_ci_checks(rec)
    if not ci_names:
        clear(path)
        return None
    if all(buckets.get(n) in ("pass", "skipping") for n in ci_names):
        clear(path)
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
        # With --repo the record is validated against the PR's checks RIGHT NOW:
        # green checks on the same head make it history, not a live red.
        rec = read_live(path, a.head, a.repo, a.pr) if a.repo else read(path, a.head)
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

#!/usr/bin/env python3
"""What GitHub says about the tests of ONE commit, as text for the reader of a pull request.

    review-ci-state.py --repo owner/name --sha <commit> [--files-from FILE] [--record-out FILE]

why (ASK-7973, 2026-12-24): the read of PR 1576 took 96 minutes and gave no verdict. 87 of them
went into test files that GitHub had already run green on the same commit; one took over 580
seconds three times here and 38 there. pr-review-agent.sh puts this text in the first message.

BY COMMIT, never by change number: a push between the two questions would give the reader the
state of another commit. So each row must carry the sha that was asked for.
A state is green only when GitHub said so. No answer, half an answer or no row is "not known".

It reads GitHub only. --record-out gets one line for each test file in GitHub's record. That record
is the one of `validate`. The check `verify` runs the changed test files of its own suites and names
none: on PR 1508 three changed files looked not run and were green there. So a file without a row is
"not in this record", never "not run".
Always exit 0 with a State line: a review does not stop because GitHub did not answer.
"""
import argparse
import io
import json
import re
import subprocess
import zipfile
from pathlib import Path

ASK_SECONDS = 15
BAD = {"failure", "cancelled", "timed_out", "startup_failure", "action_required"}
# The reviewer's own checks. The hosted reviewer runs this inside GitHub and would wait on itself.
OWN = re.compile(r"(kipi/|reviewer[ -])", re.I)
IS_TEST = re.compile(r"(^|/)test[-_][^/]*\.(py|sh)$")
SAYS = {"ran": "passed", "failed": "FAILED", "timeout": "FAILED (over its time limit)"}


def gh(path, *flags):
    """The bytes GitHub answers, or None."""
    try:
        r = subprocess.run(["gh", "api", path, *flags], capture_output=True, timeout=ASK_SECONDS,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def rows_of(path, key, sha):
    """The rows for this commit, the reviewer's own left out; None when GitHub gave no usable list."""
    try:
        rows = json.loads(gh(path) or b"")[key]
        return [r for r in rows if r["head_sha"] == sha and not OWN.match(r["name"])]
    except (ValueError, KeyError, TypeError):
        return None


def state_of(checks, runs):
    """(state, names). PURE."""
    road = {r.get("check_suite_id") for r in runs or [] if r.get("name") == "road"}
    road.discard(None)
    runs = [r for r in runs or [] if r.get("name") != "road"]
    checks = [c for c in checks or [] if (c.get("check_suite") or {}).get("id") not in road]
    if not checks or not runs:
        return "not known", []
    # A run that fails before its first job makes no row among the checks, so the checks of another
    # workflow alone said green (PR 1721, round 1). Only the newest run of a workflow counts: an
    # edit of the pull request cancels the one before it.
    newest = {}
    for r in sorted(runs, key=lambda r: r["id"]):
        newest[r["name"], r.get("event")] = r
    bad = sorted({c["name"] for c in [*checks, *newest.values()] if c.get("conclusion") in BAD})
    if bad:
        return "red", bad
    # The runs count too: GitHub makes the row of the last job only when the jobs before it
    # end, so for a while every row is a success and nothing has been tested.
    open_ = sorted({r["name"] for r in [*checks, *runs] if r.get("status") != "completed"})
    return ("running", open_) if open_ else ("green", []) if any(
        c.get("conclusion") in ("success", "neutral") for c in checks) else ("not known", [])


def record(repo, runs):
    """{test file: its row} from the newest tests-ran record of these runs, or {}."""
    for run in sorted(runs or [], key=lambda r: r["id"], reverse=True):
        try:
            arts = json.loads(gh(f"repos/{repo}/actions/runs/{run['id']}/artifacts?per_page=100") or b"")["artifacts"]
            for a in arts:
                if a["name"] == "tests-ran" and not a["expired"]:
                    z = zipfile.ZipFile(io.BytesIO(gh(f"repos/{repo}/actions/artifacts/{a['id']}/zip") or b""))
                    return {r["path"]: r for r in json.loads(z.read(z.namelist()[0]))["rows"]}
        except (ValueError, KeyError, TypeError, IndexError, zipfile.BadZipFile):
            continue
    return {}


def line(path, row):
    if row is None:
        return f"{path}: not in this record"
    return f"{path}: {SAYS.get(row.get('state'), row.get('state'))}, {row.get('seconds', '?')} s"


def text(sha, state, names, ran, files):
    """PURE."""
    out = [f"State: {state}" + (f". {', '.join(names)}" if names else "."), f"Commit: {sha}"]
    if ran:
        bad = sorted(p for p, r in ran.items() if r.get("state") in ("failed", "timeout"))
        out.append(f"GitHub's record: {len(ran)} test files on this commit, merged with main; "
                   + (f"{len(bad)} failed: {', '.join(bad[:20])}." if bad else "none failed."))
        out += [f"- {line(p, ran.get(p))}" for p in sorted({f for f in files if IS_TEST.search(f)})]
    else:
        out.append("There is no record of the single test files for this commit.")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--files-from")
    ap.add_argument("--record-out")
    a = ap.parse_args()
    checks = runs = None
    if re.fullmatch(r"[\w.-]+/[\w.-]+", a.repo) and re.fullmatch(r"[0-9a-f]{40}", a.sha):
        checks = rows_of(f"repos/{a.repo}/commits/{a.sha}/check-runs?per_page=100", "check_runs", a.sha)
        runs = rows_of(f"repos/{a.repo}/actions/runs?head_sha={a.sha}&per_page=100", "workflow_runs", a.sha)
    ran = record(a.repo, runs)
    if a.record_out:
        Path(a.record_out).write_text("".join(line(p, r) + "\n" for p, r in sorted(ran.items())))
    try:
        files = Path(a.files_from).read_text().split("\n") if a.files_from else []
    except OSError:
        files = []
    print(text(a.sha, *state_of(checks, runs), ran, files))


if __name__ == "__main__":
    main()

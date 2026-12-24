#!/usr/bin/env python3
"""A ticket's repeats run on GitHub, one machine per pass (ASK-7719, RCA class C21).

WHY. `issue_runner.py verify` repeated a ticket's own checks 5 times on the founder's Mac, one
after the other, inside 20 minutes. On 2026-12-23 one ticket needed 523 s a pass, so no result
could ever close it, and two tickets each wrote a private script that read a GitHub run.

THE PASSES. `prove()` starts .github/workflows/ticket-passes.yml ON THE DEFAULT BRANCH and hands
it the commit, its tree and the checks. Each pass is its own machine. It checks out the commit,
runs the checks with the default branch's copy of this file, and is red when a check fails, runs
fewer tests than the Mac ran, or runs nothing. `prove()` then reads the run from GitHub's API.

WHAT CANNOT PASS, and what refuses it (test_ticket_passes.py has one test for each):
  another tree               the run's title carries the tree, and the pass checks it
  other checks               the title carries their sha256, and the pass checks it
  fewer passes, one missing  the green jobs are counted by name
  red, cancelled, unfinished the run and every job must have ended in success
  a check that did not run   the pass compares its count with the Mac's
  re-run until green         only attempt 1 counts, and a red check on a tree stands
  an own workflow file       the run's commit is on the default branch and its file is today's
  a branch or tag named main same rule: the commit is not in the default branch's history
  a receipt that names its own branch or a smaller count   GitHub says which branch is the
                             default, and the pull request's own size says how many passes
  a result typed in a file   nothing here reads one. ci_reverify.py asks GitHub again on the PR,
                             so a fake `gh` on the Mac does not reach a merge
LIMIT. The ticket's own test code can print a false count. That is as true of a local run, and
that code is in the diff the reviewer reads.

NO ANSWER IS NOT A PASS. No gh, no workflow, no reply or no end in time raises NoAnswer, and
the caller repeats on the Mac as before.

stdlib only. Usage on GitHub: ticket_passes.py inputs|run (reads TREE, DIGEST, CHECKS).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

WORKFLOW = "ticket-passes.yml"
WORKFLOW_PATH = f".github/workflows/{WORKFLOW}"
CHECK_STEP = "The ticket's checks"
# Below this, GitHub is slower than the Mac: a machine needs about 40 s before the first test.
LOCAL_REPEATS_S = 60.0
LOCAL_REPEATS_ENV = "KIPI_LOCAL_REPEATS_S"  # lower-only, like KIPI_VERIFY_BUDGET_S
WAIT_S = 1200.0
POLL_S = 10.0
_MAC_ONLY = re.compile(r"^\s*@pytest\.mark\.mac_only\b|^pytestmark\b.*\bmac_only\b|^#\s*mac_only\b", re.M)


class NoAnswer(Exception):
    """GitHub cannot prove this now. The caller repeats on the Mac."""


class NotThere(Exception):
    """GitHub could, but the code is not on GitHub yet."""


class Red(Exception):
    """GitHub answered, and the answer is not a proof."""


def _api(path: str, *args: str, tries: int = 3):
    last = ""
    for i in range(tries):
        try:
            r = subprocess.run(["gh", "api", path, *args], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise NoAnswer(f"gh: {type(exc).__name__}") from exc
        if r.returncode == 0:
            try:
                return json.loads(r.stdout) if r.stdout.strip() else {}
            except ValueError as exc:
                raise NoAnswer("GitHub's answer is not JSON") from exc
        last = (r.stderr or r.stdout).strip()[:200]
        if re.search(r"HTTP 4(04|22)", last):
            break  # an answer, not an outage
        if i < tries - 1:
            time.sleep(2)
    raise NoAnswer(f"GitHub did not answer for {path.split('?')[0]}: {last}")


def _git(root, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def slug(root) -> str:
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", _git(root, "remote", "get-url", "origin"))
    if not m:
        raise NoAnswer("origin is not a GitHub repo")
    return m.group(1)


def default_branch(repo: str) -> str:
    """From GitHub, never from the clone or a receipt: whoever names the branch names the judge."""
    name = _api(f"repos/{repo}").get("default_branch")
    if not name:
        raise NoAnswer("GitHub named no default branch")
    return name


def payload(checks: list[tuple[str, int | None]]) -> str:
    return json.dumps([{"command": c, "ran": n} for c, n in checks], separators=(",", ":"))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def title(tree: str, checks_digest: str) -> str:
    """What ticket-passes.yml's `run-name` renders. The default branch's file writes it."""
    return f"ticket passes {tree} {checks_digest}"


def is_mac_only(root, files: list[str]) -> bool:
    return any(_MAC_ONLY.search((Path(root) / f).read_text(encoding="utf-8", errors="replace")) for f in files)


def local_repeats_s() -> float:
    try:
        return min(LOCAL_REPEATS_S, float(os.environ[LOCAL_REPEATS_ENV]))
    except (KeyError, ValueError):
        return LOCAL_REPEATS_S


# ---- reading a run -------------------------------------------------------------

def read_run(repo: str, run_id: int, branch: str) -> dict:
    run = _api(f"repos/{repo}/actions/runs/{run_id}")
    head = run.get("head_sha") or ""
    at = f"repos/{repo}/contents/{WORKFLOW_PATH}?ref="
    return {
        "run": run,
        "jobs": _api(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=all&per_page=100").get("jobs") or [],
        # The merge base is the run's own commit only when that commit is in the branch's history.
        "base": (_api(f"repos/{repo}/compare/{head}...{branch}").get("merge_base_commit") or {}).get("sha"),
        "file_there": _api(at + head).get("sha"),
        "file_now": _api(at + branch).get("sha"),
    }


def check_was_red(jobs: list[dict]) -> bool:
    """A pass whose setup broke says nothing about the code. One whose checks failed does."""
    return any(s.get("name") == CHECK_STEP and s.get("conclusion") == "failure"
               for j in jobs for s in j.get("steps") or [])


def problems(facts: dict, want_title: str, n: int, branch: str) -> list[str]:
    """Why this run does not prove `n` passes of `want_title`. Empty means it does."""
    run, jobs, out = facts["run"], facts["jobs"], []
    if run.get("display_title") != want_title:
        out.append("it tested another tree or other checks")
    if (run.get("path") or "").split("@")[0] != WORKFLOW_PATH or run.get("event") != "workflow_dispatch" \
            or run.get("head_branch") != branch:
        out.append(f"it is not a run of {WORKFLOW_PATH} on {branch}")
    if not run.get("head_sha") or facts["base"] != run["head_sha"]:
        out.append(f"the commit its workflow came from is not on {branch}")
    if not facts["file_now"] or facts["file_there"] != facts["file_now"]:
        out.append(f"its workflow file is not the one on {branch}")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        out.append(f"it ended {run.get('conclusion') or run.get('status')}")
    if run.get("run_attempt") != 1:
        out.append("it was run again, and only the first attempt counts")
    green = {j.get("name") for j in jobs if j.get("conclusion") == "success"
             and any(s.get("name") == CHECK_STEP and s.get("conclusion") == "success" for s in j.get("steps") or [])}
    passed = sum(f"pass {i}" in green for i in range(1, n + 1))
    if passed < n or len(green) != len(jobs):
        out.append(f"{passed} of {n} passes are green")
    return out


# ---- the Mac's side ------------------------------------------------------------

def prove(root, checks: list[tuple[str, int | None]], n: int, dirty: list[str], wait_s: float = WAIT_S) -> dict:
    """`n` green passes of `checks` on HEAD's tree, read from GitHub. Raises when there are not."""
    repo = slug(root)
    branch = default_branch(repo)
    listing = f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=100"
    # First, because a repo without the workflow gets today's behaviour and no new demand.
    earlier = _api(listing).get("workflow_runs") or []
    if dirty:
        raise NotThere(f"{dirty[0]} is not committed" + (f", and {len(dirty) - 1} more" if len(dirty) > 1 else ""))
    commit, tree = _git(root, "rev-parse", "HEAD"), _git(root, "rev-parse", "HEAD^{tree}")
    try:
        _api(f"repos/{repo}/commits/{commit}")
    except NoAnswer as exc:
        if re.search(r"HTTP 4(04|22)", str(exc)):
            raise NotThere(f"commit {commit[:10]} is not pushed") from exc
        raise
    text = payload(checks)
    want = title(tree, digest(text))
    deadline = time.monotonic() + wait_s

    def record(run: dict) -> dict:
        return {"repo": repo, "run_id": run["id"], "url": run.get("html_url"), "commit": commit, "tree": tree,
                "checks": text, "n": n}

    waiting = None
    for run in [r for r in earlier if r.get("display_title") == want]:
        if run.get("status") != "completed":
            waiting = waiting or run
            continue
        facts = read_run(repo, run["id"], branch)
        if check_was_red(facts["jobs"]):
            # Starting over until it is green would hide the test that fails some of the time.
            raise Red(f"these checks already failed on this code ({run.get('html_url')}). Fix the test or the code")
        if not problems(facts, want, n, branch):
            return record(run)
    if waiting is None:
        known = {r["id"] for r in earlier}
        body = {"commit": commit, "tree": tree, "digest": digest(text), "checks": text,
                "passes": json.dumps(list(range(1, n + 1)))}
        _api(f"repos/{repo}/actions/workflows/{WORKFLOW}/dispatches", "-X", "POST", "-f", f"ref=refs/heads/{branch}",
             *[a for k, v in body.items() for a in ("-f", f"inputs[{k}]={v}")], tries=1)
        print(f"{n} passes started on GitHub for {commit[:10]}", file=sys.stderr, flush=True)
    while True:
        if waiting is None:
            waiting = next((r for r in _api(listing).get("workflow_runs") or []
                            if r.get("display_title") == want and r["id"] not in known), None)
        elif waiting.get("status") != "completed":
            waiting = _api(f"repos/{repo}/actions/runs/{waiting['id']}")
        if waiting and waiting.get("status") == "completed":
            bad = problems(read_run(repo, waiting["id"], branch), want, n, branch)
            if bad:
                raise Red(f"{'; '.join(bad)} ({waiting.get('html_url')})")
            return record(waiting)
        if time.monotonic() >= deadline:
            raise NoAnswer(f"the passes did not end in {wait_s / 60:.0f} min" + (f" ({waiting.get('html_url')})" if waiting else ""))
        time.sleep(POLL_S)


def recheck(root, rec: dict, required: list[str], repo: str, floor: int) -> list[str]:
    """ci_reverify's question: does GitHub, asked from GitHub, still say what the receipt says?

    The receipt is the thing on trial, so it supplies no rule. `floor` (the passes this pull
    request's size asks for) and the branch come from outside it (PR #1569 round 1)."""
    try:
        commands = [c["command"] for c in json.loads(rec["checks"])]
        commit, tree, n = rec["commit"], rec["tree"], int(rec["n"])
        run_id = int(rec["run_id"])
    except (KeyError, TypeError, ValueError) as exc:
        return [f"the receipt's GitHub passes cannot be read ({type(exc).__name__})"]
    out = []
    if rec.get("repo") != repo:
        out.append(f"the passes ran in {rec.get('repo')}, not in {repo}")
    if n < floor:
        out.append(f"{n} passes, and this change asks for {floor}")
    if not commands or not set(commands) <= set(required):
        out.append("the passes ran checks the spec does not name")
    if _git(root, "rev-parse", f"{commit}^{{tree}}") != tree:
        out.append("the tree in the receipt is not that commit's tree")
    if subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", str(commit), "HEAD"],
                      capture_output=True).returncode:
        out.append("the commit the passes ran on is not in this pull request")
    if out:
        return out
    try:
        branch = default_branch(repo)
        return problems(read_run(repo, run_id, branch), title(tree, digest(rec["checks"])), n, branch)
    except NoAnswer as exc:
        return [f"COULD NOT READ the passes ({exc}). Run this job again"]


# ---- GitHub's side -------------------------------------------------------------

def _inputs() -> int:
    bad = []
    if _git(".", "rev-parse", "HEAD^{tree}") != os.environ["TREE"]:
        bad.append("the checked-out code is not the tree this run is named after")
    if digest(os.environ["CHECKS"]) != os.environ["DIGEST"]:
        bad.append("the checks are not the ones this run is named after")
    print("\n".join(f"RED: {b}" for b in bad) or "ok: the tree and the checks are the ones in the title")
    return 1 if bad else 0


def _run() -> int:
    import issue_runner as ir
    paths, red = ir.Paths(Path.cwd()), 0
    for row in json.loads(os.environ["CHECKS"]):
        command, want = row["command"], row["ran"]
        print(f"::group::{command}", flush=True)
        r = subprocess.run(command, shell=True, capture_output=True, text=True, env=ir._count_env(dict(os.environ)))
        print((r.stdout + r.stderr)[-20000:])
        print("::endgroup::")
        got = ir._defined_vs_ran(paths, command, r.stdout, r.stderr, shell_cases=True)
        why = ""
        if r.returncode:
            why = f"exit {r.returncode}"
        elif got["status"] == "refused":
            why = got["reason"]
        elif want is not None and got.get("ran", 0) < want:
            why = (f"{got.get('ran', 0)} tests ran here and {want} on the Mac. A test that can only run on the "
                   "Mac carries @pytest.mark.mac_only (a shell test: a line `# mac_only`)")
        red += bool(why)
        print(f"{'RED' if why else 'ok'}: {command}: {why or str(got.get('ran', 'no count')) + ' ran'}", flush=True)
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit({"inputs": _inputs, "run": _run}[sys.argv[1]]())

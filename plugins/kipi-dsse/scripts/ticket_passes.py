#!/usr/bin/env python3
"""A ticket's repeats run on GitHub, one machine per pass (ASK-7719, RCA class C21).

WHY. `issue_runner.py verify` repeated a ticket's own checks 5 times on the founder's Mac, one
after the other, inside 20 minutes. On 2026-12-23 one ticket needed 523 s a pass, so no result
could ever close it, and two tickets each wrote a private script that read a GitHub run.

WHO DECIDES. Two doors ask GitHub, and neither believes a file:
  prove()    on the Mac, for `verify` and `repeats`. It starts .github/workflows/ticket-passes.yml
             on the default branch, or takes a run that is there, and writes down which one.
  recheck()  on the pull request, for ci_reverify.py. It works out for itself what GitHub must
             hold: the checks from the spec, the passes from the change's size, the default
             branch from GitHub. The receipt only says which run to look at. A receipt that says
             nothing, or that the repeats ran on the Mac, is refused like a wrong one when the ticket's
             checks are slow. `issue_runner.py repeats <issue>` gets the passes after the fact.
The first version (PR #1569, taken out by #1578) let the receipt supply those rules.

THE RULES, each with a test in test_ticket_passes.py:
  red wins         a check that failed on this code refuses every pass of it, in any order, from
                   any run, however old. `code` is the tree without .prd-os/, so a receipt or a
                   spec edit does not wash a red away. A commit that changes any other file starts
                   a new count, and that is the one exit from a random red.
  same code        the title carries the tree, the code, the checks and the number of passes. The
                   pass holds its checkout to them before anything runs. On the pull request the
                   ticket's own files must still be the ones that ran.
  all the passes   counted by job name, each with a green check step, first attempt only.
  main's judge     the run comes from the default branch, with the workflow and the scripts that
                   were there when it started. A later edit does not void it.
  no answer        no gh, no reply, no machine, no end in time: the caller repeats on the Mac and
                   says so. That lets a ticket go on. It is not a pass on the pull request.
LIMITS. A commit that changes nothing of worth also starts a new count; the pull request shows it.
The ticket's own test code can print a false count; that is as true of a local run, and it
is in the diff the reviewer reads. Somebody with write access can delete a run on GitHub.

stdlib only. Usage on GitHub: ticket_passes.py inputs|run (reads TREE, CODE, DIGEST, CHECKS, COUNT, PASSES).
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
SCRIPTS = "plugins/kipi-dsse/scripts"
CHECK_STEP = "The ticket's checks"
RECORDS = b".prd-os/"
LOCAL_REPEATS_S = 60.0
WAIT_S = 1200.0
POLL_S = 10.0
_MAC_ONLY = re.compile(r"^\s*@pytest\.mark\.mac_only\b|^pytestmark\b.*\bmac_only\b|^#\s*mac_only\b", re.M)
_TITLE = re.compile(r"ticket passes ([0-9a-f]{40}) ([0-9a-f]{40}) ([0-9a-f]{40}) x(\d+)")
_RUN = "{id,display_title,path,event,head_branch,head_sha,status,conclusion,run_attempt,created_at,html_url}"


WAY_OUT = ("Read that run. A random red is a fault in the test: mend it. A commit that changes the code or a test "
           "starts a new count; asking again, or a commit of records only, does not")


class NoAnswer(Exception):
    """GitHub cannot prove this now. The caller repeats on the Mac."""


class NoWorkflow(NoAnswer):
    """This repo's default branch has no ticket-passes.yml, so its repeats run on the Mac."""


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
        raise NoWorkflow("origin is not a GitHub repo")
    return m.group(1)


def default_branch(repo: str) -> str:
    """From GitHub, never from the clone or a receipt: whoever names the branch names the judge."""
    name = _api(f"repos/{repo}").get("default_branch")
    if not name:
        raise NoAnswer("GitHub named no default branch")
    return name


def judge_at(repo: str, ref: str) -> tuple:
    """The ids of what decides a pass at `ref`: the workflow file and the scripts folder."""
    try:
        flow = _api(f"repos/{repo}/contents/{WORKFLOW_PATH}?ref={ref}").get("sha")
    except NoAnswer as exc:
        if "HTTP 404" in str(exc):
            raise NoWorkflow(f"{repo} has no {WORKFLOW} on {ref}") from exc
        raise
    return flow, _api(f"repos/{repo}/git/trees/{ref}:{SCRIPTS}").get("sha")


# ---- the name of a proof -------------------------------------------------------

def code_id(root, rev: str) -> str:
    """The tree without the runner's own records. "" when git cannot read it."""
    r = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "--full-tree", rev], capture_output=True)
    if r.returncode != 0:
        return ""
    keep = [e for e in r.stdout.split(b"\0") if e and not e.split(b"\t", 1)[1].startswith(RECORDS)]
    return hashlib.sha256(b"\0".join(keep)).hexdigest()[:40]


def payload(rows: list[dict]) -> str:
    """The checks a run is asked for, with the counts the Mac read."""
    return json.dumps([{"command": r["command"], "ran": r.get("ran"), "skipped": r.get("skipped")} for r in rows],
                      separators=(",", ":"))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:40]


def title(tree: str, code: str, checks_digest: str, n: int) -> str:
    """What ticket-passes.yml's `run-name` renders. The default branch's file writes it."""
    return f"ticket passes {tree} {code} {checks_digest} x{n}"


def named(run: dict) -> tuple | None:
    m = _TITLE.fullmatch(run.get("display_title") or "")
    return (m[1], m[2], m[3], int(m[4])) if m else None


def local_repeats_s() -> float:
    """Repeats that take less than this stay on the Mac: starting machines would be slower."""
    try:
        return float(os.environ.get("KIPI_LOCAL_REPEATS_S", LOCAL_REPEATS_S))
    except ValueError:
        return LOCAL_REPEATS_S


def is_mac_only(root, files: list[str]) -> bool:
    return any(_MAC_ONLY.search((Path(root) / f).read_text(encoding="utf-8", errors="replace")) for f in files)


# ---- reading runs --------------------------------------------------------------

def _all(path: str, key: str, fields: str) -> list[dict]:
    """Every row of a listing. No `event` or `branch` filter on purpose: with one, GitHub stops
    at 1,000 runs, and a red run past that would be forgotten (measured 2026-12-23)."""
    rows: dict = {}
    page, total = 1, None
    while True:
        got = _api(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}",
                   "--jq", f"{{total_count, {key}: [.{key}[] | {fields}]}}")
        part = got.get(key) or []
        total = got.get("total_count", 0) if total is None else total
        rows.update((r["id"], r) for r in part)
        if len(part) < 100:
            break
        page += 1
    if len(rows) < total:
        raise NoAnswer(f"GitHub listed {len(rows)} of {total} {key}")
    return list(rows.values())


def runs_of(repo: str, code: str) -> list[dict]:
    """Every run of the workflow on this code, newest first. One call per 100 runs ever made: the
    API cannot search a title. When that is too many, keep a red mark per code in its own ref."""
    rows = _all(f"repos/{repo}/actions/workflows/{WORKFLOW}/runs", "workflow_runs", _RUN)
    return [r for r in rows if (named(r) or ("", ""))[1] == code]


def jobs_of(repo: str, run_id: int) -> list[dict]:
    return _all(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=all", "jobs",
                "{id,name,conclusion,steps:[(.steps // [])[]|{name,conclusion}]}")


def _step(job: dict) -> str | None:
    return next((s.get("conclusion") for s in job.get("steps") or [] if s.get("name") == CHECK_STEP), None)


def check_was_red(jobs: list[dict]) -> bool:
    """A pass whose setup broke says nothing about the code. One whose checks failed does."""
    return any(_step(j) == "failure" for j in jobs)


def red_run(repo: str, runs: list[dict]) -> str:
    """The address of a run whose checks failed, or "". A run that ended green holds none, unless
    it was started again: then the first attempt may have been the red one."""
    for run in runs:
        if run.get("conclusion") == "success" and run.get("run_attempt") == 1:
            continue
        if check_was_red(jobs_of(repo, run["id"])):
            return run.get("html_url") or str(run["id"])
    return ""


def read_run(repo: str, run_id: int, branch: str) -> dict:
    run = _api(f"repos/{repo}/actions/runs/{run_id}")
    there, since = run.get("head_sha") or "", run.get("created_at") or ""
    tips = _api(f"repos/{repo}/commits?sha={branch}&until={since}&per_page=1", "--jq", "[.[]|{sha}]")
    then = tips[0]["sha"] if tips else ""
    # A tag or a branch that is also called like the default one hands out its own judge, and its
    # commit is not the tip. Then both parts of the judge must equal the tip's of that moment.
    return {"run": run, "jobs": jobs_of(repo, run_id),
            "judge_ok": bool(then) and (there == then or judge_at(repo, there) == judge_at(repo, then))}


def problems(facts: dict, tree: str, code: str, checks_digest: str, n: int, branch: str) -> list[str]:
    """Why this run does not prove `n` passes of these checks on this tree. Empty means it does."""
    run, jobs, out = facts["run"], facts["jobs"], []
    name = named(run)
    if not name or name[:3] != (tree, code, checks_digest):
        out.append("it tested another tree or other checks")
    if (run.get("path") or "").split("@")[0] != WORKFLOW_PATH or run.get("event") != "workflow_dispatch" \
            or run.get("head_branch") != branch:
        out.append(f"it is not a run of {WORKFLOW_PATH} on {branch}")
    if not facts["judge_ok"]:
        out.append(f"its workflow or its scripts are not the ones {branch} had when it started")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        out.append(f"it ended {run.get('conclusion') or run.get('status')}")
    if run.get("run_attempt") != 1:
        out.append("it was run again, and only the first attempt counts")
    green = {j.get("name") for j in jobs if j.get("conclusion") == "success" and _step(j) == "success"}
    passed = sum(f"pass {i}" in green for i in range(1, n + 1))
    if passed < n or len(green) != len(jobs):
        out.append(f"{passed} of {n} passes are green")
    return out


# ---- the Mac's door ------------------------------------------------------------

class Ready:
    """HEAD, as GitHub has it. `ready()` makes one before the checks run, so a ticket that must
    push first, or whose code is already red, hears it before it spends minutes."""

    def __init__(self, root, repo: str, branch: str, judge: tuple, commit: str):
        self.repo, self.branch, self.judge, self.commit = repo, branch, judge, commit
        self.tree, self.code = _git(root, "rev-parse", "HEAD^{tree}"), code_id(root, "HEAD")

    def runs(self) -> list[dict]:
        found = runs_of(self.repo, self.code)
        red = red_run(self.repo, found)
        if red:
            raise Red(f"a check already failed on this code ({red}). {WAY_OUT}")
        return found


def ready(root, dirty: list[str]) -> Ready:
    repo = slug(root)
    branch = default_branch(repo)
    judge = judge_at(repo, branch)
    if dirty:
        more = f" and {len(dirty) - 1} more" if len(dirty) > 1 else ""
        raise NotThere(f"{dirty[0]}{more} is not committed")
    commit = _git(root, "rev-parse", "HEAD")
    at = Ready(root, repo, branch, judge, commit)
    at.runs()       # before the push is asked for: a new commit with only records is the same code
    try:
        _api(f"repos/{repo}/commits/{commit}", "--jq", "{sha}")
    except NoAnswer as exc:
        if re.search(r"HTTP 4(04|22)", str(exc)):
            raise NotThere(f"commit {commit[:9]} is not pushed") from exc
        raise
    return at


def run_url(repo: str, run_id: int) -> str:
    return f"https://github.com/{repo}/actions/runs/{run_id}"


def prove(at: Ready, rows: list[dict], n: int, wait_s: float = WAIT_S) -> dict:
    """`n` green passes of `rows` on `at`, read from GitHub. Raises when there are not.

    What comes back goes into the receipt, which is public: the run's number, two commit-like ids
    and the test counts. The commands stay in the spec, where recheck() reads them."""
    text = payload(rows)
    want, earlier = (at.tree, at.code, digest(text)), at.runs()
    same = [r for r in earlier if named(r)[:3] == want and named(r)[3] >= n and r.get("head_branch") == at.branch]

    def record(run: dict) -> dict:
        return {"where": "github", "run_id": run["id"], "commit": at.commit, "tree": at.tree, "n": n,
                "counts": [{"ran": r.get("ran"), "skipped": r.get("skipped")} for r in rows]}

    for run in same:
        # An older judge may have had a fault that main has mended since, so ask again then.
        if run.get("status") == "completed" and judge_at(at.repo, run["head_sha"]) == at.judge \
                and not problems(read_run(at.repo, run["id"], at.branch), *want, n, at.branch):
            return record(run)
    waiting = next((r for r in same if r.get("status") != "completed"), None)
    if waiting is None:
        body = {"commit": at.commit, "tree": at.tree, "code": at.code, "digest": want[2], "checks": text,
                "count": str(n), "passes": json.dumps(list(range(1, n + 1)))}
        _api(f"repos/{at.repo}/actions/workflows/{WORKFLOW}/dispatches", "-X", "POST", "-f",
             f"ref=refs/heads/{at.branch}", *[a for k, v in body.items() for a in ("-f", f"inputs[{k}]={v}")], tries=1)
    known, deadline = {r["id"] for r in earlier}, time.monotonic() + wait_s
    while True:
        if waiting is None:
            waiting = next((r for r in runs_of(at.repo, at.code)
                            if r["id"] not in known and named(r) == (*want, n)), None)
        else:
            waiting = _api(f"repos/{at.repo}/actions/runs/{waiting['id']}", "--jq", _RUN)
        if waiting is not None and waiting.get("status") == "completed":
            break
        if time.monotonic() >= deadline:
            raise NoAnswer(f"the passes did not end in {wait_s / 60:.0f} minutes")
        time.sleep(POLL_S)
    facts = read_run(at.repo, waiting["id"], at.branch)
    at.runs()           # a red one, this or another that ended meanwhile, wins
    bad = problems(facts, *want, n, at.branch)
    if bad and all(_step(j) in (None, "skipped", "cancelled") for j in facts["jobs"]):
        raise NoAnswer(f"no pass got as far as the checks ({waiting.get('html_url')}: {'; '.join(bad)})")
    if bad:
        raise Red(f"{'; '.join(bad)} ({waiting.get('html_url')}). Verify again for a new run")
    return record(waiting)


# ---- the pull request's door ---------------------------------------------------

def recheck(root, said, need: dict, repo: str, floor: int, head: str, drift, slow: bool,
            wait_s: float = WAIT_S) -> list[str]:
    """Why GitHub does not prove the repeats this ticket needs. Empty means it does.

    The receipt is the thing on trial, so it supplies no rule. From outside it come `need` (the
    spec's own checks that GitHub can run, each with the count this machine read), `floor` (the
    passes the change's size asks for), `head` (the pull request's own commit), `drift(tree)` (the ticket's files that differ between that tree and head) and `slow`
    (the repeats would be long on this machine). A short ticket may repeat on the Mac, but a red
    run on its code refuses it all the same."""
    if not need:
        return []
    said = said if isinstance(said, dict) else {}
    tree = str(said.get("tree") or "")
    if not re.fullmatch(r"[0-9a-f]{40}", tree) or _git(root, "cat-file", "-t", tree) != "tree":
        tree = ""
    try:
        branch = default_branch(repo)
        try:
            judge_at(repo, branch)
        except NoWorkflow:
            return []
        deadline = time.monotonic() + wait_s
        for code in dict.fromkeys(code_id(root, t) for t in (head, tree) if t):
            while True:
                runs = runs_of(repo, code)
                if all(r.get("status") == "completed" for r in runs):
                    break
                if time.monotonic() >= deadline:
                    return ["a run on this code has not ended. Run this job again"]
                time.sleep(POLL_S)
            red = red_run(repo, runs)
            if red:
                return [f"a check failed on this code ({red}). {WAY_OUT}"]
        if said.get("where") != "github" and not slow:
            return []
        if said.get("where") != "github":
            return ["its receipt names no run on GitHub"
                    + (f" (it says: {said.get('where')}, {said.get('why')})" if said else "")]
        if len(said.get("counts") or []) != len(need):
            return [f"the passes ran {len(said.get('counts') or [])} of the {len(need)} checks the spec has now"]
        try:
            asked = [{"command": c, "ran": k["ran"], "skipped": k["skipped"]}
                     for c, k in zip(need, said["counts"])]
            run_id, n = int(said["run_id"]), int(said["n"])
        except (KeyError, TypeError, ValueError) as exc:
            return [f"its receipt cannot be read ({type(exc).__name__})"]
        out = [f"{p} changed after the passes" for p in drift(tree)[:3]] if tree else [
            "the tree the passes ran on is not in this pull request"]
        if n < floor:
            out.append(f"{n} passes, and this change asks for {floor}")
        for row, here in zip(asked, need.values()):
            if here is not None and (not isinstance(row["ran"], int) or row["ran"] + (row["skipped"] or 0) < here):
                out.append(f"the passes were asked for {row['ran']} tests of {row['command']!r}, and {here} ran here")
        # The title holds the checks' digest, so a run of other checks than the spec's is refused there.
        return out or problems(read_run(repo, run_id, branch), tree, code_id(root, tree), digest(payload(asked)), n, branch)
    except NoAnswer as exc:
        return [f"COULD NOT READ them ({exc}). Run this job again"]


# ---- one pass, on GitHub -------------------------------------------------------

def _inputs() -> int:
    bad = []
    if _git(".", "rev-parse", "HEAD^{tree}") != os.environ["TREE"] or code_id(".", "HEAD") != os.environ["CODE"]:
        bad.append("the checked-out code is not the tree this run is named after")
    if digest(os.environ["CHECKS"]) != os.environ["DIGEST"]:
        bad.append("the checks are not the ones this run is named after")
    if json.loads(os.environ["PASSES"]) != list(range(1, int(os.environ["COUNT"]) + 1)):
        bad.append("the passes are not the number this run is named after")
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

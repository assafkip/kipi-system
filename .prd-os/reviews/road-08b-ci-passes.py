#!/usr/bin/env python3
"""Read the five full passes of road-08b's tests on GitHub (ASK-3829).

usage: road-08b-ci-passes.py <run id> <proof commit>

WHY: one pass took 428 to 523 s on a shared Mac, and the issue runner needs five inside
1200 s. The passes ran on GitHub instead, one machine each. This check only reads that run,
and it is red unless
  - the run is on <proof commit>, finished, and green;
  - it holds exactly the five jobs `pass 1` to `pass 5`, each green;
  - every job has a green step per test file, and the step's name states the count (the
    workflow fails the step on any other count);
  - the workflow in <proof commit> demands those counts;
  - the code under test here is the code that ran there: nothing but .prd-os/ and the proof
    workflow differs.
It reads the public API, so it runs in CI too, where the checkout is a merge commit and the
PR's own commit is its second parent.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

REPO = "assafkip/kipi-system"
WORKFLOW = ".github/workflows/proof-ask-3829.yml"
PASSES = [f"pass {n}" for n in range(1, 6)]
STEPS = {"test_fable_escalation.py": 64, "test_cap_states.py": 87, "test_cap_keeps_the_work.py": 6}


def git(*args: str) -> str:
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"RED: git {args[0]} failed: {r.stderr.strip()[:200]}")
    return r.stdout


def api(path: str) -> dict:
    last = ""
    for _ in range(4):
        r = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"], capture_output=True, text=True)
        if r.returncode == 0:
            return json.loads(r.stdout)
        try:
            with urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/{path}", timeout=30) as res:
                return json.load(res)
        except (OSError, ValueError) as e:
            last = str(e)
        time.sleep(5)
    raise SystemExit(f"RED: GitHub could not be read: {last[:200]}")


def problems(run: dict, jobs: list, proof: str, changed: list, workflow: str) -> list:
    out = []
    if run.get("head_sha") != proof:
        out.append(f"the run is on {str(run.get('head_sha'))[:10]}, not on {proof[:10]}")
    if run.get("conclusion") != "success":
        out.append(f"the run ended {run.get('conclusion') or run.get('status')}")
    names = sorted(j.get("name", "") for j in jobs)
    if names != PASSES:
        out.append(f"the passes are {names}, not {PASSES}")
    for j in jobs:
        if j.get("conclusion") != "success":
            out.append(f"{j.get('name')} ended {j.get('conclusion')}")
        green = {s.get("name") for s in j.get("steps") or [] if s.get("conclusion") == "success"}
        out += [f"{j.get('name')} has no green step '{f}: {n} passed'"
                for f, n in STEPS.items() if f"{f}: {n} passed" not in green]
    out += [f"the workflow does not demand {n} for {f}" for f, n in STEPS.items()
            if f'"{f}: {n} passed"' not in workflow or f"'^{n} passed in '" not in workflow]
    other = [p for p in changed if p != WORKFLOW and not p.startswith(".prd-os/")]
    if other:
        out.append(f"the code here is not the code that ran: {', '.join(other[:5])}")
    return out


def main() -> int:
    run_id, proof = sys.argv[1:3]
    head = "HEAD"
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request" and len(git("log", "-1", "--format=%P").split()) == 2:
        head = "HEAD^2"
    if subprocess.run(["git", "cat-file", "-e", f"{proof}^{{commit}}"], capture_output=True).returncode:
        git("fetch", "-q", "origin", proof)
    changed = git("diff", "--name-only", proof, head).split("\n")
    if head == "HEAD":
        changed += git("diff", "--name-only", "HEAD").split("\n")
    run = api(f"actions/runs/{run_id}")
    jobs = api(f"actions/runs/{run_id}/jobs?per_page=100").get("jobs") or []
    bad = problems(run, jobs, proof, [c for c in changed if c], git("show", f"{proof}:{WORKFLOW}"))
    for b in bad:
        print(f"RED: {b}")
    if not bad:
        for j in jobs:
            print(f"ok: {j['name']}: " + ", ".join(f"{f} {n} passed" for f, n in STEPS.items()))
        print(f"{len(jobs)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

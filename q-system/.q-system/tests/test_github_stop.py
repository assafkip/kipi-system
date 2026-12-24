"""A stop at GitHub is noticed, costs nothing, and ends by itself with nobody touching it (ASK-7444).

A payment stop played from start to end against the dispatcher's own tick, on GitHub's real refusal of
2026-12-24. The fake GitHub below keeps state: while `paid` is off every run it is given ends in the
refusal, and when it is on a run starts. Nobody pushes and nobody writes or lifts a pause file.
"""
import json
import os

import pytest
from test_gh_not_started import HEAD, SCRIPTS, WHY, log, reader, reruns, tick, waits, older

GITHUB = r'''#!/usr/bin/env python3
import json, os, re, sys
w, a = os.environ["STUB"], sys.argv[1:]
open(w + "/log", "a").write(" ".join(a) + "\n")
hub = json.load(open(w + "/hub.json"))
runs = hub["runs"]
WHY = hub["why"]


def out(x):
    print(json.dumps(x))
    sys.exit(0)


def jobs(rid):
    r = runs[rid]
    return [{"id": int(rid) * 100 + r["attempt"], "name": "validate", "status": "completed",
             "conclusion": "success" if r["ran"] and not r.get("red") else "failure", "steps": [{"name": "s"}] if r["ran"] else [],
             "head_sha": r["head"], "head_branch": r["branch"], "run_attempt": r["attempt"],
             "started_at": r["at"], "completed_at": r["at"]}]


if a[:2] == ["run", "rerun"]:
    r = runs[a[2]]
    if r.get("too old"):
        sys.stderr.write("run cannot be rerun; it was created over a month ago\n"); sys.exit(1)
    r.update(attempt=r["attempt"] + 1, ran=hub["paid"], at=hub["now"])
    json.dump(hub, open(w + "/hub.json", "w"))
    sys.exit(0)
if a[:2] in (["pr", "list"], ["pr", "view"], ["pr", "checks"]):
    prs = []
    for n, rid in hub["prs"].items():
        j = jobs(rid)[0]
        url = f"https://github.com/o/r/actions/runs/{rid}/job/{j['id']}"
        prs.append({"number": int(n), "headRefName": runs[rid]["branch"], "headRefOid": runs[rid]["head"], "title": "t",
                    "url": "u", "isCrossRepository": False, "mergeable": "MERGEABLE", "isDraft": False,
                    "statusCheckRollup": [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED",
                                           "conclusion": j["conclusion"].upper(), "detailsUrl": url}]})
    out(prs if a[1] == "list" else prs[0])
path = a[1].split("?")[0]
if path == "repos/o/r/actions/runs":     # a rerun keeps the day it was created, so it is never "newer"
    out({"workflow_runs": hub.get("pushed", [])})
if path == "repos/o/r/actions/workflows/5/runs":
    out({"workflow_runs": [{"id": int(hub["nightly"])}]})
m = re.fullmatch(r"repos/o/r/actions/runs/(\d+)(/jobs)?", path)
if m:
    out({"jobs": jobs(m[1])} if m[2] else {"run_attempt": runs[m[1]]["attempt"], "workflow_id": 5})
m = re.fullmatch(r"repos/o/r/actions/jobs/(\d+)", path)
if m:
    out(jobs(m[1][:-2])[0])
m = re.fullmatch(r"repos/o/r/check-runs/(\d+)/annotations", path)
if m:
    out([{"message": WHY}])
if path.startswith("repos/o/r/commits/"):
    out({"sha": next(r["head"] for r in runs.values() if path.endswith(r["branch"]))})
sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
'''


def run(branch, head=HEAD, **more):
    return {"branch": branch, "head": head, "attempt": 1, "ran": False, "at": "2026-12-24T10:45:49Z", **more}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir()
    stub.write_text(GITHUB)
    stub.chmod(0o755)
    for key, value in {"STUB": tmp_path, "HOME": tmp_path, "KIPI_GH_READS_DIR": tmp_path / "state",
                       "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}.items():
        monkeypatch.setenv(key, str(value))

    def put(**change):
        f = tmp_path / "hub.json"
        now = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps({**now, **change}))
        return tmp_path

    put(paid=False, why=WHY, now="2026-12-24T12:00:00Z", prs={"921": "110", "923": "120"}, nightly="300",
        runs={"110": run("sana/ask-1"), "120": run("sana/ask-2", at="2026-12-24T10:46:10Z"),
              "300": run("main", at="2026-12-24T10:37:20Z")})
    return put


def an_hour_later(home):
    older([f for f in (home / "state/not-started").iterdir()], 3601)


def pr_checks():
    return [c["conclusion"] or c["status"] for pr in json.loads(reader("pr", "list", "--json", "statusCheckRollup").stdout)
            for c in pr["statusCheckRollup"]]


def spent(home):
    """What the red-CI redrive would hand back to a builder, asked of its own code on the same answers."""
    ask = home / "ask.py"
    ask.write_text(f"""import importlib.util, json, subprocess
s = importlib.util.spec_from_file_location("r", {str(SCRIPTS / 'ci-redrive.py')!r})
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
prs = json.loads(subprocess.run(["{SCRIPTS}/ghbin/gh", "pr", "list", "--json", "number,statusCheckRollup"],
                                capture_output=True, text=True).stdout)
print([p["number"] for p in prs if m.failing_checks(p)])
""")
    import subprocess
    import sys
    return subprocess.run([sys.executable, str(ask)], capture_output=True, text=True).stdout.strip()


def test_a_payment_stop_ends_by_itself(hub):
    home = hub()
    # The stop. The checks read as waiting, the redrive hands nothing back, one line says so.
    assert pr_checks() == ["QUEUED", "QUEUED"]
    assert spent(home) == "[]"
    said = tick(home)
    assert len(said) == 1 and "did not start the jobs of 2 runs in o/r" in said[0]
    for _ in range(3):
        assert tick(home) == []
    assert reruns(home) == [], "no question before an hour is over"
    # Still not paid: one question an hour, of one run, and its new attempt waits as the old one did.
    for hours in (1, 2, 3):
        an_hour_later(home)
        hub(now=f"2026-12-24T1{hours + 2}:00:00Z")
        tick(home), tick(home), tick(home)
        assert reruns(home) == ["run rerun 120 -R o/r"] * hours
        assert pr_checks() == ["QUEUED", "QUEUED"] and spent(home) == "[]"
        assert {f.name for f in waits(home)} == {"110-1.json", f"120-{hours + 1}.json"}
    # Paid. Nobody pushes. The next question starts a job, and the tick after it brings the rest back.
    hub(paid=True, now="2026-12-24T19:52:00Z")
    an_hour_later(home)
    tick(home)
    said = tick(home)
    assert reruns(home)[3:] == ["run rerun 120 -R o/r", "run rerun 110 -R o/r", "run rerun 300 -R o/r"]
    assert any("rerun of o/r run 110" in s for s in said) and any("missed nightly 300 in o/r" in s for s in said)
    tick(home), tick(home)
    assert pr_checks() == ["SUCCESS", "SUCCESS"] and not waits(home)
    assert len(reruns(home)) == 6, "each of them once"
    assert not list(home.rglob(".kipi-no-dispatch"))


def test_a_push_that_runs_is_proof_too_and_asks_nothing(hub):
    home = hub()
    pr_checks(), tick(home)
    runs = json.loads((home / "hub.json").read_text())["runs"]
    hub(paid=True, now="2026-12-24T12:10:00Z", pushed=[{"id": 77, "status": "completed", "created_at": "2026-12-24T12:05:00Z"}],
        runs={**runs, "77": run("sana/ask-3", ran=True, at="2026-12-24T12:05:00Z")})
    tick(home)
    assert sorted(reruns(home)) == [f"run rerun {n} -R o/r" for n in (110, 120, 300)]


def test_a_run_too_old_to_run_again_does_not_end_the_question(hub):
    home = hub()
    runs = json.loads((home / "hub.json").read_text())["runs"]
    hub(runs={**runs, "120": {**runs["120"], "too old": True}})
    pr_checks(), tick(home)
    an_hour_later(home)
    tick(home)
    assert reruns(home) == ["run rerun 120 -R o/r", "run rerun 110 -R o/r"]


@pytest.mark.parametrize("nightly", [{"ran": True}, {"ran": True, "red": True}, {"at": "2026-12-24T23:00:00Z"}],
                         ids=["it-ran", "it-ran-and-is-red", "refused-after-the-proof"])
def test_only_a_nightly_missed_before_the_return_runs_again(hub, nightly):
    home = hub(paid=True, now="2026-12-24T19:52:00Z")
    runs = json.loads((home / "hub.json").read_text())["runs"]
    hub(runs={**runs, "300": {**runs["300"], **nightly}})
    pr_checks(), tick(home)
    an_hour_later(home)
    tick(home), tick(home), tick(home)
    assert "run rerun 110 -R o/r" in reruns(home) and "run rerun 300 -R o/r" not in reruns(home)

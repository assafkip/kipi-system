"""A job GitHub never started is a check that has not run, not a failed one (ASK-7444).

The answers are GitHub's own from 2026-12-24, 2:45 AM PT (account limit; repo, ids and shas changed):
the check list says FAILURE after 7 seconds, the job has no step, and the reason stands only in the
annotation of the check run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
WHY = ("The job was not started because recent account payments have failed or your spending limit needs to be "
       "increased. Please check the 'Billing & plans' section in your settings")
HEAD = "9" * 40

STUB = r'''#!/usr/bin/env python3
import json, os, sys
w, a = os.environ["STUB"], sys.argv[1:]
open(w + "/log", "a").write(" ".join(a) + "\n")
rows = json.load(open(w + "/gh.json"))
if a[0] == "run":
    if rows.get("rerun"):
        sys.stderr.write(rows["rerun"] + "\n"); sys.exit(1)
    sys.exit(0)
path = a[1].split("?")[0] if a[0] == "api" else " ".join(a[:2])
if path == "pr checks":
    keys = a[a.index("--json") + 1].split(",")
    if "link" in keys and rows.get("link") == "refused":
        sys.stderr.write("GraphQL: API rate limit already exceeded for user ID 1.\n"); sys.exit(1)
    print(json.dumps([{k: r[k] for k in keys} for r in rows[path]])); sys.exit(rows.get("checks exit", 0))
if path not in rows:
    sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
if rows[path] == "refused":
    sys.stderr.write("gh: API rate limit exceeded for user ID 1. (HTTP 403)\n"); sys.exit(1)
print(json.dumps(rows[path]))
'''


def check(name, job, conclusion):
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED", "conclusion": conclusion,
            "startedAt": "2026-12-24T10:45:42Z", "completedAt": "2026-12-24T10:45:49Z", "workflowName": name,
            "detailsUrl": f"https://github.com/o/r/actions/runs/{job}0/job/{job}"}


def job(steps, conclusion="failure"):
    return {"conclusion": conclusion, "steps": [{"name": "s"}] * steps, "head_sha": HEAD, "run_id": 1,
            "head_branch": "sana/ask-7956", "completed_at": "2026-12-24T10:45:49Z", "runner_name": ""}


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """Two PRs: 922's checks never started, 913's check ran and failed."""
    stub = tmp_path / "bin" / "gh"
    stub.parent.mkdir()
    stub.write_text(STUB)
    stub.chmod(0o755)
    for key, value in {"STUB": tmp_path, "KIPI_GH_READS_DIR": tmp_path / "state", "HOME": tmp_path,
                       "KIPI_STATE_DIR": tmp_path / "kipi",
                       "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}.items():
        monkeypatch.setenv(key, str(value))
    slot = {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "FAILURE", "targetUrl": ""}
    prs = [{"number": 922, "headRefName": "sana/ask-7956", "headRefOid": HEAD, "title": "t", "url": "u",
            "isCrossRepository": False, "mergeable": "MERGEABLE", "isDraft": False,
            "statusCheckRollup": [check("p1-gate", 11, "FAILURE"), check("validate", 12, "FAILURE"), slot]},
           {"number": 913, "headRefName": "sana/ask-7433", "headRefOid": "8" * 40, "title": "t", "url": "u",
            "isCrossRepository": False, "mergeable": "MERGEABLE", "isDraft": False,
            "statusCheckRollup": [check("validate", 13, "FAILURE"), check("p1-gate", 14, "SUCCESS")]}]
    rows = {"pr list": prs, "pr view": prs[0],
            "pr checks": [{"name": c["name"], "bucket": "fail", "state": "FAILURE", "link": c["detailsUrl"]}
                          for c in prs[0]["statusCheckRollup"][:2]],
            **{f"repos/o/r/actions/jobs/{n}": job(0) for n in (11, 12)}, "repos/o/r/actions/jobs/13": job(6),
            **{f"repos/o/r/check-runs/{n}/annotations": [{"message": WHY}] for n in (11, 12)},
            "repos/o/r/commits/sana/ask-7956": {"sha": HEAD}, "repos/o/r/actions/runs": {"workflow_runs": []}}

    def answers(**change):
        rows.update(change.pop("rows", {}))
        (tmp_path / "gh.json").write_text(json.dumps(rows))
        return tmp_path
    answers()
    return answers


def reader(*args):
    return subprocess.run([sys.executable, str(SCRIPTS / "gh_read.py"), *args], capture_output=True, text=True, timeout=60)


def log(home):
    return (home / "log").read_text().splitlines()


def test_an_unstarted_job_is_queued_and_a_failed_one_stays_failed(gh):
    home = gh()
    prs = json.loads(reader("pr", "list", "--json", "number,statusCheckRollup").stdout)
    assert [(c.get("status"), c.get("conclusion")) for c in prs[0]["statusCheckRollup"][:2]] == [("QUEUED", "")] * 2
    assert prs[0]["statusCheckRollup"][0]["notStarted"] == WHY
    assert prs[0]["statusCheckRollup"][2]["state"] == "FAILURE", "the reviewer's own red is not a job"
    assert prs[1]["statusCheckRollup"][0]["conclusion"] == "FAILURE"
    asked = len(log(home))
    reader("pr", "list", "--json", "number,statusCheckRollup")
    assert len(log(home)) == asked + 1, "a finished job is asked about once"


@pytest.mark.parametrize("code", [0, 1])   # gh 2.103 ends its JSON form with 0, its text form with 1
def test_the_checks_form_without_a_link_says_pending(gh, code):
    gh(rows={"checks exit": code})
    rows = json.loads(reader("pr", "checks", "922", "--json", "name,bucket").stdout)
    assert [r["bucket"] for r in rows] == ["pending", "pending"] and "link" not in rows[0]


def test_a_job_without_a_step_for_another_reason_stays_failed(gh):
    gh(rows={f"repos/o/r/check-runs/{n}/annotations": [{"message": "The runner has lost communication"}] for n in (11, 12)})
    assert json.loads(reader("pr", "view", "922", "--json", "statusCheckRollup").stdout)["statusCheckRollup"][0]["conclusion"] == "FAILURE"


def test_a_refused_job_read_is_no_answer(gh):
    gh(rows={"repos/o/r/actions/jobs/11": "refused"})
    p = reader("pr", "view", "922", "--json", "statusCheckRollup")
    assert (p.returncode, p.stdout) == (75, "") and "could not read GitHub" in p.stderr


def test_a_refused_link_read_is_no_answer(gh):
    gh(rows={"link": "refused"})
    p = reader("pr", "checks", "922", "--json", "name,bucket")
    assert (p.returncode, p.stdout) == (75, "") and "could not read GitHub" in p.stderr


def test_the_ladder_and_the_redrive_spend_nothing_on_it(gh, monkeypatch):
    """The real launcher with a login shell whose profile puts another gh first, as Homebrew's does on
    the Mac; then cap-ladder's own list and judgement, and the red-CI redrive's own check."""
    home = gh()
    tree = home / "jobs/com.kipi.cap-ladder/tree"
    dst = tree / "q-system/.q-system/scripts"
    dst.mkdir(parents=True)
    for name in ("kipi-job-pinned.sh", "gh_read.py"):
        shutil.copy2(SCRIPTS / name, dst / name)
    shutil.copytree(SCRIPTS / "ghbin", dst / "ghbin")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    for key, value in {"KIPI_NOTIFY": "none", "KIPI_JOB_PIN_LOG": home / "pin.log", "CAP_LADDER_STATE": home / "s.json"}.items():
        monkeypatch.setenv(key, str(value))
    (home / ".bash_profile").write_text(f'export PATH="{home}/bin:$PATH"\n')
    (home / "ask.py").write_text("""
import importlib.util, os, sys
def load(n):
    s = importlib.util.spec_from_file_location(n.replace("-", "_"), sys.argv[1] + "/" + n + ".py")
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
ladder, redrive = load("cap-ladder"), load("ci-redrive")
prs = ladder.open_prs("o/r")
print([(p["number"], ladder._approved_waits().ci_word(p["statusCheckRollup"])) for p in prs])
print([p["number"] for p in prs if redrive.failing_checks(p)])
print(os.environ.get("CAP_LADDER_GH"))   # set, it makes the ladder refuse to arm any PR
""")
    p = subprocess.run(["/bin/bash", str(dst / "kipi-job-pinned.sh"), "/bin/bash", "-lc",
                        f"cd {tree} && {sys.executable} {home}/ask.py {SCRIPTS}"],
                       capture_output=True, text=True, timeout=60)
    assert p.stdout.splitlines() == ["[(922, 'pending'), (913, 'red')]", "[913]", "None"], p.stderr


def tick(home):
    """The block the real dispatcher runs once a tick."""
    src = (ROOT / "kipi-dispatch-pinned.sh").read_text()
    block = re.search(r'^if \[ -x "\$PINNED/q-system/\.q-system/scripts/ghbin/gh" \].*?^fi$', src, re.M | re.S).group(0)
    p = subprocess.run(["bash", "-c", 'say() { printf "%s\\n" "$*"; }\n' + block], capture_output=True, text=True,
                       timeout=60, env={**os.environ, "PINNED": str(ROOT)})
    return [ln for ln in p.stdout.splitlines() if "points left" not in ln]


def reruns(home):
    return [ln for ln in log(home) if ln.startswith("run rerun")]


def test_the_tick_waits_then_runs_them_again_once(gh):
    home = gh()
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    first = tick(home)
    assert len(first) == 1 and "did not start the jobs of 2 runs in o/r" in first[0]
    assert tick(home) == [], "one line a repo and day"
    later = {"id": 77, "status": "completed", "created_at": "2026-12-24T12:00:00Z"}
    gh(rows={"repos/o/r/actions/runs": {"workflow_runs": [later]}, "repos/o/r/actions/runs/77/jobs": {"jobs": [job(0)]}})
    assert tick(home) == [] and reruns(home) == [], "a newer run that did not start either is no proof"
    gh(rows={"repos/o/r/actions/runs/77/jobs": {"jobs": [job(6, "success")]}})
    assert len(tick(home)) == 2
    assert reruns(home) == ["run rerun 110 -R o/r", "run rerun 120 -R o/r"]
    tick(home)
    assert len(reruns(home)) == 2


def test_a_rerun_github_did_not_take_is_tried_three_times(gh):
    started = {"workflow_runs": [{"id": 77, "status": "completed", "created_at": "2026-12-24T12:00:00Z"}]}
    home = gh(rows={"repos/o/r/actions/runs": started, "repos/o/r/actions/runs/77/jobs": {"jobs": [job(6)]},
                    "repos/o/r/actions/jobs/12": job(6), "rerun": "failed to rerun: HTTP 403"})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    said = [tick(home) for _ in range(4)]
    assert ["try 1 of 3: failed to rerun" in said[0][0], "try 3 of 3" in said[2][0], said[3]] == [True, True, []]
    assert len(reruns(home)) == 3


def test_a_run_whose_branch_moved_on_is_not_run_again(gh):
    home = gh()
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    gh(rows={"repos/o/r/commits/sana/ask-7956": {"sha": "7" * 40}, "repos/o/r/actions/runs/77/jobs": {"jobs": [job(6)]},
             "repos/o/r/actions/runs": {"workflow_runs": [{"id": 77, "status": "completed", "created_at": "2026-12-24T12:00:00Z"}]}})
    assert tick(home) == [] and reruns(home) == []

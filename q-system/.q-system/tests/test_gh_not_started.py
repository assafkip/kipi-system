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
    if not rows.get("rerun") or rows.get("ran anyway"):
        open(w + "/took-" + a[2], "a").write("x")
    if rows.get("rerun"):
        sys.stderr.write(rows["rerun"] + "\n"); sys.exit(1)
    sys.exit(0)
path = a[1].split("?")[0] if a[0] == "api" else " ".join(a[:2])
if path in ("repos/o/r/actions/runs/110", "repos/o/r/actions/runs/120") and path not in rows:
    took = w + "/took-" + path[-3:]
    print(json.dumps({"run_attempt": 1 + (os.path.getsize(took) if os.path.exists(took) else 0)})); sys.exit(0)
if path == "pr checks":
    keys = a[a.index("--json") + 1].split(",")
    if "link" in keys and rows.get("link") == "refused":
        sys.stderr.write("GraphQL: API rate limit already exceeded for user ID 1.\n"); sys.exit(1)
    print(json.dumps([{k: r[k] for k in keys} for r in rows[path]])); sys.exit(rows.get("checks exit", 0))
if rows.get(path) == "gone":
    sys.stderr.write("gh: No commit found for SHA: sana/ask-7956 (HTTP 422)\n"); sys.exit(1)
if path not in rows:
    sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
if rows[path] == "refused":
    sys.stderr.write("gh: API rate limit exceeded for user ID 1. (HTTP 403)\n"); sys.exit(1)
print(json.dumps(rows[path]))
'''


def check(name, job, conclusion, run=None):
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED", "conclusion": conclusion,
            "startedAt": "2026-12-24T10:45:42Z", "completedAt": "2026-12-24T10:45:49Z", "workflowName": name,
            "detailsUrl": f"https://github.com/o/r/actions/runs/{run or job * 10}/job/{job}"}


def job(steps, conclusion="failure", attempt=1, at="2026-12-24T10:45:49Z"):
    return {"conclusion": conclusion, "steps": [{"name": "s"}] * steps, "head_sha": HEAD, "run_attempt": attempt,
            "head_branch": "sana/ask-7956", "completed_at": at, "runner_name": ""}


def started(run, at):
    """GitHub started a job of this owner at that time, so it starts jobs again."""
    return {"repos/o/r/actions/runs": {"workflow_runs": [{"id": run, "status": "completed", "created_at": at}]},
            f"repos/o/r/actions/runs/{run}/jobs": {"jobs": [job(6, "success")]}}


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


ONE = {"repos/o/r/actions/jobs/12": job(6)}   # only run 110 waits
# The two forms gh 2.103 has for it: a 403 with GitHub's sentence, and any other answer.
NO = ["run 110 cannot be rerun; Resource not accessible by personal access token",
      "failed to rerun: HTTP 502: Server Error (https://api.github.com/repos/o/r/actions/runs/110/rerun)"]


def waits(home):
    return list((home / "state/not-started").glob("*.json"))


def older(files, seconds):
    for f in files:
        os.utime(f, (f.stat().st_mtime - seconds,) * 2)


@pytest.mark.parametrize("no", NO, ids=["403", "502"])
def test_a_refused_rerun_waits_until_github_takes_it(gh, no):
    """The second reader on ea5ef1960: after the third refusal the record looked like one that had
    worked, and nothing tried or said it again."""
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z"), "rerun": no})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    said = [tick(home) for _ in range(5)]
    assert len(said[0]) == 1 and no in said[0][0] and said[1:] == [[]] * 4, "GitHub's words, one line a repo and day"
    assert len(reruns(home)) == 3, "three ticks in a row, then slower"
    for tries in (4, 5, 6):
        older(waits(home), 3601)
        tick(home), tick(home)
        assert len(reruns(home)) == tries, "then once an hour, without an end"
    for mark in (home / "state/not-started").glob("refused-*"):
        mark.unlink()   # the next day
    older(waits(home), 3601)
    assert no in tick(home)[0], "said again on the next day"
    gh(rows={"rerun": None})
    older(waits(home), 3601)
    assert "rerun of o/r run 110" in tick(home)[0]
    sent = len(reruns(home))
    older(waits(home), 3601)
    assert tick(home) == [] and len(reruns(home)) == sent and not waits(home)


def test_githubs_count_of_attempts_ends_the_wait(gh):
    """gh said 502 and GitHub ran it all the same: no second rerun, and the wait is over."""
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z"), "rerun": NO[1], "ran anyway": True})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    tick(home), tick(home)
    assert len(reruns(home)) == 1 and not waits(home)


def test_a_rerun_that_was_not_started_either_waits_again(gh):
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z")})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    tick(home)
    gh(rows={"repos/o/r/actions/jobs/21": job(0, attempt=2, at="2026-12-24T12:30:00Z"),
             "repos/o/r/check-runs/21/annotations": [{"message": WHY}],
             "pr view": {"statusCheckRollup": [check("p1-gate", 21, "FAILURE", run=110)]}})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    tick(home)
    assert len(reruns(home)) == 1 and len(waits(home)) == 1, "that proof is older than the second refusal"
    gh(rows=started(78, "2026-12-24T14:00:00Z"))
    tick(home), tick(home)
    assert len(reruns(home)) == 2 and not waits(home)


@pytest.mark.parametrize("path", ["repos/o/r/commits/sana/ask-7956", "repos/o/r/actions/runs/110"], ids=["branch", "run"])
def test_a_read_without_an_answer_does_not_end_the_wait(gh, path):
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z"), path: {"message": "Bad credentials"}})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    said = tick(home)
    assert len(said) == 1 and "did not start the jobs of 1 runs" in said[0]
    assert reruns(home) == [] and len(waits(home)) == 1


@pytest.mark.parametrize("run", [{}, {"repos/o/r/actions/runs/110": {"message": "Not Found"}}], ids=["run", "run-deleted-too"])
def test_a_deleted_branch_ends_the_wait(gh, run):
    """GitHub's answer for a branch that is gone, read on 2026-12-24. Nobody needs its checks."""
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z"), "repos/o/r/commits/sana/ask-7956": "gone", **run})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    assert tick(home) == [] and reruns(home) == [] and not waits(home)


SECOND = {**ONE, **started(77, "2026-12-24T12:00:00Z"), "repos/o/r/actions/jobs/11": job(0, attempt=2)}


def test_the_records_name_says_which_attempt_waits(gh):
    """The third reader on 508db55b7: the field was missing, the code took 1, and GitHub's 2 ended a
    wait for attempt 2 with no rerun sent. Now the name is the one place that says it."""
    home = gh(rows={**SECOND, "repos/o/r/actions/runs/110": {"run_attempt": 2}})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    f, = waits(home)
    f.write_text(json.dumps({k: v for k, v in json.loads(f.read_text()).items() if k != "attempt"}))
    tick(home)
    assert f.name == "110-2.json" and reruns(home) == ["run rerun 110 -R o/r"] and waits(home) == [f]
    gh(rows={"repos/o/r/actions/runs/110": {"run_attempt": 3}})
    assert tick(home) == [] and len(reruns(home)) == 1 and not waits(home)


@pytest.mark.parametrize("name, text", [
    ("100.json", None), ("100-None.json", None), ("100-1.json", ""), ("100-1.json", '{"repo": "o/r", "he'),
    ("100-1.json", "[]"), ("100-1.json", '{"repo": "o/r"}')],
    ids=["old-name", "no-attempt", "empty", "cut-off", "a-list", "a-field-short"])
def test_a_record_that_cannot_be_read_is_named_and_stops_nothing(gh, name, text):
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z")})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    bad = home / "state/not-started" / name   # sorts before 110-1.json
    bad.write_text(waits(home)[0].read_text() if text is None else text)
    kept = bad.read_text()
    said = tick(home)
    assert len(said) == 2 and name in said[0] and "could not read" in said[0] and "rerun of o/r run 110" in said[1]
    assert tick(home) == [] and waits(home) == [bad] and bad.read_text() == kept, "left in place, one line a day"
    assert reruns(home) == ["run rerun 110 -R o/r"]


def test_age_does_not_end_a_wait(gh):
    """The clean-up took the record after 48 hours and could leave the job's saved answer, so the check
    read as not run and nothing waited for it."""
    home = gh(rows=ONE)
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    older(home.glob("state/not-started/*"), 49 * 3600)
    reader("--report")
    gh(rows=started(77, "2026-12-24T12:00:00Z"))
    tick(home)
    assert reruns(home) == ["run rerun 110 -R o/r"]


def test_a_branch_name_is_asked_for_as_it_is(gh):
    """Unquoted, GitHub gets the name up to the # and answers that there is no such branch."""
    row = {**job(0), "head_branch": "sana/fix#1"}
    home = gh(rows={**ONE, **started(77, "2026-12-24T12:00:00Z"), "repos/o/r/actions/jobs/11": row,
                    "repos/o/r/commits/sana/fix#1": "gone", "repos/o/r/commits/sana/fix%231": {"sha": HEAD}})
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    tick(home)
    assert reruns(home) == ["run rerun 110 -R o/r"]


def test_a_run_whose_branch_moved_on_is_not_run_again(gh):
    home = gh()
    reader("pr", "view", "922", "--json", "statusCheckRollup")
    gh(rows={"repos/o/r/commits/sana/ask-7956": {"sha": "7" * 40}, "repos/o/r/actions/runs/77/jobs": {"jobs": [job(6)]},
             "repos/o/r/actions/runs": {"workflow_runs": [{"id": 77, "status": "completed", "created_at": "2026-12-24T12:00:00Z"}]}})
    assert tick(home) == [] and reruns(home) == []

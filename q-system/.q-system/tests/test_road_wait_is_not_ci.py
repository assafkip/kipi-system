"""A pull request whose order is not closed yet has a road check that stays in progress (ASK-3829, step C4).
To every script that reads checks that is neither "tests still running" nor red: else they wait for good."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location("road_wait_" + re.sub(r"\W", "_", name), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bash(script, function, call, given=""):
    text = (SCRIPTS / script).read_text()
    body = re.search(rf"^{function}\(\) \{{.*?^\}}$", text, re.M | re.S)[0]
    done = subprocess.run(["bash", "-c", f"{body}\n{call}"], input=given, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return done.stdout


def run(name, status="COMPLETED", conclusion="SUCCESS", flow="verify"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion, "workflowName": flow}


VERIFY, TESTING = run("verify"), run("verify", "IN_PROGRESS", "")
HELD, STALE, OTHER = run("kipi/road", "IN_PROGRESS", ""), run("kipi/road", conclusion="STALE"), run("kipi/roadworks", "QUEUED", "")
WAITS = {"__typename": "StatusContext", "context": "kipi/road", "state": "PENDING"}   # the form main can require
# The checks of a head, and the one word that is right for them.
CASES = {"held": ([VERIFY, HELD], "green"), "held, as a status": ([VERIFY, WAITS], "green"), "held for 14 days": ([VERIFY, STALE], "green"),
         "the report name": ([VERIFY, run("kipi/road-report", "IN_PROGRESS", "")], "green"),
         "tests run": ([TESTING, HELD], "running"), "a test failed": ([run("verify", conclusion="FAILURE"), HELD], "red"),
         "nothing but the road": ([HELD], "none"), "another name": ([VERIFY, OTHER], "running")}
# The road judge's own jobs, as GitHub names them. They read as passed CI, so a project whose only workflow is
# road.yml got a green review of a code change that no test ran on and no model read (PR 1968, round 4).
BUTTON, SKIPPED = run("button", conclusion="SKIPPED", flow="road"), run("road ${{ matrix.head }}", conclusion="SKIPPED", flow="road")
JUDGE = "road " + "a" * 40
CASES |= {"road.yml alone": ([BUTTON, SKIPPED], "none"), "no check at all": ([], "none"),
          "road.yml alone, its judge ended": ([BUTTON, run(JUDGE, flow="road")], "none"),
          "road.yml alone, its judge runs": ([BUTTON, run(JUDGE, "IN_PROGRESS", "", "road")], "none"),
          "road.yml alone, its judge broke": ([BUTTON, run(JUDGE, conclusion="FAILURE", flow="road")], "none"),
          "tests and road.yml": ([VERIFY, BUTTON, SKIPPED], "green"), "tests alone": ([VERIFY], "green"),
          "tests run beside road.yml": ([TESTING, BUTTON, run(JUDGE, flow="road")], "running"),
          "tests red beside road.yml": ([run("verify", conclusion="FAILURE"), BUTTON, SKIPPED], "red"),
          "a tests job with road in its name": ([run("road way-in")], "green"),
          "every test skipped": ([run("verify", conclusion="SKIPPED")], "none")}


def buckets(rollup):
    words = {"SUCCESS": "pass", "FAILURE": "fail", "STALE": "fail", "SKIPPED": "skipping"}
    return [{"name": c.get("name") or c["context"], "bucket": words.get(c.get("conclusion"), "pending"),
             "workflow": c.get("workflowName", "")} for c in rollup]


@pytest.fixture(params=CASES, ids=list(CASES))
def case(request):
    return CASES[request.param]


def test_pr_owner(case):
    assert load("pr-owner").ci_state(case[0])[0] == case[1]


def test_approved_waits_and_who_asks_it(case):
    waits = load("approved_waits")
    assert waits.ci_word(case[0]) == {"running": "pending"}.get(case[1], case[1])
    named = {"held": [], "tests run": ["verify"], "another name": ["kipi/roadworks"]}
    for want in [named[k] for k in named if CASES[k] is case]:
        assert waits._running(case[0]) == want == load("cap-ladder").running_ci_checks(case[0])


@pytest.mark.parametrize("road", [HELD, STALE, WAITS], ids=["held", "held for 14 days", "held, as a status"])
def test_an_approved_pr_names_its_order_as_what_it_waits_for(road, monkeypatch, tmp_path):
    record = {"verdict": "APPROVE", "head_sha": "a" * 40}
    line = load("approved_waits").waits_on(record, "a" * 40, "MERGEABLE", "green", rollup=[VERIFY, road])
    assert "its work order" in line and "GitHub to merge" not in line
    done = load("approved_waits").waits_on(record, "a" * 40, "MERGEABLE", "green", rollup=[VERIFY, {**WAITS, "state": "SUCCESS"}])
    assert "GitHub to merge" in done
    owner = load("pr-owner")   # its hourly line says the same
    monkeypatch.setattr(owner.approved_waits(), "record", lambda *a: record)
    monkeypatch.setattr(owner, "run", lambda *a, **kw: (1, "", "no call in a test"))
    raw = {"number": 1, "headRefOid": "a" * 40, "headRefName": "sana/ask-1", "baseRefName": "main",
           "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED", "statusCheckRollup": [VERIFY, road]}
    pr = {**owner.normalize("o/r", "r", str(tmp_path), raw), "provenance": owner.ci_redrive().SAME_REPO,
          "reviewer": ("cap", ""), "created": 1, "pushed": 1}
    assert "its work order" in owner.decide(pr, 1800000000, {}, lambda ident: None, 1)["reason"]


def test_the_light_lane_of_the_reviewer(case):
    call = f"gh() {{ cat <<'J'\n{json.dumps(buckets(case[0]))}\nJ\n}}\nno_ci_here() {{ true; }}\nPR=1 SCRIPT_DIR='{SCRIPTS}'\nlight_ci_state"
    want = {"green": "pass", "running": "pending", "red": "fail:verify", "none": "none"}[case[1]]
    assert bash("pr-review-agent.sh", "light_ci_state", call).strip() == want


def test_ci_red_and_the_redrive(case, monkeypatch):
    red, mod, ci = case[1] == "red", load("ci_red"), load("ci-redrive")
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, json.dumps(buckets(case[0])), ""))
    assert mod.any_ci_red(mod.current_buckets("o/r", 1)) is red
    assert [r["name"] for r in mod.failing_checks("o/r", 1) if not ci.is_not_ci(r["name"])] == ["verify"] * red
    assert mod.any_ci_red(mod.rollup_buckets(case[0], ci.FAILED_STATES, ci.FAILED_CONCLUSIONS)) is red
    assert bool(ci.failing_checks({"statusCheckRollup": case[0]})) is red


@pytest.mark.parametrize("files, tests", [([], False), (["road.yml"], False), (["validate.yml"], True), (["road.yml", "validate.yml"], True)],
                         ids=["nothing", "road alone", "tests alone", "tests and road"])
def test_road_yml_is_no_tests_workflow(files, tests, monkeypatch, tmp_path):
    owner = load("pr-owner")
    monkeypatch.setattr(owner, "run", lambda *a, **kw: (0, json.dumps([{"type": "file", "name": f} for f in files]), ""))
    assert owner.no_workflows("o/r", "main") is not tests
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    (tmp_path / ".github/workflows").mkdir(parents=True)
    for f in files:
        (tmp_path / ".github/workflows" / f).write_text("name: x\n")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "--allow-empty", "-m", "x"], ["update-ref", "refs/remotes/origin/main", "HEAD"]):
        subprocess.run(git + args, check=True)
    call = f"gh() {{ echo main; }}\nPR=1 HEAD_SHA=HEAD REVIEW_ROOT='{tmp_path}' SCRIPT_DIR='{SCRIPTS}'\nno_ci_here && echo none || echo tests"
    assert bash("pr-review-agent.sh", "no_ci_here", call).split() == ["tests" if tests else "none"]


def test_what_the_reviewer_is_told_about_the_tests(case):
    state = load("review-ci-state")
    rows, runs = [], {}
    for c in (c for c in case[0] if not (c.get("name") or c["context"]).startswith("kipi/")):
        flow = c["workflowName"]
        rows.append({"name": c["name"], "status": c["status"].lower(), "conclusion": c["conclusion"].lower(), "check_suite": {"id": flow}})
        runs[flow] = {**rows[-1], "id": len(runs), "name": flow, "event": "pull_request", "check_suite_id": flow}
    want = {"none": "not known"}.get(case[1], case[1])
    if OTHER not in case[0]:   # that one has a name of the reviewer's family, which this reader leaves out
        assert state.state_of(rows, list(runs.values()))[0] == want


def test_the_lane_watchdog_counts_no_road_check_as_work_in_flight(case, monkeypatch):
    dog = load("lane-watchdog")
    monkeypatch.setattr(dog, "REVIEWS", "/nonexistent")
    asked = []

    def answer(args, *more, **kw):
        asked.append(args)
        return 0, json.dumps(buckets(case[0]) if "checks" in args else {"state": "OPEN", "updatedAt": None})
    monkeypatch.setattr(dog, "run", answer)
    assert (dog.pr_signals("o/r#1")[1] > 0) == (case[1] == "running")
    assert "name" in asked[-1][-1].split(",")   # without the name GitHub's answer cannot tell them apart


def test_the_progress_watch(case):
    given = json.dumps({"state": "OPEN", "headRefOid": "a" * 40, "statusCheckRollup": case[0],
                        "reviews": [{"state": "APPROVED"}], "mergeable": "MERGEABLE"})
    why = bash("pr-progress-watch.sh", "summarize", "summarize", given).splitlines()[-1]
    assert ("still running" in why, "red" in why) == (case[1] == "running", case[1] == "red"), why
    if case[1] == "green" and any("kipi/road" in c.values() for c in case[0]):
        assert "kipi/road" in why   # else it blames auto-merge

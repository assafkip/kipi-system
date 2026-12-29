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


def run(name, status="COMPLETED", conclusion="SUCCESS"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


VERIFY, TESTING = run("verify"), run("verify", "IN_PROGRESS", "")
HELD, STALE, OTHER = run("kipi/road", "IN_PROGRESS", ""), run("kipi/road", conclusion="STALE"), run("kipi/roadworks", "QUEUED", "")
WAITS = {"__typename": "StatusContext", "context": "kipi/road", "state": "PENDING"}   # the form main can require
# The checks of a head, and the one word that is right for them.
CASES = {"held": ([VERIFY, HELD], "green"), "held, as a status": ([VERIFY, WAITS], "green"), "held for 14 days": ([VERIFY, STALE], "green"),
         "the report name": ([VERIFY, run("kipi/road-report", "IN_PROGRESS", "")], "green"),
         "tests run": ([TESTING, HELD], "running"), "a test failed": ([run("verify", conclusion="FAILURE"), HELD], "red"),
         "nothing but the road": ([HELD], "none"), "another name": ([VERIFY, OTHER], "running")}


def buckets(rollup):
    words = {"SUCCESS": "pass", "FAILURE": "fail", "STALE": "fail"}
    return [{"name": c.get("name") or c["context"], "bucket": words.get(c.get("conclusion"), "pending")} for c in rollup]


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
    call = f"gh() {{ cat <<'J'\n{json.dumps(buckets(case[0]))}\nJ\n}}\nno_ci_here() {{ true; }}\nPR=1\nlight_ci_state"
    want = {"green": "pass", "running": "pending", "red": "fail:verify", "none": "none"}[case[1]]
    assert bash("pr-review-agent.sh", "light_ci_state", call).strip() == want


def test_ci_red_and_the_redrive(case):
    red = case[1] == "red"
    assert load("ci_red").any_ci_red({r["name"]: r["bucket"] for r in buckets(case[0])}) is red
    assert bool(load("ci-redrive").failing_checks({"statusCheckRollup": case[0]})) is red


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
    if case[1] == "green" and "kipi/road" in case[0][1].values():
        assert "kipi/road" in why   # else it blames auto-merge

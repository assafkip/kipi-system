"""When the road judge is broken, only a pull request of the road's own files goes green (ASK-3829, step C2).
Each case runs a copy of the listed files in tmp_path, with a `gh` that answers from a file. Nothing reaches GitHub."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIST = ROOT / "q-system/.q-system/road-files.json"
JUDGE, REPAIR = (f"q-system/.q-system/scripts/{x}.py" for x in ("spec-merge-gate", "road-repair"))
HEAD = "a" * 40   # the head of the sample pull request, so a good judge can read that one here
pytestmark = pytest.mark.skipif(not (ROOT / "instance-registry.json").is_file(), reason="only the skeleton has road.yml")

GH = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
box, args = Path(os.environ["BOX"]), sys.argv[1:]
down = int((box / "down").read_text()) if (box / "down").exists() else 0
if down:
    (box / "down").write_text(str(down - 1))
    sys.exit("HTTP 503")
if any(a.endswith("/check-runs") or "/statuses/" in a for a in args):
    if (box / "refuse").exists() and {k + (box / "refuse").read_text() for k in ("name=", "context=")} & set(args): sys.exit("HTTP 403")
    with (box / "posted").open("a") as f: f.write(json.dumps(args) + "\\n")
elif (box / "way").exists() and (hit := [v for k, v in json.loads((box / "way").read_text()).items() if k in args[-1] or k in " ".join(args)]): sys.exit(hit[0]) if hit[0].startswith("HTTP ") else print(hit[0])
elif any("pulls?state=open" in a for a in args): print((box / "open").read_text())
elif any("/compare/main..." in a for a in args): print((box / "compare").read_text())
elif ".default_branch" in args: print("main")
elif args[-1].endswith("/branches/main"): print((box / "main").read_text() if (box / "main").exists() else sys.exit("HTTP 502"))
else:
    answers = json.loads((box / "samples").read_text())["answers"]
    said = answers["pr" if args[:2] == ["pr", "view"] else args[-1].removeprefix("repos/{owner}/{repo}/")]
    print(said if isinstance(said, str) else json.dumps(said))
"""


def says(rc):
    return f"def road(n, cwd, main='HEAD'):\n    return {rc}, 'road: an answer'\n"


BROKEN = {"does not load": "def road(:\n", "stops": says("1 / 0"), "lets everything through": says(0),
          "holds everything": says(2), "leaves early": "raise SystemExit(0)\n"}


@pytest.fixture()
def road(tmp_path):
    """The listed files alone, in a folder of their own. road(judge's text or None, the PR's files) asks once."""
    copy, box = tmp_path / "copy", tmp_path / "box"
    for path in json.loads(LIST.read_text())["files"]:
        (copy / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, copy / path)
    for path in (JUDGE, REPAIR):   # no waits between two questions to GitHub
        (copy / path).write_text((copy / path).read_text().replace("PAUSE = 10\n", "PAUSE = 0\n"))
    box.mkdir()
    shutil.copy(LIST, box / "samples")
    (box / "gh").write_text(GH)
    (box / "gh").chmod(0o755)
    env = {**os.environ, "BOX": str(box), "PATH": f"{box}:{os.environ['PATH']}"}

    def run(*args):
        return subprocess.run([sys.executable, str(copy / REPAIR), *args], cwd=copy, env=env, capture_output=True,
                              text=True, stdin=subprocess.DEVNULL)

    def ask(judge, files, listed=f"7\t{HEAD}\tmain\tmain", code=0, post=("--post", "kipi/road-report"), how=None):
        if judge is not None:
            (copy / JUDGE).write_text(judge)
        rows = [f if isinstance(f, dict) else {"filename": f, "status": "modified"} for f in files]
        (box / "open").write_text(listed)
        (box / "compare").write_text(json.dumps({"files": rows}))
        done = run(*(how or ("--run-head", HEAD, *post)))
        assert done.returncode == code, done.stdout + done.stderr
        posts = (box / "posted").read_text().splitlines() if (box / "posted").exists() else []
        fields = [dict(a.split("=", 1) for a in json.loads(p) if "=" in a) for p in posts]
        for f, p in zip(fields, posts):   # a commit status names itself in `context` and its commit in the path
            f["path"] = next(a for a in json.loads(p) if a.startswith("repos/"))
        return {f.get("name") or f["context"]: f for f in fields}, done.stdout
    ask.run, ask.box, ask.env = run, box, env
    return ask


def test_the_listed_files_alone_run_the_judge_and_every_sample_is_right(road):
    done = road.run("--samples")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("how", BROKEN)
def test_with_a_broken_judge_a_pr_of_road_files_passes(road, how):
    posts, said = road(BROKEN[how], [JUDGE, "q-system/.q-system/road-files.json"])
    answer = posts["kipi/road-report"]
    assert (answer["conclusion"], answer["head_sha"]) == ("success", HEAD), said
    assert "REPAIR" in answer["output[title]"]
    assert "kipi/road-repair" in posts   # pr-owner.py finds it by this name


RUNNER = "plugins/kipi-dsse/scripts/issue_runner.py"


def manifest(*lines, plugin="kipi-dsse"):
    return {"filename": f"plugins/{plugin}/.claude-plugin/plugin.json", "status": "modified",
            "patch": "\n".join(["@@ -2,3 +2,3 @@", ' "name": "x",', *lines])}


BUMP = ('-  "version": "0.24.12",', '+  "version": "0.24.13",')


def test_a_repair_in_a_plugin_brings_the_version_that_validate_asks_for(road):
    posts, said = road(BROKEN["stops"], [RUNNER, manifest(*BUMP)])
    assert posts["kipi/road-report"]["conclusion"] == "success", said


@pytest.mark.parametrize("files", [
    [manifest(*BUMP)], [RUNNER, manifest(*BUMP, plugin="other")], [RUNNER, manifest(*BUMP, '+  "hooks": "x",')],
    ["a.py"], [JUDGE, "a.py"], [], [f"x/{JUDGE}"], [{"filename": JUDGE, "status": "renamed", "previous_filename": "a.py"}],
    [JUDGE] * 300], ids=["a version alone", "another plugin's", "more than the version", "other", "both", "none", "same name elsewhere", "moved in from outside", "a list cut at 300"])
def test_with_a_broken_judge_any_other_pr_waits(road, files):
    posts, said = road(BROKEN["lets everything through"], files)
    assert list(posts) == ["kipi/road-report"], said
    assert posts["kipi/road-report"]["conclusion"] == "neutral"
    assert "REPAIR" in posts["kipi/road-report"]["output[title]"]


def test_a_repair_that_cannot_be_listed_does_not_go_green(road):
    (road.box / "refuse").write_text("kipi/road-repair")
    posts, _ = road(BROKEN["stops"], [JUDGE], code=75)
    assert posts.get("kipi/road-report", {}).get("conclusion") != "success"


@pytest.mark.parametrize("judge", [None, BROKEN["stops"]], ids=["good judge", "broken judge"])
@pytest.mark.parametrize("times, code", [(2, 0), (999, 75)])
def test_github_is_asked_again_and_no_answer_is_exit_75(road, judge, times, code):
    (road.box / "down").write_text(str(times))
    posts, said = road(judge, [JUDGE], code=code)
    assert ("kipi/road-repair" in posts) == (judge is not None and code == 0), said


def test_a_commit_that_is_no_head_into_main_gets_no_answer(road):
    assert road(BROKEN["stops"], [JUDGE], f"7\t{'e' * 40}\tmain\tmain\n8\t{HEAD}\tside\tmain")[0] == {}


def test_with_a_good_judge_the_judge_answers_and_nothing_is_a_repair(road):
    posts, said = road(None, [JUDGE])
    assert "kipi/road-repair" not in posts
    assert "REPAIR" not in said and "road: GREEN PR #7" in said
    assert posts["kipi/road-report"]["conclusion"] == "success"


def main_asks(*names, app=15368):
    """GitHub's answer about main: what it requires. The job's token may read this one, and not .../protection."""
    return json.dumps({"protected": True, "protection": {"enabled": True, "required_status_checks": {
        "contexts": names, "checks": [{"context": n, "app_id": app} for n in names]}}})


@pytest.mark.parametrize("main, name", [
    (main_asks("verify", "kipi/road"), "kipi/road"), (main_asks("verify"), "kipi/road-report"), (main_asks(), "kipi/road-report"),
    (None, "kipi/road"), ("", "kipi/road"), ("{}", "kipi/road"), ('{"protection": {"enabled": true}}', "kipi/road")])
@pytest.mark.parametrize("judge, files", [(None, [JUDGE]), (BROKEN["stops"], [JUDGE]), (BROKEN["stops"], ["app.py"])])
def test_it_answers_under_the_required_name_unless_github_says_that_main_does_not_ask_for_it(road, main, name, judge, files):
    if main is not None:
        (road.box / "main").write_text(main)
    posts, said = road(judge, files, post=())
    answer = posts[name]
    assert {n for n in posts if n != "kipi/road-repair"} == {name}, said
    if name == "kipi/road":   # GitHub counts the Actions token's commit status there, and not its check run
        assert (answer["path"], answer["state"]) == ("repos/{owner}/{repo}/statuses/" + HEAD,
                                                     "success" if files == [JUDGE] else "pending"), said
        assert "name" not in answer and "conclusion" not in answer and 0 < len(answer["description"]) <= 140
    elif files == [JUDGE]:
        assert (answer["status"], answer["conclusion"]) == ("completed", "success"), said
    else:
        assert (answer["status"], answer["conclusion"]) == ("completed", "neutral"), said


def test_one_command_names_every_head_into_main_once(road):
    rows = f"7\t{HEAD}\tmain\tmain\n8\t{'b' * 40}\tmain\tmain\n9\t{'c' * 40}\tside\tmain\n10\t{HEAD}\tmain\tmain"
    assert json.loads(road(None, [], rows, how=["--heads"])[1]) == [HEAD, "b" * 40]
    (road.box / "down").write_text("99")
    assert road(None, [], rows, code=75, how=["--heads"])[1] == ""


# The way in for a broken runner: the judge is right and says WAITING, because no order can be closed.
TEST = "plugins/kipi-dsse/scripts/test_prd_road.py"
RUN = {"id": 5, "path": ".github/workflows/verify.yml", "event": "pull_request", "head_sha": HEAD, "status": "completed",
       "head_branch": "sana/fix", "head_repository": {"id": 1}}
STEP = {"name": "a test is red on main and green here", "conclusion": "success"}


def jobs(step=STEP, name="road way-in"):
    return {"jobs": [{"name": "verify", "steps": [STEP]}, {"name": name, "steps": [step]}]}


def way(runs=(RUN,), job=None, prs=(7,), events="labeled", fork=1):
    pull = {"number": 7, "head": {"sha": HEAD, "ref": "sana/fix", "label": "o:sana/fix", "repo": {"id": fork}},
            "base": {"ref": "main", "repo": {"id": 1}}}
    return {"issues/7/events": events, "pulls?state=all": json.dumps([{"number": n} for n in prs]), "pulls/7": json.dumps(pull),
            "verify.yml/runs?": json.dumps({"workflow_runs": list(runs)}), "runs/5/jobs": json.dumps(job or jobs()),
            "runs/6/jobs": json.dumps(jobs({**STEP, "conclusion": "skipped"}))}


@pytest.fixture()
def waiting(road):
    """road(), but the real judge finds no order in pull request 7."""
    data = json.loads((road.box / "samples").read_text())
    data["answers"].update(next(x for x in data["samples"] if x["name"] == "no order")["but"])
    (road.box / "samples").write_text(json.dumps(data))

    def ask(files, github, **more):
        (road.box / "way").write_text(json.dumps(github))
        return road(None, files, **more)
    return ask


@pytest.mark.parametrize("files", [[RUNNER, TEST, manifest(*BUMP)], ["plugins/prd-os/scripts/prd_split.py", TEST]])
def test_a_repair_of_the_runner_with_a_red_then_green_test_passes_and_says_so(waiting, files):
    posts, said = waiting(files, way(), post=("--post", "kipi/road"))
    assert posts["kipi/road"]["state"] == "success", said
    assert "REPAIR" in posts["kipi/road"]["description"] and "WITHOUT A CLOSED ORDER" in posts["kipi/road"]["description"]
    assert posts["kipi/road-repair"]["conclusion"] == "neutral"   # the record: pr-owner.py lists it


@pytest.mark.parametrize("why, files, github", [
    ("outside road files", [RUNNER, TEST, "a.py"], way()),
    ("outside road files", [RUNNER, TEST, ".prd-os/issues/ASK-1.md"], way()),
    ("changes a workflow", [RUNNER, TEST, ".github/workflows/road.yml"], way()),
    ("changes a workflow", [RUNNER, TEST, ".github/workflows/verify.yml"], way()),
    ("no test", [RUNNER], way()),
    ("not measured", [RUNNER, TEST], way(job=jobs({**STEP, "conclusion": "skipped"}))),   # green on main too, or red on both
    ("not measured", [RUNNER, TEST], way(job=jobs(name="verify"))),   # the step's name in another job
    ("not measured", [RUNNER, TEST], way(runs=(RUN, {**RUN, "id": 6}))),   # the newest run counts
    ("no finished run", [RUNNER, TEST], way(runs=())),   # the Mac's login can post any status, and no run
    ("no finished run", [RUNNER, TEST], way(runs=({**RUN, "head_sha": "b" * 40},))),
    ("no finished run", [RUNNER, TEST], way(runs=({**RUN, "head_branch": "sana/other"},))),
    ("no finished run", [RUNNER, TEST], way(runs=({**RUN, "head_repository": {"id": 2}},))),
    ("no finished run", [RUNNER, TEST], way(runs=({**RUN, "event": "workflow_dispatch"},))),
    ("no finished run", [RUNNER, TEST], way(runs=({**RUN, "path": ".github/workflows/mine.yml"},))),
    ("no finished run", [RUNNER, TEST], way(runs=(RUN, {**RUN, "id": 6, "status": "in_progress"}))),
    # A base with its own verify.yml gives a run with this head, branch and path, and GitHub does not name the base.
    ("another pull request", [RUNNER, TEST], way(prs=(7, 6))),
    ("its base was changed", [RUNNER, TEST], way(events="labeled\nbase_ref_changed")),
    ("its base was changed", [RUNNER, TEST], way(events="automatic_base_change_succeeded")),
    ("a fork", [RUNNER, TEST], way(fork=2))])
def test_any_other_waiting_pr_gets_no_way_in(waiting, why, files, github):
    posts, said = waiting(files, github)
    assert list(posts) == ["kipi/road-report"] and posts["kipi/road-report"]["conclusion"] == "neutral", said
    assert f"no way in for PR #7: {why}" in said


def test_a_way_in_that_cannot_be_recorded_does_not_go_green(waiting, road):
    (road.box / "refuse").write_text("kipi/road-repair")
    posts, said = waiting([RUNNER, TEST], way(), code=75)
    assert posts["kipi/road-report"]["conclusion"] == "neutral", said


REPAIRED = "from pathlib import Path\ndef test_x(): assert '# repaired' in (Path(__file__).parent / 'issue_runner.py').read_text()\n"


@pytest.mark.parametrize("code, change", [
    (0, {TEST: REPAIRED}),
    (1, {TEST: "def test_x(): pass\n"}),   # green on main as well
    (1, {TEST: "def test_x(): assert 0\n"}),   # red on both
    (1, {TEST: REPAIRED + "def test_y(): assert 0\n"}),   # one proves it, one is red here
    (1, {TEST: "import no_such_module\n"}),
    (1, {TEST: "import pathlib\nassert '# repaired' in (pathlib.Path(__file__).parent / 'issue_runner.py').read_text()\ndef test_x(): pass\n"}),
    (1, {}), (1, {TEST: REPAIRED, "a.py": "x = 1\n"}), (1, {TEST: REPAIRED, ".github/workflows/road.yml": "name: x\n"})],
    ids=["proven", "green on main", "red on both", "red here", "does not load", "does not load on main", "no test", "outside", "a workflow"])
def test_the_measuring_runs_the_prs_test_on_main_and_on_the_merge(road, code, change):
    copy = road.box.parent / "copy"

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=copy, check=True, capture_output=True)
    git("init", "-qb", "main"), git("add", "-A"), git("commit", "-qm", "main"), git("checkout", "-qb", "pr")
    for path, text in {RUNNER: (copy / RUNNER).read_text() + "# repaired\n", **change}.items():
        (copy / path).parent.mkdir(parents=True, exist_ok=True)
        (copy / path).write_text(text)
    git("add", "-A"), git("commit", "-qm", "pr"), git("checkout", "-q", "main"), git("merge", "-q", "--no-ff", "-m", "m", "pr")
    done = subprocess.run([sys.executable, str(ROOT / REPAIR), "--measure", str(copy)], capture_output=True, text=True)
    assert done.returncode == code and "measured:" in done.stdout, done.stdout + done.stderr


def test_verify_measures_with_mains_copy_and_without_any_right_to_write():
    text = (ROOT / ".github/workflows/verify.yml").read_text().split("\n  road-way-in:\n")[1]
    job = "\n".join(x for x in text.split("\n") if not x.strip().startswith("#"))
    for want in ("name: road way-in\n", "if: github.event_name == 'pull_request'\n", "permissions:\n      contents: read\n    ",
                 "persist-credentials: false", 'worktree add --detach "$RUNNER_TEMP/main" HEAD^1',
                 'python3 "$RUNNER_TEMP/main/q-system/.q-system/scripts/road-repair.py" --measure "$GITHUB_WORKSPACE"',
                 "id: measure\n        continue-on-error: true\n",
                 "- name: a test is red on main and green here\n        if: steps.measure.outcome == 'success'\n"):
        assert want in job, want
    assert "write" not in job and "actions: read" in (ROOT / ".github/workflows/road.yml").read_text()


def test_every_file_of_the_runner_is_there_and_says_why():
    assert all((ROOT / path).is_file() and len(why) > 10 for path, why in json.loads(LIST.read_text())["runner"].items())


@pytest.mark.parametrize("keys", [["files"], ["files", "runner"]], ids=["broken judge", "broken runner"])
def test_a_file_that_has_to_change_with_its_twin_has_the_twin_listed_too(keys):
    """Tests hold the copies equal, so with one of the two unlisted the repair is red or gets no way in."""
    listed = {path for key in keys for path in json.loads(LIST.read_text())[key]}
    found = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    copies = {(Path(x).name, (ROOT / x).read_bytes()) for x in listed}
    assert [x for x in found if x not in listed and (Path(x).name, (ROOT / x).read_bytes()) in copies] == []


# A branch's own workflow can post a green kipi/road as the same app, so a green counts only by GitHub's record of its run.
URL, WHEN = "https://github.com/o/r/actions/runs/5", "2026-12-29T07:32:20Z"
ROAD_RUN = {"path": ".github/workflows/road.yml", "event": "workflow_run", "head_branch": "main", "head_sha": "c" * 40}
SAID = {"name": f"road {HEAD}", "status": "completed", "started_at": "2026-12-29T07:32:18Z", "completed_at": "2026-12-29T07:32:30Z",
        "steps": [{"name": "kipi/road is green", "conclusion": "success"}]}


def seen(url=URL, when=WHEN, run=ROAD_RUN, job=SAID, main="identical", state="SUCCESS", base="main", checks=(), merged=None, known=None, before=()):
    pull = {"number": 7, "headRefOid": HEAD, "baseRefName": base, "mergedAt": merged, "commits": {"nodes": [
        {"commit": {"status": state and {"context": {"state": state, "targetUrl": url, "createdAt": when}, "known": known},
                    "statusCheckRollup": {"contexts": {"totalCount": len(checks), "nodes": [x if isinstance(x, dict) else {"name": x} for x in checks[:100]]}}}}]}}
    found = {"open": {"nodes": [] if merged else [pull]}, "merged": {"nodes": [pull] if merged else []}, "defaultBranchRef": {"name": "main"}}
    return {"graphql": json.dumps({"data": {"repository": found}}), "runs/5/jobs": json.dumps({"total_count": 1, "jobs": [job]}),
            "runs/5": json.dumps(run), "compare/": json.dumps({"status": main}),
            "/statuses?": json.dumps([{"context": "kipi/road", "state": s, "target_url": u, "created_at": when}
                                      for s, u in [*([(state.lower(), url)] if state else []), *before]])}


def look(road, github, *more, code=0):
    (road.box / "way").write_text(json.dumps(github))
    return road(None, [], how=["--look", *more], code=code)


HAND = {**ROAD_RUN, "event": "workflow_dispatch"}
FAKES = {"names no run": seen(url=None), "a job called kipi/road": seen(state=None, checks=["kipi/road"]),
         "a job behind 100 others": seen(state=None, checks=["x"] * 101), "another site": seen(url="https://github.com.x.io/o/r/actions/runs/5"),
         "another workflow": seen(run={**ROAD_RUN, "path": ".github/workflows/mine.yml"}),
         "another branch": seen(run={**HAND, "head_branch": "sana/x"}), "a push": seen(run={**ROAD_RUN, "event": "push"}),
         "a tag called main": seen(run=HAND, main="diverged"),
         "another head": seen(job={**SAID, "name": "road " + "b" * 40}),
         "that run said waiting": seen(job={**SAID, "steps": [{"name": "kipi/road is green", "conclusion": "skipped"}]}),
         "an old green again": seen(when="2026-12-29T07:32:31Z"), "before that run": seen(when="2026-12-29T07:32:17Z")}


@pytest.mark.parametrize("how", FAKES)
def test_a_green_that_mains_judge_did_not_write_is_taken_back_and_recorded(road, how):
    posts, said = look(road, FAKES[how])
    assert posts["kipi/road"]["state"] == "pending" and "not the judge" in posts["kipi/road"]["description"], said
    assert posts["kipi/road"]["path"].endswith("/statuses/" + HEAD) and len(posts["kipi/road"]["description"]) <= 140
    assert posts["kipi/road-fake"]["state"] == "success"   # the record: any other state reads as a failed test


@pytest.mark.parametrize("github", [
    seen(), seen(run=HAND), seen(run=HAND, main="behind"), seen(job={**SAID, "status": "in_progress", "completed_at": None}),
    seen(url=None, state="PENDING", checks=["kipi/road"]), seen(state=None, checks=["verify"]), seen(url=None, base="side")],
    ids=["real", "the button", "main moved on", "still running", "pending", "no answer", "not into main"])
def test_a_real_green_stays_untouched(road, github):
    assert look(road, github)[0] == {}


NOW = "2999-01-01T00:00:00Z"


@pytest.mark.parametrize("github, recorded", [
    (seen(url=None, merged=NOW), True), (seen(state="PENDING", merged=NOW, before=[("success", None)]), True),
    (seen(state="PENDING", merged=NOW), False), (seen(state="PENDING", merged=NOW, before=[("success", URL)]), False),
    (seen(state=None, checks=["kipi/road"], merged=NOW), True), (seen(merged=NOW), False), (seen(state=None, merged=NOW), False),
    (seen(url=None, merged=NOW, known={"state": "SUCCESS"}), False), (seen(url=None, when="2020", merged="2020"), False)],
    ids=["a fake", "hidden behind a pending", "the judge still said waiting", "a real green before a pending", "a job called so", "real", "before the switch", "recorded before", "long ago"])
def test_a_merged_pull_request_without_the_judges_green_is_recorded_once(road, github, recorded):
    assert list(look(road, github)[0]) == (["kipi/road-fake"] if recorded else [])


def job(name="verify", path=None, conclusion="SUCCESS", link="https://github.com/o/r/actions/runs/5/job/9"):
    return {"name": name, "conclusion": conclusion, "databaseId": 9, "detailsUrl": link,
            "checkSuite": {"workflowRun": path and {"file": {"path": f".github/workflows/{path}"}}}}


REAL, FAKE = job(path="verify.yml"), job(path="mine.yml")
FOREIGN = {"another workflow": [REAL, FAKE], "no workflow": [job()], "validate too": [job("validate", "verify.yml")],
           "made through the API": [job(path="verify.yml", link="https://github.com/o/r/runs/9")],
           "a status": [REAL, {"context": "verify", "state": "SUCCESS"}]}


@pytest.mark.parametrize("how", FOREIGN)
def test_a_green_test_that_another_workflow_made_is_held_and_recorded(road, how):
    name = "validate" if "validate" in how else "verify"
    posts, said = look(road, seen(state=None, checks=FOREIGN[how]), "--since", NOW)
    assert list(posts) == ["kipi/road-fake", name] and posts[name]["state"] == "pending", said
    assert "new push" in posts[name]["description"] and len(posts[name]["description"]) <= 140
    (road.box / "posted").unlink()
    assert list(look(road, seen(state=None, checks=FOREIGN[how], merged=NOW))[0]) == ["kipi/road-fake"]


@pytest.mark.parametrize("name, github", [("verify", seen(state=None, checks=[REAL, FAKE])), ("kipi/road", seen(url=None))])
def test_a_fake_is_not_held_before_its_record_is_there(road, name, github):
    """A held one is not looked at again, so without the record Sana never heard of it (PR #1897 r1)."""
    (road.box / "refuse").write_text("kipi/road-fake")
    assert look(road, github, code=75)[0] == {}
    (road.box / "refuse").unlink()
    assert list(look(road, github)[0]) == ["kipi/road-fake", name]


@pytest.mark.parametrize("github", [
    seen(state=None, checks=[REAL, job("validate", "validate.yml"), job("other", "mine.yml")]),
    seen(state=None, checks=[job(path="mine.yml", conclusion="FAILURE"), job(path="mine.yml", conclusion=None)]),
    seen(state=None, checks=[FAKE, {"context": "verify", "state": "PENDING"}]), seen(state=None, checks=[FAKE], base="side"),
    seen(checks=[FAKE], merged=NOW, known={"state": "SUCCESS"}), seen(state=None, checks=[FAKE], merged="2020")],
    ids=["real ones", "not green", "held before", "not into main", "recorded before", "long ago"])
def test_a_real_test_and_a_known_fake_stay_untouched(road, github):
    assert look(road, github)[0] == {}


# kipi/reviewer-approved is a status of the reviewer's login, so a green counts by the review it leads to.
REVIEW, LINK, OLD = "kipi/reviewer-approved", "https://github.com/o/r/pull/7#issuecomment-", "b" * 40
CARRIED = f"carried {OLD[:8]}->{HEAD[:8]}, PR diff unchanged, no new review: APPROVE"
LIGHT = "light lane, size S (0 app lines), CI green, no model review: APPROVE"


def row(said="APPROVE", link=1, by="owner", state="success", when=WHEN, context=REVIEW, sha=HEAD):
    return {"context": context, "state": state, "description": said, "target_url": link and f"{LINK}{link}", "created_at": when,
            "creator": {"login": by}, "url": f"https://api.github.com/repos/o/r/statuses/{sha}"}


def comment(by="owner", body="## Verdict: APPROVE\n", on=7, when=WHEN):
    return json.dumps({"user": {"login": by}, "body": body, "created_at": when, "issue_url": f"https://api.github.com/repos/o/r/issues/{on}"})


def reviewed(*rows, old=(row(sha=OLD),), said=comment(), other=OLD, merged=None, known=None, base="main", at="2999-01-01T00:00:00Z"):
    """What GitHub says of a head with these statuses, newest first; `old` are those of the head before it."""
    github = seen(state=None, merged=merged, base=base)
    asked = json.loads(github["graphql"])
    pull = (asked["data"]["repository"]["open"]["nodes"] + asked["data"]["repository"]["merged"]["nodes"])[0]
    newest = next(x for x in rows if x["context"] == REVIEW)
    pull["commits"]["nodes"][0]["commit"]["status"] = {"context": None, "known": known, "review": {
        "state": newest["state"].upper(), "createdAt": at, "creator": {"login": newest["creator"]["login"].removesuffix("[bot]")}}}
    return {"graphql": json.dumps(asked), f"commits/{HEAD}/statuses": json.dumps(rows), f"commits/{OLD[:8]}/statuses": json.dumps(old) if old else "HTTP 422",
            "issues/comments/1": said, "issues/comments/2": comment(), "pulls/8": json.dumps({"head": {"sha": other}}),
            "commits/": json.dumps({"commit": {"committer": {"date": "2026-12-29T07:00:00Z"}}})}


JOB, BARE = "github-actions[bot]", row(link=None)
SECOND = [row("risk: reviewer + second signal: APPROVE", None), row(link=2, context="kipi/codex-approved"), row("risk hold (high): APPROVE", state="pending")]
FLOOR = row("no reviewer verdict at this head (floor: absent is not approved)", None, by=JOB, state="failure", sha=OLD)
UNREAD = {"a job posted it, with a real comment": reviewed(row(by=JOB), said=comment(by=JOB)), "no comment": reviewed(BARE),
          "the comment is gone": reviewed(row(), said="HTTP 404"), "a refusal": reviewed(row(), said=comment(body="## Verdict: REQUEST CHANGES\n")),
          "another login's comment": reviewed(row(), said=comment(by="x")), "another PR's comment": reviewed(row(), said=comment(on=8)),
          "a review older than the commit": reviewed(row(), said=comment(when="2026-12-29T06:59:59Z")),
          "carried from nowhere": reviewed(row(CARRIED, None), old=()), "carried from a refusal": reviewed(row(CARRIED, None), old=[row(state="failure")]),
          "an approval before a refusal": reviewed(BARE, row(state="failure"), row()),
          "no second reader": reviewed(SECOND[0], SECOND[2])}


@pytest.mark.parametrize("how", UNREAD)
def test_a_green_that_no_review_stands_behind_is_held_and_recorded(road, how):
    posts, said = look(road, UNREAD[how])
    assert list(posts) == ["kipi/road-fake", REVIEW] and posts[REVIEW]["state"] == "pending", said
    held = posts[REVIEW]["description"]
    # Without --full the reviewer posts its record again, without a link when there was none (PR #1917 r1).
    # pr-owner.py reads "cap" and approved_waits.py reads "risk hold" in a pending one as their own.
    assert len(held) <= 140 and held.endswith("pr-review-agent.sh 7 --post --full") and "cap" not in held.lower() and not held.startswith("risk hold")
    assert posts["kipi/road-fake"]["description"].startswith(f"{REVIEW} is not from a review")


@pytest.mark.parametrize("github", [
    reviewed(row()), reviewed(row(CARRIED, None)), reviewed(*SECOND), reviewed(row(LIGHT, None)),
    reviewed(row(CARRIED, None), old=[row(LIGHT, None, sha=OLD)]), reviewed(BARE, row()), reviewed(row(), said=comment(on=8), other=HEAD),
    reviewed(*SECOND, said=comment(on=8), other=HEAD), reviewed(row(CARRIED, None), old=[FLOOR, row(sha=OLD)]),
    reviewed(row(state="pending"), BARE), reviewed(BARE, base="side"), reviewed(BARE, merged=NOW, known={"state": "SUCCESS"}),
    reviewed(BARE, merged="2020", at="2020")],
    ids=["a comment", "carried", "a second reader", "the light lane", "a carried light lane", "posted again without its link",
         "a PR that replaced another at this head", "the other reader read the one it replaced", "carried from under the floor's red", "held before", "not into main", "recorded before", "long ago"])
def test_a_green_with_a_review_behind_it_stays_untouched(road, github):
    assert look(road, github)[0] == {}


def test_after_a_merge_the_green_that_opened_it_is_recorded_and_not_what_came_later(road):
    after = row(state="pending", when="2999-01-02T00:00:00Z")
    assert list(look(road, reviewed(after, BARE, merged=NOW))[0]) == ["kipi/road-fake"]
    (road.box / "posted").unlink()
    assert look(road, reviewed({**BARE, "created_at": after["created_at"]}, row(), merged=NOW))[0] == {}


def test_a_workflows_end_asks_only_for_a_jobs_green_and_no_answer_holds_nothing(road):
    """GitHub gives the token 1000 questions an hour, and a login's green starts no workflow: the clock's look has it."""
    assert look(road, reviewed(BARE), "--since", WHEN)[0] == {}
    ago = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - minutes * 60)) for minutes in (130, 110)]
    assert [REVIEW in look(road, reviewed(BARE, at=at))[0] for at in ago] == [False, True]
    (road.box / "posted").unlink()
    assert REVIEW in look(road, reviewed(row(by=JOB)), "--since", WHEN)[0]
    (road.box / "posted").unlink()
    assert look(road, reviewed(row(), said="HTTP 503"), code=75)[0] == {}


@pytest.mark.parametrize("ended", ["SUCCESS", "SKIPPED"])
def test_a_job_called_like_the_reviewer_is_held(road, ended):
    checks = [job(REVIEW, "mine.yml", ended), {"context": REVIEW, "state": "SUCCESS"}]
    assert list(look(road, seen(state=None, checks=checks))[0]) == ["kipi/road-fake", REVIEW]
    (road.box / "posted").unlink()
    assert look(road, seen(state=None, checks=checks[1:]))[0] == {}


def test_the_status_names_the_button_when_a_re_run_made_the_real_green_look_old(road):
    said = look(road, seen(when="2026-12-29T07:32:31Z"))[0]["kipi/road"]["description"]
    assert "re-run" in said and said.endswith("run road.yml with ask-open") and len(said) <= 140


def test_an_older_green_is_not_asked_again_and_no_answer_changes_nothing(road):
    assert look(road, seen(url=None), "--since", "2026-12-29T07:32:21Z")[0] == {}
    assert "kipi/road" in look(road, seen(url=None), "--since", WHEN)[0]
    (road.box / "posted").unlink()
    (road.box / "down").write_text("99")
    assert look(road, seen(url=None), code=75)[0] == {}


def test_road_yml_looks_when_any_workflow_ends_and_leaves_the_judges_word_in_its_own_record():
    text = (ROOT / ".github/workflows/road.yml").read_text()
    for want in ('workflows: ["**"]', "schedule:", "name: road ${{ matrix.head }}\n", "road-repair.py --look",
                 "- name: kipi/road is green\n        if: steps.judge.outputs.green == 'true'\n"):
        assert want in text, want


@pytest.mark.parametrize("judge, files, green", [(None, [JUDGE], "true"), (BROKEN["stops"], [JUDGE], "true"), (BROKEN["stops"], ["a.py"], "false")])
def test_the_answer_names_its_run_and_tells_the_job_what_it_said(road, judge, files, green):
    out = road.box / "output"
    road.env.update(GITHUB_SERVER_URL="https://github.com", GITHUB_REPOSITORY="o/r", GITHUB_RUN_ID="5", GITHUB_OUTPUT=str(out))
    posts, said = road(judge, files, post=("--post", "kipi/road"))
    assert posts["kipi/road"]["target_url"] == URL, said
    assert out.read_text().splitlines()[-1] == f"green={green}"

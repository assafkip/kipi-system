"""When the road judge is broken, only a pull request of the road's own files goes green (ASK-3829, step C2).
Each case runs a copy of the listed files in tmp_path, with a `gh` that answers from a file. Nothing reaches GitHub."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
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
    ask.run, ask.box = run, box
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


def test_one_command_asks_again_for_every_open_pull_request_into_main(road):
    (road.box / "main").write_text(main_asks("kipi/road"))
    rows = f"7\t{HEAD}\tmain\tmain\n8\t{'b' * 40}\tmain\tmain\n9\t{'c' * 40}\tside\tmain"
    road(BROKEN["stops"], ["app.py"], rows, how=["--open"])
    asked = [json.loads(p) for p in (road.box / "posted").read_text().splitlines()]
    assert sorted(a[-40:] for p in asked for a in p if "/statuses/" in a) == [HEAD, "b" * 40]
    assert all("context=kipi/road" in p and "state=pending" in p for p in asked)


def test_one_pull_request_without_an_answer_makes_that_command_fail(road):
    (road.box / "refuse").write_text("kipi/road")
    road(BROKEN["stops"], ["app.py"], code=75, how=["--open"])
    (road.box / "down").write_text("99")
    road(None, [JUDGE], code=75, how=["--open"])

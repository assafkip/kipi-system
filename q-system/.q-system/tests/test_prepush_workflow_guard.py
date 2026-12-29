"""A push whose workflow could post a required check's green is refused before it leaves the Mac (ASK-3829, C4k).

Real pushes to a bare repo in tmp_path. The hook runs the line that this repo's lefthook.yml names, and origin/main
holds this repo's real workflow files. Nothing reaches GitHub."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
GUARD, FLOWS = "q-system/.q-system/scripts/prepush-workflow-guard.py", ".github/workflows/"
pytestmark = pytest.mark.skipif(not (REPO / "instance-registry.json").is_file(), reason="only the skeleton has these checks")
PLAIN = """name: mine
on: push
permissions: {contents: read}
jobs:
  one:
    runs-on: ubuntu-latest
    steps:
      - run: echo hello
"""


@pytest.fixture
def lane(tmp_path):
    tree, env = tmp_path / "tree", {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "LEFTHOOK"))}
    env |= {"GIT_CONFIG_GLOBAL": str(tmp_path / "none"), "GIT_CONFIG_SYSTEM": "/dev/null"}
    for who in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{who}_NAME": "t", f"GIT_{who}_EMAIL": "t@t"}

    def git(*a, ok=True):
        return subprocess.run(["git", *a], cwd=tree, env=env, check=ok, capture_output=True, text=True)

    def push(files, ref="topic"):
        """files: path -> new text, a function of the old text, or None to delete. Returns (refused, what was said)."""
        for path, text in files.items():
            p = tree / path
            p.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                p.unlink()
                continue
            new = text(p.read_text()) if callable(text) else text
            assert not p.exists() or new != p.read_text(), "the case changes nothing"
            p.write_text(new)
        git("add", "-A")
        git("commit", "-q", "-m", "x")
        done = git("push", "origin", f"HEAD:refs/heads/{ref}", ok=False)
        assert "Traceback" not in done.stderr, done.stderr
        assert (done.returncode != 0) == ("workflow guard: REFUSED" in done.stderr), done.stderr
        return done.returncode != 0, done.stderr

    shutil.copytree(REPO / FLOWS, tree / FLOWS)
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "remote.git")], check=True, env=env)
    for a in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "base"),
              ("remote", "add", "origin", str(tmp_path / "remote.git")), ("push", "-q", "origin", "main"),
              ("fetch", "-q", "origin"), ("checkout", "-q", "-b", "topic")):
        git(*a)
    step = re.search(r"(?m)^    workflow-guard:\n      run: (.+)\n      use_stdin: true$", (REPO / "lefthook.yml").read_text())
    assert step, "lefthook.yml does not run the guard with git's lines"
    hook = tree / ".git/hooks/pre-push"
    hook.parent.mkdir(exist_ok=True)
    assert GUARD in step[1]   # the tracked file itself runs, with the small repository as its folder
    hook.write_text(f"#!/bin/sh\n{step[1].replace(GUARD, repr(str(REPO / GUARD)))}\n")
    hook.chmod(0o755)
    push.git = git
    return push


def mine(old="", new=""):
    assert old in PLAIN
    return {FLOWS + "mine.yml": PLAIN.replace(old, new) if old else PLAIN}


RIGHTS, JOB, RUN = "permissions: {contents: read}", "  one:\n", "echo hello"
BAD = {
    "statuses right": mine(RIGHTS, "permissions: {statuses: write}"), "checks right": mine(RIGHTS, "permissions: {checks: write}"),
    "all rights": mine(RIGHTS, "permissions: write-all"), "right on the job": mine(JOB, JOB + "    permissions: {statuses: write}\n"),
    "all rights on the job": mine(JOB, JOB + "    permissions: write-all\n"),
    "a job called verify": mine(JOB, "  verify:\n"), "a job named kipi/road": mine(JOB, JOB + "    name: kipi/road\n"),
    "a name put together": mine(JOB, JOB + "    name: kipi/${{ github.event.x }}\n"),
    "a name from one expression": mine(JOB, JOB + "    name: ${{ vars.NAME }}\n"),
    "posts a status": mine(RUN, "gh api repos/o/r/statuses/$GITHUB_SHA -f context=kipi/reviewer-approved"),
    "posts a check run": mine(RUN, "curl https://api.github.com/repos/o/r/check-runs -d name=validate"),
    "the name is in env": mine("- run: " + RUN, "- run: gh api repos/o/r/statuses/x -f context=$N\n        env: {N: kipi/road}"),
    "not yaml": {FLOWS + "mine.yml": "jobs: ["}, "no jobs": {FLOWS + "mine.yml": "- a list\n"},
    "the other ending": {FLOWS + "mine.yaml": PLAIN.replace(RIGHTS, "permissions: write-all")},
    "a name git puts in quotes": {FLOWS + "min\u00e9.yml": PLAIN.replace(RIGHTS, "permissions: write-all")},
    "another file's right": {FLOWS + "ticket-passes.yml": lambda s: re.sub(r"(?m)^permissions:\n", "permissions:\n  statuses: write\n", s)},
    "road.yml starts on a push": {FLOWS + "road.yml": lambda s: re.sub(r"(?m)^on:\n", "on:\n  push:\n", s)},
    "road.yml gives its rights up and starts on a push": {FLOWS + "road.yml": lambda s: re.sub(
        r"(?m)^on:\n", "on:\n  push:\n", s.replace(": write", ": read").replace("\n  look:\n", "\n  kipi/road:\n"))},
    "road.yml has a job verify": {FLOWS + "road.yml": lambda s: s.replace("\n  look:\n", "\n  verify:\n")},
    "verify.yml asks for the right": {FLOWS + "verify.yml": lambda s: s.replace("\n  verify:\n", "\n  verify:\n    permissions: {statuses: write}\n")},
}
FINE = {
    "a plain workflow": mine(), "no permissions block": mine(RIGHTS + "\n", ""), "a list of rights that only read": mine(RIGHTS, "permissions: read-all"),
    "reads a status": mine(RUN, "gh api repos/o/r/commits/x/status"), "a fixed part in the name": mine(JOB, JOB + "    name: part ${{ matrix.n }}\n"),
    "an example elsewhere": {"docs/mine.yml": PLAIN.replace(RIGHTS, "permissions: write-all")},
    "a workflow taken away": {FLOWS + "heartbeat.yml": None},
    "road.yml by the clock": {FLOWS + "road.yml": lambda s: s.replace("cron:", "cron:  ")},
}
OWN = sorted(p.name for p in (REPO / FLOWS).glob("*.y*ml"))


@pytest.mark.parametrize("how", BAD)
def test_a_push_that_could_post_the_green_is_refused(lane, how):
    refused, said = lane(BAD[how])
    assert refused and ".github/workflows/" in said, said


@pytest.mark.parametrize("how", FINE)
def test_other_pushes_go_through(lane, how):
    refused, said = lane(FINE[how])
    assert not refused, said


def test_an_honest_change_of_every_workflow_on_main_goes_through(lane):
    refused, said = lane({FLOWS + name: lambda s: s + "\n# a comment\n" for name in OWN})
    assert not refused, said


def test_the_tip_counts_also_behind_main_and_on_a_tag(lane):
    fake = PLAIN.replace(RIGHTS, "permissions: write-all")
    lane.git("update-ref", "refs/remotes/origin/main", "HEAD")
    assert lane({FLOWS + "mine.yml": fake})[0] and lane({"note": "a later commit does not hide it"})[0]
    assert lane.git("push", "origin", "HEAD:refs/tags/v1", ok=False).returncode != 0
    assert not lane({FLOWS + "mine.yml": None})[0]   # taken out again: the tip is what GitHub runs
    lane.git("update-ref", "-d", "refs/remotes/origin/main")
    assert lane({"note": "no main to compare with, so main's own rights are new"})[0]
    assert lane.git("push", "origin", ":refs/heads/topic", ok=False).returncode == 0   # a delete brings nothing


def test_a_file_that_owns_no_check_keeps_no_right_from_main(lane):
    lane(mine(RIGHTS, "permissions: write-all"))
    lane.git("update-ref", "refs/remotes/origin/main", "HEAD")
    assert lane({FLOWS + "mine.yml": lambda s: s + "# later\n"})[0]

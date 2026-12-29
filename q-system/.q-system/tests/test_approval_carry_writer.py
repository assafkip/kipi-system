"""The reviewer's carry of an approval names the head it now stands on (ASK-3829).

The real pr-review-agent.sh runs its real carry here, and the real converge.sh reads the record after it,
against a GitHub with one pull request (fixtures/one_pr_gh.py). No model is asked, nothing leaves the machine.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "fixtures"))
import road_world  # noqa: E402

SCRIPTS = HERE.parent / "scripts"
RECORD = "o_kipi-system__pr-7.verdict.json"


def sh(*args, cwd=None, env=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def git(repo, *args):
    done = sh("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def approved(tmp_path):
    """An approved PR whose head then moved by an empty commit: a clean carry."""
    repo, reviews = tmp_path / "repo", tmp_path / "home/.config/kipi/pr-reviews"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    git(tmp_path, "init", "-q", "-b", "main", "repo")
    git(repo, "config", f"url.{tmp_path}/origin.git.insteadOf", "https://github.com/o/kipi-system.git")
    git(repo, "remote", "add", "origin", "https://github.com/o/kipi-system.git")
    (repo / "tool.txt").write_text("old\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "base"); git(repo, "push", "-q", "origin", "main")
    git(repo, "checkout", "-qb", "sana/ask-811")
    (repo / "tool.txt").write_text("new\n")
    git(repo, "commit", "-qam", "change"); read = git(repo, "rev-parse", "HEAD")
    git(repo, "commit", "-q", "--allow-empty", "-m", "close"); head = git(repo, "rev-parse", "HEAD")
    git(repo, "push", "-q", "origin", "sana/ask-811"); git(repo, "push", "-q", "origin", "HEAD:refs/pull/7/head")
    reviews.mkdir(parents=True)
    (reviews / RECORD).write_text(json.dumps({"pr": 7, "issue": "ASK-811", "verdict": "APPROVE", "usable": True, "round": 1,
                                              "head_sha": read, "degraded": False, "review": "", "ts": "2026-12-29T00:00:00Z"}))
    (tmp_path / "gh.json").write_text(json.dumps({"branch": "sana/ask-811", "title": "Fix the tool (ASK-811)", "statuses": {
        read: [{"context": "kipi/reviewer-approved", "state": "success", "description": "APPROVE"}]}}))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/gh").symlink_to(HERE / "fixtures/one_pr_gh.py")

    def review(*args):
        env = {**os.environ, "HOME": str(tmp_path / "home"), "ONE_PR": str(tmp_path), "KIPI_NOTIFY": "/usr/bin/true",
               "KIPI_STATE_DIR": str(tmp_path / "state"), "KIPI_FLEET_API_KEYS": "0", "KIPI_AWS_BIN": "/usr/bin/false",
               "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"}
        return sh("bash", SCRIPTS / "pr-review-agent.sh", "7", "--repo", repo, "--issue", "ASK-811", *args, env=env)

    return repo, reviews / RECORD, read, head, review


def test_a_posted_carry_is_kept_in_the_record(approved):
    repo, record, read, head, review = approved
    before = json.loads(record.read_text())
    done = review("--post")
    after = json.loads(record.read_text())
    assert "approval carried" in done.stdout, done.stdout + done.stderr
    assert (after.pop("carried_head", None), after.pop("carried_head_of", None)) == (head, read)
    assert after == before, "what a model read, its round and its time stay as they were"


@pytest.mark.parametrize("how", ["dry run", "GitHub refuses the status"])
def test_a_carry_that_did_not_reach_github_is_not_kept(approved, how):
    repo, record, _, _, review = approved
    before = record.read_text()
    if how != "dry run":
        (repo.parent / "no-status").touch()
    done = review(*([] if how == "dry run" else ["--post"]))
    assert "approval carried" in done.stdout, done.stdout + done.stderr
    assert record.read_text() == before


def converge(repo, record):
    work = repo.parent
    env = {**os.environ, "HOME": str(work / "home"), "ONE_PR": str(work), "KIPI_STATE_DIR": str(record.parents[1]),
           "KIPI_TARGET_REPO": str(repo), "KIPI_CONVERGE_WORKER": "/usr/bin/true", "KIPI_NOTIFY": "/usr/bin/true",
           "PATH": f"{work}/bin:{os.environ['PATH']}"}
    done = sh("bash", SCRIPTS / "converge.sh", "--issue", "ASK-811", cwd=repo, env=env)
    return done.returncode, "never reviewed" in done.stdout, done.stdout


def test_converge_ends_at_a_carried_head_and_not_at_the_next_push(approved):
    """PR 1839, round 4: converge.sh paged "unreviewed code" for a PR that was closed and approved."""
    repo, record, _, _, review = approved
    review("--post")
    assert converge(repo, record)[:2] == (1, False)
    git(repo, "commit", "-q", "--allow-empty", "-m", "one more")
    git(repo, "push", "-q", "origin", "sana/ask-811")
    assert converge(repo, record)[:2] == (5, True)


def test_converge_records_the_carry_over_its_own_receipt(approved):
    """converge.sh is the second writer: its receipt moves the head too, and its next run read that as new code."""
    repo, record, read, _, _ = approved
    git(repo, "checkout", "-q", "main")
    tree = repo.parent / "tree"
    git(repo, "worktree", "add", "-q", tree, "sana/ask-811")
    git(tree, "commit", "-q", "--allow-empty", "-m", "read"); at = git(tree, "rev-parse", "HEAD")
    git(tree, "push", "-q", "origin", "sana/ask-811")
    record.write_text(record.read_text().replace(read, at))
    state = json.loads((repo.parent / "gh.json").read_text())
    state["statuses"][at] = state["statuses"][read]
    (repo.parent / "gh.json").write_text(json.dumps(state))
    first = converge(repo, record)
    head = git(repo, "ls-remote", "origin", "refs/heads/sana/ask-811").split()[0]
    after = json.loads(record.read_text())
    assert head != at, first[2]
    assert (after["head_sha"], after.get("carried_head"), after.get("carried_head_of")) == (at, head, at), first[2]
    assert converge(repo, record)[:2] == (1, False)
    assert git(repo, "ls-remote", "origin", "refs/heads/sana/ask-811").split()[0] == head, "a second receipt moved it again"


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        yield one


@pytest.mark.parametrize("road", ["on", "report"])
def test_converge_brings_an_approved_pr_home_and_leaves_it_there(world, road):
    """PR 1839, round 4: the runs after an approval read the PR as unreviewed code. `on` closes the order, `report` does not."""
    seen = []
    for _ in range(3):
        code = world.run("converge.sh", "--issue", "ASK-811", road=road)
        seen.append((code, world.armed, world.closed, world.count("builds"), world.count("reads"), world.count("pages", "never reviewed")))
        first = world.head if len(seen) == 1 else first
        assert world.head == first, "a later run moved an approved head"
    assert seen == [(1, True, road == "on", 1, 1, 0)] * 3, world.said
    assert road == "report" or not world.count("pages", "NO prd-os receipt"), "a closed order is a receipt"
    read = json.loads((world.state / "pr-reviews/o_kipi-system__pr-7.verdict.json").read_text())
    after = world.git("diff", "--name-only", read["head_sha"], first).split()
    assert read["carried_head"] == first
    assert after == [".prd-os/receipts.jsonl"] if road == "report" else road_world.ORDER in after, "report closes nothing"
    assert world.git("worktree", "list").count("\n") == 0, "no tree is left behind"

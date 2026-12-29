"""An approval that was carried over a clean order close names the head it stands on (ASK-3829).

PR 1839 lost four review rounds because the verdict record kept the head a model read and each reader
compared it to the closed head by itself. The real pr-review-agent.sh runs its real carry here, against a
GitHub with one pull request (fixtures/one_pr_gh.py). No model is asked and nothing leaves the machine.
KIPI_SCRIPTS_UNDER_TEST points at another copy of the scripts, for a broken-copy run.
"""
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = Path(os.environ.get("KIPI_SCRIPTS_UNDER_TEST") or HERE.parent / "scripts")
RECORD = "o_kipi-system__pr-7.verdict.json"
ORDER = ".prd-os/issues/ASK-811.md"


def sh(*args, cwd=None, env=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def git(repo, *args):
    done = sh("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def lib(call, *args):
    """What pr-verdict-lib.sh answers a shell caller."""
    return sh("bash", "-c", f'. "$0"; {call}', SCRIPTS / "pr-verdict-lib.sh", *args).stdout.strip()


def load(name):
    spec = importlib.util.spec_from_file_location("carried_" + name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    before, read_sum = json.loads(record.read_text()), lib('read_sum_from_record "$1"', record)
    done = review("--post")
    after = json.loads(record.read_text())
    assert "approval carried" in done.stdout, done.stdout + done.stderr
    assert (after.pop("carried_head", None), after.pop("carried_from", None)) == (head, read)
    assert after == before, "what a model read, its round and its time stay as they were"
    assert lib('read_sum_from_record "$1"', record) == read_sum, "linear-worker.sh counts a review round when this sum changes"
    record.with_name("next.json").write_text(json.dumps({**before, "ts": "2026-12-29T01:00:00Z"}))
    assert lib('read_sum_from_record "$1"', record.with_name("next.json")) != read_sum, "a new read is a round"
    gate = 'rework_gate "$(verdict_from_record "$1")" "" "$(approved_head_from_record "$1")" "$2" >/dev/null; echo $?'
    assert lib(gate, record, head) == "10"
    git(repo, "commit", "-q", "--allow-empty", "-m", "one more")
    assert lib(gate, record, git(repo, "rev-parse", "HEAD")) == "40", "a later push is not covered by the carry"


@pytest.mark.parametrize("how", ["dry run", "GitHub refuses the status"])
def test_a_carry_that_did_not_reach_github_is_not_kept(approved, how):
    repo, record, _, _, review = approved
    before = record.read_text()
    if how != "dry run":
        (repo.parent / "no-status").touch()
    done = review(*([] if how == "dry run" else ["--post"]))
    assert "approval carried" in done.stdout, done.stdout + done.stderr
    assert record.read_text() == before


A, B, C = "a" * 40, "b" * 40, "c" * 40
CASES = {"no carry": ({}, A), "carried": ({"carried_head": B, "carried_from": A}, B),
         "a newer read replaced the head": ({"carried_head": B, "carried_from": C}, A),
         "a refusal took the approval back": ({"carried_head": B, "carried_from": A, "verdict": "REQUEST CHANGES"}, A),
         "an old record without a head": ({"head_sha": None}, "")}


@pytest.mark.parametrize("name", CASES)
def test_shell_and_python_give_one_answer(tmp_path, name):
    more, want = CASES[name]
    rec = {"verdict": "APPROVE WITH NITS", "usable": True, "head_sha": A, **more}
    (tmp_path / RECORD).write_text(json.dumps(rec))
    assert lib('approved_head_from_record "$1"', tmp_path / RECORD) == want
    waits = load("approved_waits")
    assert waits.approval_head(rec) == want
    assert [h for h in (A, B, C) if waits.approved_at(rec, h)] == ([want] if want and "refusal" not in name else [])


def test_a_seat_that_refuses_a_carried_head_takes_the_approval_back(tmp_path):
    (tmp_path / "codex").mkdir()
    (tmp_path / RECORD).write_text(json.dumps({"verdict": "APPROVE", "usable": True, "head_sha": A, "carried_head": B, "carried_from": A}))
    (tmp_path / "codex" / RECORD).write_text(json.dumps({"verdict": "BLOCK", "usable": True, "head_sha": B, "review": "r.md"}))
    call = f'. "$1"; risk_hold() {{ return 1; }}; OUT_DIR="$2"; REVIEW_SLUG=o/kipi-system; PR=7; POST=0; risk_demote {B}'
    lib(call, SCRIPTS / "review-risk-lib.sh", tmp_path)
    after = json.loads((tmp_path / RECORD).read_text())
    assert (after["verdict"], after["head_sha"]) == ("BLOCK", B), "the refusal is about the carried head"

"""The close comes after the last verdict the head needs (order r4m, ASK-3829). PR 1915 was asked for it too early."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402
from test_worker_answers_findings import ANSWER, answers  # noqa: E402


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        (one.top / "answers").write_text(ANSWER + "answer finding-1")
        yield one


def test_approved_then_pending_then_approved_closes_in_the_same_run(world):
    assert (world.work(second_says="approve\n"), world.armed, world.closed, world.count("seconds")) == (0, True, True, 1), world.said
    assert "road seal usage" not in world.said   # never asked for while the verdict is open: PR 1915 was, twice


def test_a_refusal_of_the_second_reader_goes_into_the_repair(world):
    assert (world.work(second_says="refuse\n"), world.armed, world.closed) == (0, False, False), world.said
    assert "road seal" not in world.said and "REQUEST CHANGES (round 1)" in world.said
    assert (world.work(edit="two", second_says="approve\n"), world.armed, world.closed, world.count("builds")) == (0, True, True, 2), world.said
    assert [row[:2] for row in answers(world)] == [("major", "rejected")]


def test_converge_repairs_what_the_second_reader_refused(world):
    (world.top / "second-says").write_text("refuse\napprove\n")
    (world.top / "answers").write_text(ANSWER + 'answer finding-1; echo "$BUILD" > "$ONE_PR/edit"')
    assert (world.run("converge.sh", "--issue", "ASK-811"), world.armed, world.closed, world.count("seconds")) == (1, True, True, 2), world.said


@pytest.mark.parametrize("then", ["approve", "die"])
def test_a_second_reader_that_dies_is_started_once_more(world, then):
    charged = world.work(second_says=f"die\n{then}\n")
    assert (charged, world.closed, world.count("seconds")) == (0, then == "approve", 2), world.said
    assert "road seal refused" not in world.said and "road seal usage" not in world.said


def test_at_the_deadline_the_pr_is_held_and_a_later_run_closes_it(world):
    world.env["KIPI_LAST_VERDICT_SECONDS"] = "2"
    (world.top / "second-says").write_text("slow\n")
    for _ in range(2):   # after the review, and at the start of a run on an existing PR
        assert (world.run("converge.sh", "--issue", "ASK-811"), world.armed, world.closed) == (9, False, False), world.said
        assert "NOT ATTEMPTED" in world.said and "is held: the second reader of" in world.said and "kipi-dispatch.sh starts it" in world.said
        assert "road seal" not in world.said
    world.env["KIPI_LAST_VERDICT_SECONDS"] = "60"
    assert (world.work(go=""), world.armed, world.closed, world.count("builds")) == (0, True, True, 1), world.said


def test_a_worker_killed_while_it_waits_leaves_a_pr_that_the_next_pass_offers(world, monkeypatch):
    (world.top / "second-says").write_text("slow\n")
    said = world.top / "killed"
    with said.open("w") as out:
        run = subprocess.Popen(["bash", str(road_world.SCRIPTS / "linear-worker.sh"), "--apply", "--limit", "1"], cwd=world.repo,
                               env={**world.env, "KIPI_ROAD": "on"}, stdout=out, stderr=out, start_new_session=True)
    until = time.time() + 90
    while "waits for the second one" not in said.read_text() and time.time() < until:
        time.sleep(0.5)
    os.killpg(run.pid, signal.SIGKILL)
    run.wait()
    (world.top / "go").touch()
    while not any(row["state"] == "success" for rows in json.loads((world.top / "gh.json").read_text())["statuses"].values() for row in rows):
        assert time.time() < until, said.read_text()
        time.sleep(0.5)
    # As Linear has it then: the ticket is started, its PR is open, and nobody works on it.
    monkeypatch.setattr(road_world.Linear, "state", {"name": "In Progress", "type": "started"})
    monkeypatch.setattr(road_world.Linear, "attachments", [{"url": "https://github.com/o/kipi-system/pull/7", "metadata": {"status": "open", "branch": road_world.BRANCH}}])
    world.run("linear-worker.sh")   # the two steps of kipi-dispatch.sh: the list, then the run on what it offers
    assert "offers a rework of PR #7" in world.said, world.said
    world.run("converge.sh", "--issue", "ASK-811")
    assert (world.armed, world.closed, world.count("builds")) == (True, True, 1), world.said


def test_a_refusal_posted_again_without_its_link_is_still_repaired(world):
    """PR 1934: the second reader, started twice, posted its recorded refusal again and that post links no comment."""
    world.work(second_says="refuse\n")
    for context, link in (("codex", "90"), ("reviewer", ""), ("codex", "")):   # its read, risk_demote, the second start
        subprocess.run([str(world.top / "bin/gh"), "api", "-X", "POST", f"repos/o/kipi-system/statuses/{world.head}", "-f", "state=failure",
                        "-f", f"context=kipi/{context}-approved", "-f", "description=REQUEST CHANGES",
                        *(["-f", f"target_url=https://github.com/o/kipi-system/pull/7#issuecomment-{link}"] if link else [])], env=world.env, check=True)
    assert (world.work(edit="two"), world.armed, world.closed, world.count("builds")) == (0, True, True, 2), world.said


def approved_with_a_lost_receipt(world):
    """Approved, its order open, and nothing left of the verify: the close asks it again."""
    world.work(seal_says="75")
    shutil.rmtree(world.state / "road")


def test_a_lost_receipt_with_a_good_check_closes_without_a_build(world):
    approved_with_a_lost_receipt(world)
    assert (world.work(), world.armed, world.closed, world.count("builds")) == (0, True, True, 1), world.said


def test_a_failed_order_check_at_an_approved_head_is_built_again_and_merges(world):
    """The refusal of verify was lost under seal's "run verify first": no build and no charge, every hour again."""
    approved_with_a_lost_receipt(world)
    assert (world.work(check_red="", edit="two"), world.armed, world.count("builds")) == (1, False, 2), world.said
    assert (world.work(check_red=None), world.armed, world.closed, world.count("builds")) == (1, True, True, 2), world.said


@pytest.mark.parametrize("reviewer_exit, charged", [(0, 1), (9, 0)])
def test_the_build_for_a_refused_close_is_charged_when_nobody_reads_it(world, reviewer_exit, charged):
    """At the review cap the new head gets no read, so the close is not asked again in that run. Exit 9 is the machine's fault."""
    approved_with_a_lost_receipt(world)
    world.env["KIPI_PR_REVIEWER"] = f"{world.top}/bin/unread.sh"
    (world.top / "bin/unread.sh").write_text(f"#!/bin/bash\nexit {reviewer_exit}\n")
    (world.top / "bin/unread.sh").chmod(0o755)
    assert (world.work(check_red="", edit="two"), world.armed, world.count("builds")) == (charged, False, 2), world.said


def test_a_red_round_that_nobody_reads_keeps_its_own_reason(world):
    """Its prompt is built like the one for a refused close, and here the order did close."""
    world.work()
    state = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**state, "armed": False, "checks": {"verify": "fail"}, "red_head": world.head}))
    world.env["KIPI_PR_REVIEWER"] = str(world.top / "bin/true.sh")
    assert world.work(edit="two") == 1, world.said
    assert "a required check was red" in json.loads((world.state / "linear-worker-attempts.json").read_text())["ASK-811"]["why"], world.said


def test_an_order_check_that_keeps_failing_ends_at_the_attempts_cap(world):
    approved_with_a_lost_receipt(world)
    assert [world.work(check_red="", edit=str(n)) for n in range(4)] == [1, 2, 3, 3], world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, False, 4), world.said


@pytest.mark.parametrize("back", ["approve", "refuse"])
def test_an_approval_taken_back_without_a_verdict_waits_for_the_second_reader(world, back):
    """The first reader's text with APPROVE is still on the disk."""
    world.work(second_says="die\ndie\n")
    world.work()
    assert "is approved at its head" not in world.said and "verdict is 'APPROVE'" not in world.said, world.said
    assert (world.armed, world.closed, world.count("builds"), world.count("reads")) == (False, False, 1, 1), world.said
    assert "next actor ASK-811: cap-ladder" in world.said, world.said
    record = world.state / "pr-reviews/o_kipi-system__pr-7.verdict.json"   # cap-ladder.py restores it so for the extra read
    kept = {k: v for k, v in json.loads(record.read_text()).items() if k not in ("verdict_from", "demoted_at")}
    record.write_text(json.dumps({**kept, "verdict": "APPROVE"}))
    (world.top / "second-says").write_text(back + "\n")
    subprocess.run([str(world.top / "bin/pr-review-agent.sh"), world.head], env=world.env, check=True)
    world.work(edit="two")
    assert (world.armed, world.closed, world.count("builds")) == (True, True, 1 if back == "approve" else 2), world.said

"""The longer half of test_worker_last_verdict.py, so that two machines share it (ASK-8014)."""
import json
import subprocess

import pytest

import test_worker_last_verdict as first
from test_worker_last_verdict import approved_with_a_lost_receipt

# The size check picks a test by the names in its text, so the names of the other half stand here too: road_world,
# linear-worker.sh, converge.sh, kipi-dispatch.sh, kipi, gh.
world = first.world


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

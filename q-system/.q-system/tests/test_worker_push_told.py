"""The longer half of test_worker_push_refused.py, so that two machines share it (ASK-8014)."""
import json

import test_worker_push_refused as first
from test_worker_conflict_round import move_main
from test_worker_push_refused import ANSWERED, BAD, CSV, IN_TREE, refused_once, why

# The size check picks a test by the names in its text, so the names of the other half stand here too: road_world,
# size-push-door.py, prepush-workflow-guard.py, capability-gate.py, no-pr-reason-lib.sh, cap-ladder.py, pre-push, config.
world = first.world


def test_a_repair_round_is_told_and_merges_in_the_same_run(world):
    refused_once(world)
    assert (world.work(edit="two", answers=ANSWERED + CSV), world.count("builds"), world.armed) == (0, 3, True), world.said


def test_a_conflict_round_is_told(world):
    world.work()
    old = move_main(world)
    world.work(answers=IN_TREE + "echo solved built > tool.txt\n" + CSV, no_edit="")
    assert world.head != old and world.armed, world.said
    world.git("fetch", "-q", "origin")
    assert world.git("show", f"{world.head}:data.csv") == "a,b\n1,2"


def test_a_refused_red_round_is_charged_once(world):
    world.work()
    state = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**state, "armed": False, "checks": {"verify": "fail"}, "red_head": world.head}))
    assert world.work(edit="two", answers=IN_TREE + BAD) == 1 and "push refused by size-door" in why(world), world.said


def test_the_first_build_of_the_next_run_is_told(world):
    world.work(answers=IN_TREE + BAD)
    assert (world.work(answers=CSV), world.count("builds"), world.armed) == (1, 3, True), world.said
    assert "data.csv does not parse" in (world.top / "prompt-3").read_text()


def test_a_big_repair_cut_by_the_clock_keeps_its_pr(world):
    refused_once(world)
    world.env["KIPI_WORKER_TIMEOUT"] = "20"
    world.work(edit="two", answers=ANSWERED + 'seq 400 | sed "s/^/echo /" > big.sh; sleep 60\n')
    assert not json.loads((world.top / "gh.json").read_text()).get("closed") and world.count("drafts", "ASK-811") == 0, world.said


def test_the_first_fault_on_an_open_pr_is_free_and_a_lasting_one_is_counted(world):
    old = refused_once(world)
    assert (world.work(edit="two", answers=ANSWERED, no_push=""), world.work(), world.head, world.count("reads")) == (0, 1, old, 1), world.said
    assert (world.work(no_push=None), world.head != old, world.count("reads")) == (1, True, 2), world.said

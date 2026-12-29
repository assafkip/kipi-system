"""converge.sh brings an approved PR home and leaves it there on the runs after (ASK-3829)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402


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
    assert not world.count("pages", "NO prd-os receipt"), "the receipt stands on origin"
    read = json.loads((world.state / "pr-reviews/o_kipi-system__pr-7.verdict.json").read_text())
    after = world.git("diff", "--name-only", read["head_sha"], first).split()
    assert read["carried_head"] == first
    assert after == [".prd-os/receipts.jsonl"] if road == "report" else road_world.ORDER in after, "report closes nothing"
    assert world.git("worktree", "list").count("\n") == 0, "no tree is left behind"

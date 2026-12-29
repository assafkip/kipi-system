"""A seal that does not come through holds the arm, and the runs after it bring the PR home (ASK-3829)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        yield one


def test_a_machine_fault_holds_the_arm_and_costs_nothing(world):
    assert [world.work(seal_says="75"), world.work(seal_says="75"), world.work(seal_says="2 2"), world.work(seal_says="75")] == [0] * 4, world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, False, 1), world.said
    assert (world.work(), world.armed, world.closed, world.count("builds"), world.count("reads")) == (0, True, True, 1, 1), world.said


def test_a_push_that_fails_twice_is_tried_again(world):
    world.work(seal_says="75")
    assert [world.work(no_push=""), world.work()] == [0, 0], world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, False, 1), world.said
    assert (world.work(no_push=None), world.armed, world.closed, world.count("builds")) == (0, True, True, 1), world.said


def test_an_approval_that_does_not_carry_is_carried_by_a_later_run(world):
    """The head moved and the approval did not follow, as after a run that died between the two."""
    world.work(seal_says="75")
    assert [world.work(no_status=""), world.work(), world.work()] == [0] * 3, world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, True, 1), world.said
    assert (world.work(no_status=None), world.armed, world.count("builds"), world.count("reads")) == (0, True, 1, 1), world.said


def test_a_refused_seal_goes_to_a_build_and_is_charged_once(world):
    assert (world.work(seal_says="3"), world.armed) == (1, False), world.said
    assert (world.work(seal_says="3 75", edit="two"), world.armed, world.count("builds")) == (1, False, 2), world.said
    assert (world.work(), world.armed, world.closed, world.count("builds")) == (1, True, True, 2), world.said


def test_every_run_after_a_refusal_costs_one_attempt(world):
    assert [world.work(seal_says="3"), world.work(seal_says="3 3", no_edit=""), world.work(seal_says="3 3", crash="")] == [1, 2, 3], world.said
    assert not world.armed and not world.closed

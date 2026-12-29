#!/usr/bin/env python3
"""A project that has not started costs nothing, and starts with no other step (ASK-3829).

The founder, 2026-12-28: "The stuck tickets should be read to work when I start their
projects". Started = no .kipi-no-dispatch in the project's path or its dispatch copy.
Run: python3 -m pytest -q q-system/.q-system/scripts/test/test_ladder_project_pause.py
"""
import importlib.util
import json
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PAUSES = ["project/.kipi-no-dispatch", ".local/state/kipi/dispatch/r/.kipi-no-dispatch"]


def load(name):
    spec = importlib.util.spec_from_file_location(f"pause_{name}", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def world(tmp_path):
    """The real script on the fake GitHub, Linear and models of test_cap_ladder.py."""
    base = load("test_cap_ladder")
    env = load("test_cap_ladder_suffix_lane").suffix_world(base, str(tmp_path), [(10, "sana/ask-1")])
    (tmp_path / "project").mkdir()
    env["CAP_LADDER_TARGETS"] = json.dumps(
        [{"slug": "o/r", "project": "kipi-system", "path": str(tmp_path / "project")}])
    return base, env, tmp_path


def pause(tmp_path, where=PAUSES[0]):
    f = tmp_path / where
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("CHIEF FIRST\n")
    return f


def spent(base, env):
    """Every model call, ticket write, review start and change write of this world."""
    writes = [x for x in base.log(env, "gh")
              if x[:1] == ["pr"] and x[1] not in ("list", "view", "diff", "checks")]
    state = Path(env["CAP_LADDER_STATE"])
    rows = json.loads(state.read_text()) if state.exists() else {}
    rungs = [k for k, v in rows.items() if v.get("rung")]
    return writes + rungs + [x for name in ("fable", "sync", "reviewer") for x in base.log(env, name)]


@pytest.mark.parametrize("where", PAUSES, ids=["project-path", "dispatch-copy"])
def test_a_paused_project_spends_nothing_and_climbs_when_it_starts(world, where):
    base, env, tmp = world
    (tmp / "reviews/o_r__pr-10.verdict.json").write_text(json.dumps(
        {"usable": True, "usable_round": 3, "verdict": "REQUEST CHANGES"}))
    held = pause(tmp, where)
    for _ in range(2):
        out = base.ladder(env, "--apply")
        assert f"o/r#10: ready, waits for the project start: {held}" in out
        assert spent(base, env) == [] and "0 capped, 0 climbed" in out
    held.unlink()
    assert "ASK-1: rung 1 (rca) taken" in base.ladder(env, "--apply")


def test_a_capped_ticket_with_no_change_waits_too(world):
    base, env, tmp = world
    gh = tmp / "gh-world.json"
    gh.write_text(json.dumps({**json.loads(gh.read_text()), "o/r": []}))
    held = pause(tmp)
    assert f"ASK-1: ready, waits for the project start: {held}" in base.ladder(env, "--apply")
    assert spent(base, env) == []
    held.unlink()
    assert "ASK-1: rung 1 (rca) taken" in base.ladder(env, "--apply")


def test_a_run_for_one_ticket_waits_too(world):
    base, env, tmp = world
    held = pause(tmp)
    out = base.ladder(env, "--apply", "--issue", "ASK-1")
    assert f"ready, waits for the project start: {held}" in out and spent(base, env) == []


def test_a_title_in_a_paused_project_does_not_hold_another_projects_ticket(world):
    base, env, tmp = world
    pause(tmp, "paused/.kipi-no-dispatch")
    env["CAP_LADDER_TARGETS"] = json.dumps(json.loads(env["CAP_LADDER_TARGETS"]) + [
        {"slug": "o/p", "project": "other", "path": str(tmp / "paused")}])
    gh = tmp / "gh-world.json"
    pr = {"number": 77, "headRefName": "fix/thing", "headRefOid": "b" * 40, "title": "touch a thing (ASK-1)",
          "baseRefName": "main", "url": "u/77", "state": "OPEN"}
    gh.write_text(json.dumps({**json.loads(gh.read_text()), "o/r": [], "o/p": [pr]}))
    assert "ASK-1: rung 1 (rca) taken" in base.ladder(env, "--apply")


def test_a_held_ticket_does_not_re_enter_while_paused(world):
    base, env, tmp = world
    (tmp / "attempts.json").write_text("{}")
    state = Path(env["CAP_LADDER_STATE"])
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"ASK-1": {"held": True, "decision": {}, "snapshot": {"desc_hash": "old"}}}))
    held = pause(tmp)
    base.ladder(env, "--apply")
    assert spent(base, env) == []
    held.unlink()
    assert "ASK-1" in base.ladder(env, "--apply") and spent(base, env)


QUOTED = 'Founder 2026-12-28: "This work may run now although only Chief tickets were allowed"'


def release(tmp_path, text):
    f = tmp_path / ".config/kipi/focus-gate/focus.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def released(why=QUOTED, issue="ASK-1"):
    return json.dumps({"only": {"project": "chief", "released": {issue: why}}})


HAND = ("--apply", "--issue", "ASK-1")


@pytest.mark.parametrize("args, focus", [
    (("--apply",), released()),
    (HAND, released(issue="ASK-2")),
    (HAND, released("")),
    (HAND, released("he said it is fine")),
    (HAND, released(["Founder", '"yes"'])),
    (HAND, "{not json"),
    (HAND, "[]"),
    (HAND, '{"only": {"released": ["ASK-1"]}}'),
], ids=["scheduled-run", "other-ticket", "empty", "no-quote", "not-text", "unreadable", "not-an-object", "a-list"])
def test_a_paused_change_waits_without_a_hand_run_and_a_quoted_release(world, args, focus):
    base, env, tmp = world
    release(tmp, focus)
    held = pause(tmp)
    out = base.ladder(env, *args)
    assert f"o/r#10: ready, waits for the project start: {held}" in out and spent(base, env) == []


def test_a_hand_run_works_the_capped_change_of_a_released_ticket_and_no_other(world):
    base, env, tmp = world
    gh = tmp / "gh-world.json"
    was = json.loads(gh.read_text())
    other = {**was["o/r"][0], "number": 11, "headRefName": "sana/ask-2", "headRefOid": "c" * 40}
    named = {**other, "number": 12, "headRefName": "fix/thing", "title": "touch a thing (ASK-1)"}
    gh.write_text(json.dumps({**was, "o/r": [*was["o/r"], other, named]}))
    release(tmp, released())
    pause(tmp)
    dry = base.ladder(env, "--issue", "ASK-1")
    assert "ASK-1: next rung: rca" in dry and spent(base, env) == []
    out = base.ladder(env, *HAND)
    assert "ASK-1: rung 1 (rca) taken" in out and "o/r#10: released" in out
    assert "#11" not in out and "o/r#12: released" not in out

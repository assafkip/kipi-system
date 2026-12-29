#!/usr/bin/env python3
"""ASK-7790. Every keep has an end. Measured 2026-12-26: `git worktree lock`s of lanes that
had ended held 22 trees, 1.2 GB. Real git repos under tmp_path, a fixture for GitHub."""
import json
import os
import plistlib
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_worktree_reaper import LATER, _gh_serves, _rows, base_repos, env, git, mod, salv  # noqa: E402,F401

HOUR = 3600


def _tree(s, monkeypatch, ticket_closed=False, pr=None, on_main=False, dirty=False, locked=False):
    """A tree of ticket 4242, the state of its PR and of its ticket."""
    wt = s.make("ask-4242", merged=on_main)
    if pr:
        s.prs.write_text(json.dumps([{"number": 7, "state": pr, "headRefName": "ask-4242"}]))
        _gh_serves(s, git(wt, "rev-parse", "HEAD"))
    if dirty:
        (wt / "dirty.txt").write_text("not committed\n")
    if locked:
        git(s.primary, "worktree", "lock", str(wt))
    s.cfg["ticket_team"] = "ASK"
    monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: ticket_closed})
    return wt


def _gone(s, wt, now):
    return mod.run(s.cfg, apply=True, now=now)["removed"] == [os.path.realpath(wt)] and not wt.exists()


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("state", [
    {"ticket_closed": True, "on_main": True}, {"ticket_closed": True, "dirty": True},
    {"pr": "MERGED"}, {"pr": "MERGED", "dirty": True}, {"pr": "MERGED", "on_main": True}])
def test_a_finished_tree_goes_after_half_an_hour_locked_or_not(salv, monkeypatch, state, locked):
    wt = _tree(salv, monkeypatch, locked=locked, **state)
    salv.cfg.update(finished_idle_hours=0.5, min_idle_hours=6, salvage_idle_hours=6)
    now = time.time()
    assert not _gone(salv, wt, now + 0.4 * HOUR) and wt.exists()
    assert _gone(salv, wt, now + 0.6 * HOUR)


@pytest.mark.parametrize("dirty", [False, True])
def test_a_closed_pr_ends_a_lock(salv, monkeypatch, dirty):
    assert _gone(salv, _tree(salv, monkeypatch, pr="CLOSED", dirty=dirty, locked=True), LATER)


@pytest.mark.parametrize("age,goes", [(2 * 86400, True), (2 * HOUR, False)])
def test_a_lock_of_an_open_ticket_ends_after_a_day(salv, monkeypatch, age, goes):
    wt = _tree(salv, monkeypatch, locked=True)
    salv.cfg["lock_stale_days"] = 1
    old = time.time() - age
    os.utime(os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), "locked"), (old, old))
    assert _gone(salv, wt, time.time() + 13 * HOUR) == goes and wt.exists() != goes
    if goes:
        assert _rows(salv.dest)[-1]["tree"] == os.path.realpath(wt)


@pytest.mark.parametrize("state", [
    {"ticket_closed": True, "on_main": True}, {"pr": "MERGED", "dirty": True}, {}])
def test_a_live_lane_mark_holds_every_tree(salv, monkeypatch, state):
    wt = _tree(salv, monkeypatch, locked=True, **state)
    monkeypatch.setattr(mod, "lane_marker", lambda ident: "lane marker: x holds ASK-4242 until 2099-01-01T00:00:00Z")
    why = mod.run(salv.cfg, apply=True, now=LATER)["kept"][os.path.realpath(wt)]
    assert "lane marker: x holds" in why and wt.exists()


def test_a_tree_held_by_name_stays_until_its_date_or_a_decision(env):
    wt = env.make("done", merged=True)
    now = time.time()
    env.cfg["held_until"] = {str(wt): "the founder decides"}      # words hold on any day
    why = mod.run(env.cfg, apply=True, now=now + 400 * 86400)["kept"][os.path.realpath(wt)]
    assert "held by name until" in why and mod.keep_exit(why) is not None and wt.exists()
    env.cfg["held_until"] = {str(wt): time.strftime("%Y-%m-%d", time.localtime(now + 86400))}
    assert not _gone(env, wt, now) and wt.exists()
    assert _gone(env, wt, now + 86400)


def test_a_builders_temp_copy_has_an_end(env):
    box = env.tmp / "T" / "opencode" / "build-1.x" / "tree"
    box.mkdir(parents=True)
    (box / ".git").write_text(f"gitdir: {env.primary / '.git' / 'worktrees' / 'x'}\n")
    (env.primary / ".git" / "worktrees" / "x").mkdir(parents=True)
    why = mod.run(env.cfg, apply=True, now=LATER)["kept"][os.path.realpath(box)]
    assert why.startswith(mod.NOT_LISTED) and mod.keep_exit(why) and box.exists()


def test_the_shipped_config_and_schedule_keep_the_one_hour_promise():
    cfg = mod.load_config()
    with open(os.path.join(os.path.dirname(mod.__file__), "com.kipi.worktree-reaper.plist"), "rb") as fh:
        interval = plistlib.load(fh)["StartInterval"]
    assert cfg["finished_idle_hours"] * HOUR + interval <= HOUR
    assert mod.FULL_RUN_EVERY_S < interval and cfg["lock_stale_days"] <= 1


def test_the_shipped_config_no_longer_holds_the_five_trees_of_2026_12_26():
    # "the founder decides" kept them on every run after he had decided (2026-12-29).
    held = {os.path.basename(path) for path in mod.load_config()["held_until"]}
    assert not held & {"ask-3866-open", "ask-7562-kept-for-good", "ask-7562-log",
                       "ask-7790-lock", "ask-7854-large"}

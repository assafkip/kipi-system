#!/usr/bin/env python3
"""Measured 2026-12-26: hook leftovers held 10 trees, 1.3 GB; ended lanes'
locks held 22 more, 1.2 GB. Every case uses real git repos under tmp_path."""
import json, os, plistlib, subprocess, sys, tarfile, time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_worktree_reaper import (LATER, _files, _gh_serves, _rows, base_repos, env, git, mod, salv)  # noqa: E402,F401


def test_the_leftovers_of_our_own_hooks_are_saved_and_the_tree_goes(salv):
    wt = salv.make("done", merged=True)
    gd = git(wt, "rev-parse", "--absolute-git-dir")
    texts = {"kipi-auto-commit.log": "commit\n", "kipi-notes-seen.json": "{}\n",
             "CLAUDE_BASE": "abc\n", "verify-scratch/result.txt": "verified\n"}
    for name, text in texts.items():
        path = os.path.join(gd, name); os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh: fh.write(text)
    out = mod.run(salv.cfg, apply=True, now=LATER); row = _rows(salv.dest)[-1]
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()
    assert _files({**row, "files_tar": row["git_tar"]}) == texts


def test_a_merge_left_half_done_waits_a_day_then_goes_with_everything(salv):
    wt = salv.make("ours", merged=True)
    git(wt, "checkout", "-qb", "theirs", "HEAD~1")
    (wt / "a.txt").write_text("theirs\n"); git(wt, "commit", "-qam", "theirs")
    theirs = git(wt, "rev-parse", "HEAD"); git(wt, "checkout", "-q", "ours")
    (wt / "a.txt").write_text("ours\n"); git(wt, "commit", "-qam", "ours")
    git(wt, "push", "-q", "origin", "HEAD:main"); salv.cfg.update(min_idle_hours=0.5, salvage_idle_hours=0.5)
    assert subprocess.run(["git", "-C", str(wt), "merge", "theirs"], capture_output=True).returncode
    git(wt, "branch", "-qD", "theirs")     # now only this tree's MERGE_HEAD names that side
    now = time.time()
    why = mod.run(salv.cfg, apply=True, now=now + 3 * 3600)["kept"][os.path.realpath(wt)]
    assert mod.UNFINISHED in why and mod.keep_exit(why) is not None and wt.exists()
    out = mod.run(salv.cfg, apply=True, now=now + 25 * 3600); row = _rows(salv.dest)[-1]
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()
    with tarfile.open(row["git_tar"]) as tar:
        assert {"MERGE_HEAD", "index"} <= set(tar.getnames())
    assert "<<<<<<<" in _files(row)["a.txt"]
    assert subprocess.run(["git", "-C", str(salv.primary), "merge-base", "--is-ancestor",
                           theirs, row["ref"]]).returncode == 0


@pytest.mark.parametrize("end", ["closed", "merged"])
def test_a_lock_ends_with_its_ticket_or_its_merge(salv, monkeypatch, end):
    wt = salv.make("ask-4242", merged=end == "closed"); git(salv.primary, "worktree", "lock", str(wt))
    salv.cfg["lock_stale_days"] = 14
    if end == "closed":
        salv.cfg["ticket_team"] = "ASK"; monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    else:
        salv.prs.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "ask-4242"}]))
        _gh_serves(salv, git(wt, "rev-parse", "HEAD"))
    assert mod.run(salv.cfg, apply=True, now=LATER)["removed"] == [os.path.realpath(wt)] and not wt.exists()


@pytest.mark.parametrize("locked", [True, False])
def test_a_live_lane_mark_holds_a_tree_on_main_of_a_closed_ticket(salv, monkeypatch, locked):
    wt = salv.make("ask-4242", merged=True)
    if locked:
        git(salv.primary, "worktree", "lock", str(wt))
    salv.cfg["ticket_team"] = "ASK"; monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    monkeypatch.setattr(mod, "lane_marker", lambda ident: "lane marker: x holds ASK-4242 until 2099-01-01T00:00:00Z")
    why = mod.run(salv.cfg, apply=True, now=LATER)["kept"][os.path.realpath(wt)]
    assert "lane marker: x holds" in why and wt.exists()
    assert ("locked by git worktree lock" in why) == locked


@pytest.mark.parametrize("age,goes", [(2 * 86400, True), (2 * 3600, False)])
def test_a_lock_of_an_open_ticket_ends_after_a_day(salv, monkeypatch, age, goes):
    wt = salv.make("ask-4242"); git(salv.primary, "worktree", "lock", str(wt))
    salv.cfg.update(ticket_team="ASK", lock_stale_days=1)
    monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: False})
    lock = os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), "locked"); old = time.time() - age
    os.utime(lock, (old, old))
    out = mod.run(salv.cfg, apply=True, now=time.time() + 13 * 3600)
    assert (os.path.realpath(wt) in out["removed"]) == goes and wt.exists() != goes
    if goes: assert _rows(salv.dest)[-1]["tree"] == os.path.realpath(wt)


def test_a_tree_held_by_name_stays_until_its_date(env):
    wt = env.make("done", merged=True); now = time.time()
    date = time.strftime("%Y-%m-%d", time.localtime(now + 86400)); env.cfg["held_until"] = {str(wt): date}
    why = mod.run(env.cfg, apply=True, now=now)["kept"][os.path.realpath(wt)]
    assert "held by name until" in why and mod.keep_exit(why) is not None and wt.exists()
    env.cfg["held_until"] = {str(wt): "the founder decides"}      # words hold on any day
    assert mod.run(env.cfg, apply=True, now=now + 400 * 86400)["removed"] == [] and wt.exists()
    env.cfg["held_until"] = {str(wt): date}
    assert mod.run(env.cfg, apply=True, now=now + 86400)["removed"] == [os.path.realpath(wt)]


@pytest.mark.parametrize("end", ["closed", "merged"])
def test_a_closed_ticket_or_a_merged_pr_goes_after_half_an_hour(env, monkeypatch, end):
    wt = env.make("ask-4242", merged=end == "closed")
    env.cfg.update(finished_idle_hours=0.5, min_idle_hours=6, salvage_idle_hours=6)
    if end == "closed":
        env.cfg["ticket_team"] = "ASK"; monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    else:
        env.prs.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "ask-4242"}]))
        _gh_serves(env, git(wt, "rev-parse", "HEAD"))
    now = time.time()
    assert mod.TOUCHED in mod.run(env.cfg, apply=True, now=now + 0.4 * 3600)["kept"][os.path.realpath(wt)]
    assert mod.run(env.cfg, apply=True, now=now + 0.6 * 3600)["removed"] == [os.path.realpath(wt)]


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
    assert cfg["finished_idle_hours"] * 3600 + interval <= 3600
    assert mod.FULL_RUN_EVERY_S < interval and cfg["lock_stale_days"] <= 1

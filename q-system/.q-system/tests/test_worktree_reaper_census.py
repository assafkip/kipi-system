#!/usr/bin/env python3
"""The reaper sees every tree git lists, whatever it is called (ASK-7790, C15).

SCAR, 2026-12-22: `roots` was a list of 23 name patterns, extended five times. That
day git listed 97 linked trees in the fleet's repos and the patterns matched 26.
The other 71 had no line in any log. Candidates now come from `git worktree list`
plus the folders git has lost, and what must never be removed is a written list.
RCA: q-system/output/rca/rca-cleanup-misses-trees-2026-12-22.md.

Every case builds real git repos under tmp_path. No live tree is read.
"""
import json
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_worktree_reaper import LATER, SLUG_URL, env, git, mod, salv  # noqa: E402,F401


def real(p):
    return os.path.realpath(p)


def cut(env, path, *args):
    path.parent.mkdir(parents=True, exist_ok=True)
    git(env.primary, "worktree", "add", "-q", *args, str(path), "origin/main")
    return path


# ---- what is seen ----

@pytest.mark.parametrize("where", [
    "kipi-road03", "ks-6093-logs", "wt-ask7790-temp", "consulting-land7814",
    "a-name-nobody-has-used-yet", "deep/er/than/any/pattern/tree",
])
def test_a_tree_is_seen_whatever_it_is_called(env, where):
    wt = cut(env, env.tmp / where, "-b", where.replace("/", "-"))
    assert real(wt) in mod.candidates(env.cfg)


def test_a_tree_outside_every_home_is_seen_through_its_repo(env, tmp_path_factory):
    wt = cut(env, tmp_path_factory.mktemp("elsewhere") / "t", "-b", "t")
    assert real(wt) in mod.candidates(env.cfg)


def test_a_scratch_repo_outside_repo_homes_is_not_the_reapers(env, tmp_path):
    # A test fixture's own repo and trees under /private/tmp belong to a running
    # test. Seeing them would remove a tree "already on main" in mid-test.
    env.cfg["repo_homes"] = [str(tmp_path / "projects")]
    env.make("fixture-tree", merged=True)
    assert mod.candidates(env.cfg) == []


def test_a_primary_checkout_is_never_a_candidate(env):
    # git lists the primary first. It is somebody's repo, clean and on main.
    wt = cut(env, env.tmp / "lane", "-b", "lane")
    assert mod.candidates(env.cfg) == [real(wt)]
    assert os.path.isdir(env.primary / ".git"), "control: there is a primary to leave out"


def test_a_submodule_is_not_a_tree(env):
    sub = env.primary / "vendored"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/vendored\n")
    assert real(sub) not in mod.candidates(env.cfg)


def _lose(env, name):
    """A tree whose record under .git/worktrees is gone: git no longer lists it."""
    wt = env.make(name)
    admin = git(wt, "rev-parse", "--absolute-git-dir")
    os.rename(admin, str(env.tmp / f"moved-{name}"))
    return wt


def test_a_folder_git_has_lost_is_seen(env):
    wt = _lose(env, "lost")
    assert str(wt) not in git(env.primary, "worktree", "list")
    assert real(wt) in mod.candidates(env.cfg)


def test_a_lost_folder_of_a_repo_outside_repo_homes_is_left_alone(env, tmp_path):
    wt = _lose(env, "lost")
    env.cfg["repo_homes"] = [str(tmp_path / "projects")]
    assert real(wt) not in mod.candidates(env.cfg)


def test_a_repo_that_cannot_be_read_is_reported_never_silent(env, capsys):
    bad = env.tmp / "broken"
    (bad / ".git").mkdir(parents=True)
    mod.run(env.cfg, apply=False, now=LATER)
    out = capsys.readouterr().out
    assert f"repo not read: {real(bad)}" in out and "unread_repos=1" in out


def test_a_repo_home_that_cannot_be_read_is_reported_never_silent(env, capsys):
    # Under launchd a folder can refuse a read. Zero trees must not look like a
    # clean disk: "nothing to see" was how 71 trees went unreported.
    shut = env.tmp / "shut"
    shut.mkdir()
    env.cfg["repo_homes"] = [str(shut), str(env.tmp / "no-such-home")]
    shut.chmod(0)
    try:
        out = mod.run(env.cfg, apply=False, now=LATER)
    finally:
        shut.chmod(0o755)
    assert out["unread"] == sorted([real(shut), real(env.tmp / "no-such-home")])
    assert "unread_repos=2" in capsys.readouterr().out


@pytest.mark.parametrize("home", ["repo_homes", "lost_homes"])
def test_a_folder_the_walk_cannot_open_is_reported_never_silent(env, home):
    # PR 1503 review, both rounds: only the home itself was checked, then only one of
    # the two walks. A shut folder hid what was inside and the run read as complete.
    shut = env.tmp / "group" / "shut"
    shut.mkdir(parents=True)
    shut.chmod(0)
    try:
        unread = []
        mod.candidates({**env.cfg, "repo_homes": [], "lost_homes": [], home: [str(env.tmp)]}, unread)
    finally:
        shut.chmod(0o755)
    assert unread == [real(shut)]


def test_another_users_shut_folder_is_not_a_failed_read(env, monkeypatch):
    # /private/tmp always has some. Counting them would turn every run red for good.
    shut = env.tmp / "group" / "shut"
    shut.mkdir(parents=True)
    shut.chmod(0)
    monkeypatch.setattr(mod.os, "getuid", lambda: os.lstat(shut).st_uid + 1)
    try:
        unread = []
        mod.candidates(env.cfg, unread)
    finally:
        shut.chmod(0o755)
    assert unread == []


@pytest.mark.parametrize("unread,code", [(["/x/repo"], 1), ([], 0)])
def test_a_run_that_could_not_read_every_repo_does_not_exit_0(env, monkeypatch, unread, code):
    monkeypatch.setattr(mod, "refresh_deployed_copies", lambda apply: 0)
    monkeypatch.setattr(mod, "reap_hogs", lambda apply: 0)
    monkeypatch.setattr(mod, "prune_plugin_rows", lambda apply: 0)
    monkeypatch.setattr(mod, "load_config", lambda *a: env.cfg)
    monkeypatch.setattr(mod, "run", lambda *a, **k: {
        "failed": [], "planned": 0, "removed": [], "unread": unread})
    assert mod.main([]) == code


def test_every_tree_git_lists_gets_a_line(env, capsys):
    done = env.make("done", merged=True)
    wip = env.make("wip")
    pin = cut(env, env.tmp / "jobs" / "a", "--detach")
    vanished = env.make("vanished")
    os.rename(vanished, env.tmp / "elsewhere-now")
    os.unlink(env.tmp / "elsewhere-now" / ".git")
    env.cfg["pinned"] = [str(env.tmp / "jobs" / "*")]
    mod.run(env.cfg, apply=False, now=LATER)
    lines = capsys.readouterr().out.splitlines()
    for wt, label in ((done, "removed"), (wip, "kept"), (pin, "pinned"), (vanished, "gone")):
        assert any(x.startswith(f"{label}: {real(wt)} (") for x in lines), (label, lines)
    assert any("pinned=1" in x and "unread_repos=0" in x for x in lines)


# ---- what must never be removed ----

def test_a_pinned_checkout_on_main_survives_an_apply(env):
    pin = cut(env, env.tmp / "jobs" / "com.kipi.x" / "repo", "--detach")
    env.cfg["pinned"] = [str(env.tmp / "jobs" / "*")]
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert pin.exists() and real(pin) in out["pinned"] and out["removed"] == []


def test_a_checkout_a_launchd_plist_names_is_pinned_without_a_pattern(env):
    pin = cut(env, env.tmp / "new-runner", "--detach")
    longer = cut(env, env.tmp / "new-runner-2", "--detach")
    shorter = cut(env, env.tmp / "new-run", "--detach")   # its path is inside the plist's text
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    (la / "com.kipi.new.plist").write_text(f"<string>{pin}/run.sh</string>\n")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert pin.exists() and real(pin) in out["pinned"]
    assert sorted(out["removed"]) == sorted([real(longer), real(shorter)])


@pytest.mark.parametrize("home", ["$HOME", "${HOME}", "~"])
def test_a_plist_that_names_its_checkout_from_home_pins_it(env, monkeypatch, home):
    monkeypatch.setenv("HOME", real(env.tmp))
    pin = cut(env, env.tmp / "new-runner", "--detach")
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    (la / "com.kipi.new.plist").write_text(f"<string>cd {home}/new-runner; ./run.sh</string>\n")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert pin.exists() and real(pin) in out["pinned"]


def test_a_plist_that_cannot_be_read_removes_nothing(env):
    wt = env.make("done", merged=True)
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    (la / "com.kipi.x.plist").mkdir()   # a read of it raises OSError
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert wt.exists() and out["removed"] == []
    assert out["kept"][real(wt)] == mod.PLISTS_UNREAD


def test_a_lane_cut_minutes_ago_with_no_commit_is_kept(env):
    # A new lane sits exactly at origin/main, so it reads "already on main". The
    # job now sees lanes from their first second, so the first run would take it.
    wt = cut(env, env.tmp / "lane", "-b", "lane")
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now)
    assert wt.exists() and out["kept"][real(wt)] == mod.JUST_CUT
    out = mod.run(env.cfg, apply=True, now=now + 7 * 3600)
    assert out["removed"] == [real(wt)]


def test_a_just_cut_lane_of_a_closed_ticket_is_kept_too(salv, monkeypatch):
    wt = cut(salv, salv.tmp / "wt" / "ask-4242", "-b", "sana/ask-4242")
    salv.cfg["ticket_team"] = "ASK"
    monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    out = mod.run(salv.cfg, apply=True, now=time.time())
    assert wt.exists() and out["kept"][real(wt)] == mod.JUST_CUT


# ---- the shape that failed five times must not come back ----

def test_the_shipped_config_has_no_name_patterns_for_agent_trees():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "worktree-reaper.json")
    cfg = json.load(open(path))
    assert not [k for k in cfg if "roots" in k]
    assert "roots" not in mod.DEFAULTS
    # A home is a place to look, never a pattern for a tree's own name.
    assert cfg["repo_homes"] == ["~/projects"]
    assert all("*" not in os.path.basename(h) for h in cfg["lost_homes"])

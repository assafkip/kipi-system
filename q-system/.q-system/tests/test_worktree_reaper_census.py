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
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_worktree_reaper import (  # noqa: E402,F401
    LATER, _gh_commit_api, _gh_serves, _pr, _review_tree, _rows, base_repos, env, git, mod, salv)


def real(p):
    return os.path.realpath(p)


def cut(env, path, *args):
    path.parent.mkdir(parents=True, exist_ok=True)
    git(env.primary, "worktree", "add", "-q", *args, str(path), "origin/main")
    return path


def _main(env, monkeypatch):
    """The exit code of one --apply run, with everything outside the reap stubbed."""
    for name in ("reap_hogs", "prune_plugin_rows", "refresh_deployed_copies"):
        monkeypatch.setattr(mod, name, lambda apply: 0)
    monkeypatch.setattr(mod.time, "time", lambda: LATER)
    cfg = env.tmp / "cfg.json"
    cfg.write_text(json.dumps(env.cfg))
    return mod.main(["--apply", "--config", str(cfg)])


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


@pytest.mark.parametrize("shape", ["folder", "empty", "broken"])
def test_a_plist_that_cannot_be_read_removes_nothing_and_the_run_is_red(env, monkeypatch, capsys, shape):
    wt = env.make("done", merged=True)
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    bad = la / "com.kipi.x.plist"
    if shape == "folder":
        bad.mkdir()   # a read of it raises OSError
    else:
        bad.write_bytes(b"" if shape == "empty" else b"bplist00 broken")
    assert _main(env, monkeypatch) == 1
    said = capsys.readouterr().out
    assert wt.exists() and f"kept: {real(wt)} ({mod.PLISTS_UNREAD})" in said
    assert f"plist not read, so nothing is removed: {real(bad)}" in said and "unread_plists=1" in said


def test_a_run_that_cannot_list_open_folders_is_red(env, monkeypatch):
    wt = env.make("done", merged=True)
    monkeypatch.setattr(mod, "held_dirs", lambda: None)
    assert _main(env, monkeypatch) == 1 and wt.exists()


def test_a_run_with_nothing_to_do_is_green(env, monkeypatch):
    assert _main(env, monkeypatch) == 0


def test_two_reapers_never_save_one_tree_at_once(salv):
    """launchd and kipi-dispatch.sh both run this. They share one archive name."""
    wt = salv.make("done", merged=True)
    (wt / "only.txt").write_text("x")
    fd = mod._sole(git(wt, "rev-parse", "--absolute-git-dir"))
    out = _run(salv)
    assert wt.exists() and mod.OTHER_RUN in out["kept"][real(wt)] and _tars(salv.dest) == []
    os.close(fd)
    assert _run(salv)["removed"] == [real(wt)], "control: the other run is over"


def test_a_lane_cut_minutes_ago_with_no_commit_is_kept(env):
    # A new lane sits exactly at origin/main, so it reads "already on main". The
    # job now sees lanes from their first second, so the first run would take it.
    wt = cut(env, env.tmp / "lane", "-b", "lane")
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now)
    assert wt.exists() and mod.JUST_CUT in out["kept"][real(wt)]
    out = mod.run(env.cfg, apply=True, now=now + 7 * 3600)
    assert out["removed"] == [real(wt)]


def test_a_just_cut_lane_of_a_closed_ticket_is_kept_too(salv, monkeypatch):
    wt = cut(salv, salv.tmp / "wt" / "ask-4242", "-b", "sana/ask-4242")
    salv.cfg["ticket_team"] = "ASK"
    monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    out = mod.run(salv.cfg, apply=True, now=time.time())
    assert wt.exists() and mod.JUST_CUT in out["kept"][real(wt)]


# ---- the shape that failed five times must not come back ----

def test_the_shipped_config_has_no_name_patterns_for_agent_trees():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "worktree-reaper.json")
    cfg = json.load(open(path))
    assert not [k for k in cfg if "roots" in k]
    assert "roots" not in mod.DEFAULTS
    # A home is a place to look, never a pattern for a tree's own name.
    assert cfg["repo_homes"] == ["~/projects"]
    assert all("*" not in os.path.basename(h) for h in cfg["lost_homes"])


# ---- PR 1503, the review with tools: what a second look at the reaper found ----

def _run(env, now=LATER):
    return mod.run(env.cfg, apply=True, now=now)


def _ignore(env, *lines):
    (env.primary / ".git" / "info" / "exclude").write_text("\n".join(lines) + "\n")


def _tars(folder):
    return sorted(folder.glob("tree__*.tar.gz"))


def _gh_has_no_commit(env):
    _gh_serves(env)


@pytest.mark.parametrize("dirty", [False, True])
def test_a_file_git_ignores_is_saved_and_reads_back_before_the_tree_goes(salv, tmp_path_factory, dirty):
    # kipi-road-prd, 2026-12-22: the only copy of a PRD's findings was in an ignored
    # folder, so git status said nothing and the bundle did not hold it.
    _ignore(salv, "findings/")
    wt = salv.make("done", merged=True)
    (wt / "findings").mkdir()
    (wt / "findings" / "prd.jsonl").write_text("only copy\n")
    if dirty:
        (wt / "notes.md").write_text("unsaved\n")
    out = _run(salv)
    assert out["removed"] == [real(wt)] and not wt.exists()
    tar, = _tars(salv.dest)
    back = tmp_path_factory.mktemp("back")
    subprocess.run(["tar", "-xzf", str(tar), "-C", str(back)], check=True)
    assert (back / "findings" / "prd.jsonl").read_text() == "only copy\n"
    row = json.loads((salv.dest / mod.SALVAGE_LOG).read_text().splitlines()[-1])
    assert row["files_tar"] == str(tar) and row["removed"] is True


def test_an_ignored_file_the_main_checkout_holds_is_not_saved_twice(salv):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    for at in (salv.primary, wt):
        (at / "same.local").write_text("same bytes\n")
    out = _run(salv)
    assert out["removed"] == [real(wt)] and _tars(salv.dest) == []


def test_an_ignored_file_that_differs_from_the_main_checkouts_is_saved(salv):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (salv.primary / "one.local").write_text("AAAA\n")
    (wt / "one.local").write_text("BBBB\n")   # same name, same size, other bytes
    assert _run(salv)["removed"] == [real(wt)] and len(_tars(salv.dest)) == 1


def test_an_ignored_file_with_nowhere_to_be_saved_keeps_the_tree(env):
    _ignore(env, "*.local")
    wt = env.make("done", merged=True)
    (wt / "one.local").write_text("only copy\n")
    out = _run(env)
    assert wt.exists() and mod.NOWHERE in out["kept"][real(wt)]


def test_a_tar_that_does_not_read_back_keeps_the_tree(salv, monkeypatch):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (wt / "one.local").write_text("only copy\n")
    true_add = tarfile.TarFile.add

    def short(self, name, arcname=None, **k):
        info = self.gettarinfo(name, arcname)
        info.size = 0
        self.addfile(info)
    monkeypatch.setattr(tarfile.TarFile, "add", short)
    out = _run(salv)
    assert wt.exists() and "does not read back" in out["kept"][real(wt)] and _tars(salv.dest) == []
    monkeypatch.setattr(tarfile.TarFile, "add", true_add)
    assert _run(salv)["removed"] == [real(wt)], "control: an honest tar lets the tree go"


@pytest.mark.parametrize("dirty", [False, True])
def test_an_ignored_file_written_during_the_save_keeps_the_tree(salv, monkeypatch, dirty):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (wt / "one.local").write_text("first\n")
    if dirty:
        (wt / "notes.md").write_text("unsaved\n")
    true_save = mod._save_files

    def then_write(*a):
        tar = true_save(*a)
        (wt / "one.local").write_text("written after the tar\n")
        return tar
    monkeypatch.setattr(mod, "_save_files", then_write)
    out = _run(salv)
    assert wt.exists() and "changed during salvage" in out["kept"][real(wt)]


def test_a_secret_no_other_checkout_has_keeps_the_tree_and_is_never_copied(salv):
    _ignore(salv, ".env", ".env.example")
    wt = salv.make("done", merged=True)
    (wt / ".env.example").write_text("KEY=\n")
    (wt / ".env").write_text("KEY=fixture\n")
    out = _run(salv)
    assert wt.exists() and "secret file" in out["kept"][real(wt)] and _tars(salv.dest) == []
    (salv.primary / ".env").write_text("KEY=fixture\n")
    assert _run(salv)["removed"] == [real(wt)], "control: the main checkout holds the same one"


def test_an_edit_git_was_told_not_to_look_at_is_saved(salv):
    wt = salv.make("done", merged=True)
    git(wt, "update-index", "--assume-unchanged", "a.txt")
    (wt / "a.txt").write_text("hidden edit\n")
    assert git(wt, "status", "--porcelain") == "", "control: git status is silent"
    assert _run(salv)["removed"] == [real(wt)] and len(_tars(salv.dest)) == 1


def test_untracked_files_a_repo_hides_from_status_still_keep_the_tree(env):
    git(env.primary, "config", "status.showUntrackedFiles", "no")
    wt = env.make("done", merged=True)
    (wt / "notes.md").write_text("unsaved\n")
    out = _run(env)
    assert wt.exists() and out["kept"][real(wt)] == mod.DIRTY


def test_run_litter_goes_into_the_tar_too(salv):
    wt = salv.make("done", merged=True)
    (wt / ".sana-needs-scope").write_text("state\n")
    salv.cfg["litter_paths"] = [".sana-needs-scope"]
    assert _run(salv)["removed"] == [real(wt)] and len(_tars(salv.dest)) == 1


@pytest.mark.parametrize("ignored", [True, False])
def test_a_tree_that_holds_another_linked_tree_waits_for_it(salv, ignored):
    # The inner tree has work of its own. An ignored .claude/worktrees hid it from
    # the outer tree's status, and removing the outer one took both.
    if ignored:
        _ignore(salv, ".claude/")
    outer = salv.make("outer", merged=True)
    inner = cut(salv, outer / ".claude" / "worktrees" / "inner", "-b", "inner")
    (inner / "only.md").write_text("only copy\n")
    git(salv.primary, "worktree", "lock", str(inner))
    out = _run(salv)
    assert (inner / "only.md").exists() and mod.INNER_TREE in out["kept"][real(outer)]
    assert mod.keep_exit(out["kept"][real(outer)])


def test_a_clone_inside_an_ignored_folder_keeps_the_tree(salv):
    _ignore(salv, "scratch/")
    wt = salv.make("done", merged=True)
    (wt / "scratch").mkdir()
    _clone(salv, wt / "scratch" / "clone")
    out = _run(salv)
    assert wt.exists() and mod.INNER_REPO in out["kept"][real(wt)]


def test_commits_made_after_the_merge_are_bundled_before_the_tree_goes(salv):
    # A PR matched by branch name says merged. It says nothing about later commits.
    wt = salv.make("feat")
    salv.prs.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "feat",
                                     "headRefOid": "x"}]))
    _gh_has_no_commit(salv)
    head = git(wt, "rev-parse", "HEAD")
    out = _run(salv)
    row = json.loads((salv.dest / mod.SALVAGE_LOG).read_text().splitlines()[-1])
    assert out["removed"] == [real(wt)] and row["head"] == head and row["bundle"]
    assert head in subprocess.run(["git", "bundle", "list-heads", row["bundle"]],
                                  capture_output=True, text=True, check=True).stdout


def test_commits_on_no_remote_keep_the_tree_when_nothing_can_bundle_them(env):
    wt = env.make("feat")
    env.prs.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "feat",
                                    "headRefOid": "x"}]))
    _gh_has_no_commit(env)
    out = _run(env)
    assert wt.exists() and out["kept"][real(wt)] == mod.UNPUSHED


def test_a_staged_version_that_differs_from_the_disk_is_saved_too(salv):
    wt = salv.make("done", merged=True)
    (wt / "a.txt").write_text("staged\n")
    git(wt, "add", "a.txt")
    (wt / "a.txt").write_text("on disk\n")
    assert _run(salv)["removed"] == [real(wt)]
    row = json.loads((salv.dest / mod.SALVAGE_LOG).read_text().splitlines()[-1])
    assert git(salv.primary, "show", f"{row['ref']}:a.txt") == "staged" and row["bundle"]
    assert b"on disk" in _tar_bytes(salv.dest)


def test_a_half_removed_tree_never_answers_as_the_repo_around_it(salv, monkeypatch, capsys):
    _ignore(salv, ".claude/")
    wt = cut(salv, salv.primary / ".claude" / "worktrees" / "ask-4242", "-b", "x")
    (wt / "only.md").write_text("w\n")
    (wt / ".git").unlink()
    (salv.primary / "a.txt").write_text("a human's edit in the main checkout\n")
    salv.cfg["ticket_team"] = "ASK"
    monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    out = _run(salv)
    assert ".git file is gone" in out["kept"][real(wt)] and out["failed"] == []
    assert list(salv.dest.iterdir()) == [] and (wt / "only.md").exists()
    # linear-worker.sh reaches the save without a verdict, through --salvage-only.
    capsys.readouterr()
    assert mod.salvage_only(real(wt), salv.cfg) == 1
    assert ".git file is gone" in capsys.readouterr().out


def test_another_clone_where_git_lists_a_tree_is_left_alone(env):
    wt = env.make("x", merged=True)
    os.rename(wt, env.tmp / "moved-away")
    os.unlink(env.tmp / "moved-away" / ".git")
    subprocess.run(["git", "clone", "-q", str(env.tmp / "origin.git"), str(wt)], check=True)
    out = _run(env)
    assert "another repo's own checkout" in out["kept"][real(wt)] and out["failed"] == []


def test_a_copy_of_a_live_tree_is_kept_and_never_a_failed_remove(env):
    wt = env.make("live", merged=True)
    git(env.primary, "worktree", "lock", str(wt))
    copy = env.tmp / "backup" / "live"
    copy.parent.mkdir()
    subprocess.run(["cp", "-Rp", str(wt), str(copy)], check=True)
    out = _run(env)
    assert out["failed"] == [] and copy.exists() and wt.exists()
    assert real(wt) in out["kept"][real(copy)]


def test_each_copy_of_one_lost_tree_gets_a_row_and_they_share_a_tar(salv):
    wt = _lose(salv, "lost")
    (wt / "w").write_text("x")
    copy = salv.tmp / "b2" / "lost"
    copy.parent.mkdir()
    subprocess.run(["cp", "-Rp", str(wt), str(copy)], check=True)
    for _ in range(2):
        _run(salv)
    rows = [json.loads(line) for line in open(salv.cfg["orphan_manifest"])]
    assert sorted(r["tree"] for r in rows) == sorted([real(wt), real(copy)])
    assert len({r["tar"] for r in rows}) == 1


def test_a_repo_seven_folders_deep_is_walked_to(env):
    deep = env.tmp / "p" / "1" / "2" / "3" / "4" / "5" / "6" / "7"
    deep.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", str(env.tmp / "origin.git"), str(deep)], check=True)
    git(deep, "worktree", "add", "-q", "-b", "q", str(env.tmp / "zz"))
    env.cfg.update(repo_homes=[str(env.tmp / "p")], lost_homes=[])
    assert mod.candidates(env.cfg) == [real(env.tmp / "zz")]


def test_a_new_lane_that_fast_forwards_is_still_just_cut(env):
    wt = cut(env, env.tmp / "lane", "-b", "lane")
    env.make("other", merged=True)
    git(env.primary, "fetch", "-q")
    git(wt, "merge", "-q", "--ff-only", "origin/main")
    out = _run(env, now=time.time())
    assert mod.JUST_CUT in out["kept"][real(wt)]


@pytest.mark.parametrize("shape", ["binary", "amp", "quot", "symlink", "space"])
def test_every_way_a_plist_can_name_its_checkout_pins_it(env, shape):
    pin = cut(env, env.tmp / ("my runner" if shape == "space" else "runner"), "--detach")
    (env.tmp / "ln").symlink_to(pin)
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    body = {
        "binary": plistlib.dumps({"WorkingDirectory": str(pin)}, fmt=plistlib.FMT_BINARY),
        "amp": plistlib.dumps({"ProgramArguments": ["sh", "-c", f"cd {pin}&& ./run"]}),
        "quot": f"<string>cd &quot;{pin}&quot;; ./r</string>".encode(),
        "symlink": plistlib.dumps({"WorkingDirectory": str(env.tmp / "ln")}),
        "space": plistlib.dumps({"WorkingDirectory": str(pin)}),
    }[shape]
    (la / "x.plist").write_bytes(body)
    assert real(pin) in _run(env)["pinned"] and pin.exists()


# ---- PR 1505 round 3: ways a tree went and its work went with it ----
# RCA: q-system/output/rca/rca-ask7790-reaper-three-rounds-2026-12-22.md. The old check
# asked git one question per known hazard, and an empty answer read as "nothing is here".
# Each case asserts the safe outcome only: the tree stays, or its bytes are held elsewhere.

NEEDLE = "NEEDLE1505"


def _tar_bytes(folder):
    """Every file's bytes in every archive under folder."""
    out = b""
    for tar in sorted(folder.glob("*.tar.gz")):
        with tarfile.open(tar) as fh:
            for m in fh:
                if m.isfile():
                    out += fh.extractfile(m).read()
    return out


def _held(s, needle=NEEDLE):
    """needle is in an object a ref of the main repo reaches, or in an archive."""
    ids = git(s.primary, "rev-list", "--objects", "--no-object-names", "--all")
    blobs = subprocess.run(["git", "-C", str(s.primary), "cat-file", "--batch"], input=ids.encode(),
                           capture_output=True, check=True).stdout
    dest = getattr(s, "dest", None)
    return needle.encode() in blobs + (_tar_bytes(dest) if dest else b"")


def _clone(s, to):
    subprocess.run(["git", "clone", "-q", str(s.tmp / "origin.git"), str(to)], check=True)
    return to


def _to_main(wt, msg):
    git(wt, "add", ".")
    git(wt, "commit", "-qm", msg)
    git(wt, "push", "-q", "origin", "HEAD:main")


def _main_moves(s):
    git(s.primary, "checkout", "-q", "-b", "up", "origin/main")
    (s.primary / "a.txt").write_text("main side\n")
    git(s.primary, "commit", "-qam", "m")
    git(s.primary, "push", "-q", "origin", "up:main")


@pytest.mark.parametrize("kind", ["edit", "untracked", "side_branch", "submodule"])
def test_work_in_a_repo_recorded_as_a_gitlink_is_never_lost(salv, kind):
    wt = salv.make("done")
    if kind == "submodule":
        git(wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q",
            str(salv.tmp / "origin.git"), "vendored")
        c = wt / "vendored"
    else:
        c = _clone(salv, wt / "vendored")
    _to_main(wt, "link")
    if kind == "side_branch":
        git(c, "checkout", "-qb", "side")
        (c / "s.txt").write_text(NEEDLE + "\n")
        git(c, "add", ".")
        git(c, "commit", "-qm", "s")
        git(c, "checkout", "-q", "main")
        (wt / "notes.md").write_text("some other dirty file\n")
    else:
        (c / ("new.txt" if kind == "untracked" else "a.txt")).write_text(NEEDLE + "\n")
    _run(salv)
    assert wt.exists() or _held(salv)


def test_a_repo_made_inside_a_tracked_folder_is_never_lost(salv):
    wt = salv.make("done")
    (wt / "proj").mkdir()
    (wt / "proj" / "t.txt").write_text("tracked\n")
    _to_main(wt, "p")
    git(wt / "proj", "init", "-q", "-b", "main")
    git(wt / "proj", "add", ".")
    git(wt / "proj", "commit", "-qm", NEEDLE)
    assert git(wt, "status", "--porcelain") == "", "control: git status is silent"
    _run(salv)
    assert wt.exists() or _held(salv)


def test_a_failed_remove_never_deletes_the_saved_tar(salv, monkeypatch):
    # git deletes file by file and reports the failure at the end, so after a failed
    # remove the tar can be the only copy.
    _ignore(salv, "findings/")
    wt = salv.make("done", merged=True)
    (wt / "findings").mkdir()
    (wt / "findings" / "prd.jsonl").write_text(NEEDLE + "\n")
    monkeypatch.setattr(mod, "remove", lambda *a, **k: (False, "error: failed to delete"))
    out = _run(salv)
    assert out["failed"] == [real(wt)] and NEEDLE.encode() in _tar_bytes(salv.dest)


def test_the_autostash_of_a_stopped_rebase_keeps_the_tree(salv):
    wt = salv.make("lane")
    (wt / "a.txt").write_text("lane side\n")
    git(wt, "commit", "-qam", "c1")
    _main_moves(salv)
    (wt / "lane.txt").write_text(NEEDLE + " uncommitted\n")
    subprocess.run(["git", "-C", str(wt), "rebase", "--autostash", "origin/main"], capture_output=True)
    gd = git(wt, "rev-parse", "--absolute-git-dir")
    with open(gd + "/rebase-merge/autostash") as fh:
        assert NEEDLE in git(wt, "show", fh.read().strip() + ":lane.txt"), "control"
    _run(salv)
    assert wt.exists()


def test_a_commit_only_the_trees_reflog_names_keeps_it(env):
    wt = cut(env, env.tmp / "det", "--detach")
    (wt / "w.txt").write_text(NEEDLE)
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "w")
    git(wt, "checkout", "-q", "origin/main")
    _run(env)
    assert wt.exists() or _held(env)


def test_a_version_staged_beside_a_conflict_is_never_lost(salv):
    wt = salv.make("lane")
    (wt / "a.txt").write_text("lane side\n")
    git(wt, "commit", "-qam", "c1")
    _main_moves(salv)
    subprocess.run(["git", "-C", str(wt), "merge", "origin/main"], capture_output=True)
    (wt / "lane.txt").write_text(NEEDLE + " staged\n")
    git(wt, "add", "lane.txt")
    (wt / "lane.txt").write_text("disk\n")
    _run(salv)
    assert wt.exists() or _held(salv)


def _case_tree(env):
    """git records `lanes/w`, as typed. The folder on disk is `Lanes/w`."""
    (env.tmp / "Lanes").mkdir()
    if not (env.tmp / "lanes").exists():
        pytest.skip("this disk tells letter cases apart")
    cut(env, env.tmp / "lanes" / "w", "-b", "w")
    return env.tmp / "Lanes" / "w"


@pytest.mark.parametrize("by", ["process", "pattern", "plist"])
def test_a_path_typed_in_another_letter_case_is_the_same_folder(env, by):
    true = _case_tree(env)
    p = None
    if by == "process":
        p = subprocess.Popen(["sleep", "60"], cwd=str(true))
    elif by == "pattern":
        env.cfg["pinned"] = [str(env.tmp / "Lanes" / "*")]
    else:
        (env.tmp / "LaunchAgents").mkdir()
        (env.tmp / "LaunchAgents" / "x.plist").write_bytes(
            plistlib.dumps({"WorkingDirectory": str(true)}))
    try:
        _run(env)
        assert true.exists()
    finally:
        if p:
            p.kill()
            p.wait()


def test_a_tree_just_cut_at_a_merged_prs_head_is_kept(env):
    src = env.make("feat")
    git(src, "push", "-q", "origin", "feat")
    sha = git(src, "rev-parse", "HEAD")
    env.prs.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "feat",
                                    "headRefOid": sha}]))
    git(env.primary, "worktree", "lock", str(src))
    wt = env.tmp / "look"
    git(env.primary, "worktree", "add", "-q", "--detach", str(wt), sha)
    _run(env, now=time.time())
    assert wt.exists()


def test_a_lane_going_on_after_its_pr_merged_is_kept(env):
    wt = env.make("feat")
    git(wt, "push", "-q", "origin", "feat")
    env.prs.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "feat",
                                    "headRefOid": git(wt, "rev-parse", "HEAD")}]))
    (wt / "n.txt").write_text("follow up\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "after merge")
    git(wt, "push", "-q", "origin", "feat")
    _run(env, now=time.time())
    assert wt.exists()


def test_a_carriage_return_in_a_name_hides_no_file(salv):
    _ignore(salv, "keep/")
    wt = salv.make("done", merged=True)
    (wt / "keep").mkdir()
    (wt / "keep" / "page\rone.txt").write_text(NEEDLE + "\n")
    _run(salv)
    assert wt.exists() or _held(salv)


@pytest.mark.parametrize("where", [".", "clone", "lost"])
def test_a_secret_anywhere_keeps_the_tree_and_is_never_archived(salv, where):
    wt = _lose(salv, "done") if where == "lost" else salv.make("done", merged=True)
    at = _clone(salv, wt / "clone") if where == "clone" else wt
    (at / "server.key").write_text(NEEDLE + "\n")
    out = _run(salv)
    assert wt.exists() and not _held(salv)
    assert mod.JANITOR_EXIT not in out["kept"][real(wt)]


def test_a_lost_tree_that_holds_a_live_tree_is_not_handed_to_the_janitor(salv):
    wt = _lose(salv, "lost")
    inner = cut(salv, wt / "inner", "-b", "inner")
    git(salv.primary, "worktree", "lock", str(inner))
    out = _run(salv)
    assert mod.JANITOR_EXIT not in out["kept"][real(wt)]


def _stub_the_rest(monkeypatch):
    for name in ("reap_hogs", "prune_plugin_rows", "refresh_deployed_copies"):
        monkeypatch.setattr(mod, name, lambda apply: 0)


def test_a_run_with_a_broken_config_is_red(env, monkeypatch):
    _stub_the_rest(monkeypatch)
    cfg = env.tmp / "cfg.json"
    cfg.write_text('{"repo_homes": ["x"],,}')
    assert mod.main(["--config", str(cfg)]) == 1


@pytest.mark.parametrize("down", ["all of it", "commit lookups only"])
def test_a_run_github_answered_nothing_is_red(env, monkeypatch, down):
    env.make("a")
    if down == "all of it":
        (env.tmp / "bin" / "gh").write_text("#!/bin/sh\nexit 1\n")
    else:
        _gh_commit_api(env, "exit 1")
    assert _main(env, monkeypatch) == 1


def test_a_run_with_nowhere_to_save_is_red(salv, monkeypatch):
    (salv.make("a") / "x.md").write_text("w\n")
    salv.cfg["salvage_dir"] = str(salv.tmp / "not-mounted")
    assert _main(salv, monkeypatch) == 1


def test_bytes_a_clean_filter_drops_are_never_lost(salv):
    wt = salv.make("done")
    git(salv.primary, "config", "filter.strip.clean", "grep -v OUTPUT")
    (wt / ".gitattributes").write_text("*.nb filter=strip\n")
    (wt / "n.nb").write_text("code\n")
    _to_main(wt, "nb")
    (wt / "n.nb").write_text("code\nOUTPUT " + NEEDLE + "\n")
    _run(salv)
    assert wt.exists() or _held(salv)


def test_a_file_held_open_from_elsewhere_keeps_the_tree(salv):
    _ignore(salv, "logs/")
    wt = salv.make("done", merged=True)
    (wt / "logs").mkdir()
    with open(wt / "logs" / "run.log", "w") as fh:
        p = subprocess.Popen(["sleep", "60"], cwd="/", stdout=fh)
    try:
        _run(salv)
        assert wt.exists()
    finally:
        p.kill()
        p.wait()


@pytest.mark.parametrize("where", ["ignored", "nested", "shown"])
def test_a_write_to_any_file_resets_the_idle_clock(salv, where):
    _ignore(salv, "findings/")
    wt = salv.make("lane")
    f = wt / "d.md"
    f.write_text("w\n")
    if where == "ignored":
        (wt / "findings").mkdir()
        f = wt / "findings" / "f"
        f.write_text("x")
    elif where == "nested":
        f = _clone(salv, wt / "clone") / "a.txt"
    os.utime(f, (LATER - 60, LATER - 60))
    _run(salv)
    assert wt.exists()


def test_a_failed_git_call_is_no_answer(salv):
    with pytest.raises(mod.Keep, match="check failed"):
        mod._git_bytes(str(salv.primary), "rev-parse", "--verify", "no-such-ref")


@pytest.mark.parametrize("url", ["/x/github.com/acme/widget", "file:///x/github.com/acme/widget.git"])
def test_a_folder_named_like_github_is_not_asked_about(url):
    assert mod._slug(url) is None and mod._slug("https://github.com/acme/widget.git") == "acme/widget"


def test_a_failed_read_of_the_remotes_is_not_on_a_remote_already(salv):
    wt = salv.make("lonely")
    (salv.primary / ".git" / "refs" / "remotes" / "origin" / "broken").write_text("1" * 40 + "\n")
    _run(salv)
    assert wt.exists()


def test_a_main_checkout_that_links_into_the_tree_holds_nothing(salv):
    """One folder down, where LINKED_FROM does not look: the twin is the tree's own file."""
    _ignore(salv, "deep/")
    wt = salv.make("done", merged=True)
    (wt / "deep" / "findings").mkdir(parents=True)
    (wt / "deep" / "findings" / "f").write_text(NEEDLE + "\n")
    (salv.primary / "deep").mkdir()
    (salv.primary / "deep" / "findings").symlink_to(wt / "deep" / "findings")
    _run(salv)
    assert not wt.exists() and _held(salv)


def test_what_was_saved_restores_without_the_feature_branch(salv):
    wt = salv.make("feat")
    git(wt, "push", "-q", "origin", "feat")
    pushed = git(wt, "rev-parse", "HEAD")
    (wt / "n.md").write_text(NEEDLE + "\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "not pushed")
    _gh_serves(salv, pushed)
    _run(salv)
    row = json.loads((salv.dest / mod.SALVAGE_LOG).read_text().splitlines()[-1])
    fresh = salv.tmp / "fresh"
    subprocess.run(["git", "clone", "-q", "--single-branch", "--no-local", "-b", "main",
                    str(salv.tmp / "origin.git"), str(fresh)], check=True)
    git(fresh, "fetch", "-q", row["bundle"], f"{row['ref']}:{row['ref']}")
    assert git(fresh, "show", f"{row['ref']}:n.md") == NEEDLE


@pytest.mark.parametrize("name", ["modules/sub/HEAD", "MERGE_HEAD", "index.lock"])
def test_an_unknown_name_in_the_trees_git_folder_keeps_it(env, name):
    # `git worktree remove` deletes that folder too. A submodule's commits live in modules/.
    wt = env.make("done", merged=True)
    at = os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), name)
    os.makedirs(os.path.dirname(at), exist_ok=True)
    with open(at, "w") as fh:
        fh.write("x\n")
    out = _run(env)
    assert wt.exists() and mod.UNFINISHED in out["kept"][real(wt)]


@pytest.mark.parametrize("on_github", [True, False])
def test_a_reflog_commit_github_serves_does_not_keep_the_tree(salv, on_github):
    wt = cut(salv, salv.tmp / "det", "--detach")
    (wt / "w.txt").write_text("a pull request's head\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "w")
    sha = git(wt, "rev-parse", "HEAD")
    git(wt, "checkout", "-q", "origin/main")
    _gh_serves(salv, sha) if on_github else _gh_has_no_commit(salv)
    out = _run(salv)
    assert wt.exists() is not on_github, out
    assert on_github or mod.LOST_COMMIT in out["kept"][real(wt)]


def test_a_main_checkout_link_to_another_folder_of_the_tree_holds_nothing(salv):
    # The two files differ by inode, and both go with the tree.
    _ignore(salv, "findings", "copy")
    wt = salv.make("done", merged=True)
    for name in ("findings", "copy"):
        (wt / name).mkdir()
        (wt / name / "f").write_text(NEEDLE + "\n")
    (salv.primary / "findings").symlink_to(wt / "copy")
    _run(salv)
    assert wt.exists() or _held(salv)


def test_salvage_only_saves_what_a_removal_saves_and_keeps_the_tree(salv, capsys):
    # linear-worker.sh reads "ref" and "bundle" from the last line it prints.
    wt = salv.make("lane")
    (wt / "a.txt").write_text(NEEDLE + "\n")
    capsys.readouterr()
    assert mod.salvage_only(str(wt), salv.cfg) == 0
    rec = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert rec["ref"] and os.path.isfile(rec["bundle"]) and rec["removed"] is False
    assert wt.exists() and NEEDLE.encode() in _tar_bytes(salv.dest)


def test_every_tree_gets_a_line_that_says_why(salv, capsys):
    trees = [salv.make("done", merged=True), salv.make("wip"), cut(salv, salv.tmp / "l", "--detach")]
    _clone(salv, trees[0] / "clone")
    git(salv.primary, "worktree", "lock", str(trees[1]))
    _run(salv)
    said = capsys.readouterr().out
    for wt in trees:
        assert re.search(rf"^(kept|removed|pinned|FAILED): {re.escape(real(wt))} \(.+\)$", said, re.M), wt


# ---- The adversarial read of 2026-12-22 on the proof itself ----

@pytest.mark.parametrize("source", ["scratch clone", "origin", "a remote here"])
def test_a_commit_only_fetch_head_names_keeps_the_tree(salv, source):
    # A fetch from the repo's own remote is no reason to keep: every lane has those lines.
    wt = salv.make("done", merged=True)
    clone = _clone(salv, salv.tmp / "far" / "clone")
    (clone / "fix.txt").write_text("the only copy\n")
    git(clone, "add", ".")
    git(clone, "commit", "-qm", "fix")
    if source == "origin":
        git(clone, "push", "-q", "origin", "HEAD:side")
        git(wt, "fetch", "-q", "origin", "side")
        git(salv.tmp / "origin.git", "branch", "-D", "side")   # merged and deleted there
        git(wt, "fetch", "-q", "--prune", "origin", "main", "+refs/heads/side*:refs/remotes/origin/side*")
    elif source == "a remote here":
        git(clone, "branch", "-m", "side")
        git(wt, "remote", "add", "here", str(clone))
        git(wt, "fetch", "-q", "here", "side")
        git(wt, "update-ref", "-d", "refs/remotes/here/side")
    else:
        git(wt, "fetch", "-q", str(clone), "HEAD")
    if source != "origin":      # GitHub still serves a merged branch's commits
        _gh_has_no_commit(salv)
    out = _run(salv)
    if source == "origin":
        assert out["removed"] == [real(wt)], out
    else:
        assert wt.exists() and mod.LOST_COMMIT in out["kept"][real(wt)]


@pytest.mark.parametrize("how", ["rm", "mv", "cached"])
def test_a_staged_deletion_is_in_the_row(salv, how):
    wt = salv.make("done", merged=True)
    args = {"rm": ["rm", "-q", "a.txt"], "mv": ["mv", "a.txt", "b.txt"],
            "cached": ["rm", "-q", "--cached", "a.txt"]}[how]
    git(wt, *args)
    assert _run(salv)["removed"] == [real(wt)]
    row = json.loads((salv.dest / mod.SALVAGE_LOG).read_text().splitlines()[-1])
    # --cached leaves the file on disk, so a restore must not delete it.
    assert row["deleted"] == ([] if how == "cached" else ["a.txt"])


def test_a_file_moved_in_with_an_old_write_time_restarts_the_wait(salv):
    # mv, cp -p, tar and rsync keep the old mtime.
    wt = salv.make("done", merged=True)
    now = time.time()
    old = now - 5 * 86400
    gitdir = git(wt, "rev-parse", "--absolute-git-dir")
    for name in ("index", "HEAD", "logs/HEAD", "commondir"):
        os.utime(os.path.join(gitdir, name), (old, old))
    for f in wt.iterdir():
        os.utime(f, (old, old))
    out = _run(salv, now=now + 60)
    assert wt.exists() and mod.TOUCHED in out["kept"][real(wt)]


def test_a_saved_bundle_that_was_cut_short_keeps_the_tree(salv, monkeypatch):
    wt = salv.make("lane")
    (wt / "big.bin").write_bytes(os.urandom(200_000))
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "big")
    with monkeypatch.context() as m:
        m.setattr(mod, "remove", lambda *a, **k: (False, "error: busy"))
        assert _run(salv)["failed"] == [real(wt)]
    bundle, = salv.dest.glob("*.bundle")
    os.truncate(bundle, 2000)
    assert subprocess.run(["git", "-C", str(wt), "bundle", "verify", "-q", str(bundle)],
                          capture_output=True).returncode == 0, "control: git calls it good"
    out = _run(salv)
    assert wt.exists() and "git bundle exit" in out["kept"][real(wt)]


def test_a_saved_bundle_that_needs_a_feature_branch_keeps_the_tree(salv, monkeypatch):
    # The bundles of older runs left out every remote branch. git verifies one against the
    # repo it stands in, which still has the branch, so it reads as good.
    wt = salv.make("feat")
    (wt / "f.md").write_text("on the branch\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "pushed")
    git(wt, "push", "-q", "origin", "HEAD:feat")
    (wt / "n.md").write_text(NEEDLE + "\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "not pushed")
    _gh_has_no_commit(salv)
    with monkeypatch.context() as m:
        m.setattr(mod, "remove", lambda *a, **k: (False, "error: busy"))
        assert _run(salv)["failed"] == [real(wt)]
    bundle, = salv.dest.glob("*.bundle")
    ref = git(wt, "bundle", "list-heads", str(bundle)).split()[1]
    bundle.unlink()
    git(wt, "bundle", "create", "-q", str(bundle), ref, "--not", "--remotes")
    git(wt, "bundle", "verify", "-q", str(bundle))
    assert "lacks objects of" in _run(salv)["kept"][real(wt)] and wt.exists()


@pytest.mark.parametrize("name", ["my lane", "lane~1", ".dot"])
def test_a_tree_whose_name_git_refuses_in_a_ref_still_goes(salv, name):
    wt = cut(salv, salv.tmp / name, "-b", "odd")
    (wt / "n.txt").write_text("n\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "n")
    assert _run(salv)["removed"] == [real(wt)]


def test_a_stash_pop_in_conflict_keeps_the_tree_and_is_reported(salv):
    wt = salv.make("lane")
    (wt / "a.txt").write_text("mine\n")
    git(wt, "stash", "-q")
    (wt / "a.txt").write_text("other\n")
    git(wt, "commit", "-qam", "o")
    subprocess.run(["git", "-C", str(wt), "stash", "pop"], capture_output=True)
    why = _run(salv)["kept"][real(wt)]
    assert mod.UNFINISHED in why and mod.keep_exit(why) is None and wt.exists()


def test_a_lost_tree_with_a_secret_main_holds_gets_no_row(salv):
    # The janitor deletes by the row, later. By then main can have another secret.
    wt = _lose(salv, "lost")
    for at in (wt, salv.primary):
        (at / ".env").write_text("KEY=fixture\n")
    why = _run(salv)["kept"][real(wt)]
    assert ".env is a secret file" in why and mod.keep_exit(why) is None
    assert not os.path.exists(salv.cfg["orphan_manifest"]) and list(salv.dest.iterdir()) == []


def test_a_lost_tree_written_to_a_moment_ago_gets_no_row(salv):
    wt = _lose(salv, "lost")
    (wt / "draft.md").write_text(NEEDLE + "\n")
    why = _run(salv, now=time.time())["kept"][real(wt)]
    assert mod.TOUCHED in why and not os.path.exists(salv.cfg["orphan_manifest"])
    assert "archived to" in _run(salv)["kept"][real(wt)], "control: it is archived once it is idle"


def test_a_process_that_arrives_during_the_last_walk_keeps_the_tree(salv, monkeypatch):
    wt = salv.make("done", merged=True)
    true, procs = mod.Proof.still_true, []

    def slow(self, tree):
        procs.append(subprocess.Popen(["sleep", "60"], cwd=tree))
        time.sleep(0.3)
        return true(self, tree)
    monkeypatch.setattr(mod.Proof, "still_true", slow)
    try:
        out = _run(salv)
    finally:
        for p in procs:
            p.kill()
            p.wait()
    assert procs and wt.exists() and "a process is working in it" in out["kept"][real(wt)]


@pytest.mark.parametrize("bad", ["another run", "no log"])
def test_salvage_only_refuses_what_a_removal_refuses(salv, capsys, bad):
    wt = salv.make("lane")
    fd = None
    if bad == "another run":
        fd = mod._sole(git(wt, "rev-parse", "--absolute-git-dir"))
    else:
        (salv.dest / mod.SALVAGE_LOG).mkdir()
    assert mod.salvage_only(str(wt), salv.cfg) == 1
    assert "not salvaged: " in capsys.readouterr().out
    if fd is not None:
        os.close(fd)


@pytest.mark.parametrize("where", ["staged", "older commit"])
def test_a_secret_in_unpushed_history_is_never_bundled(salv, where):
    wt = salv.make("lane")
    (wt / ".env").write_text("KEY=fixture\n")
    git(wt, "add", "-f", ".env")
    if where == "older commit":
        git(wt, "commit", "-qm", "oops")
        git(wt, "rm", "-q", ".env")
        git(wt, "commit", "-qm", "take it out")
    else:
        (wt / ".env").unlink()
    why = _run(salv)["kept"][real(wt)]
    assert ".env is a secret file" in why and wt.exists() and not list(salv.dest.glob("*.bundle"))


def test_an_open_pr_past_the_end_of_ghs_list_still_keeps_its_tree(env, monkeypatch):
    wt = env.make("old")
    row = {"number": 1, "state": "OPEN", "headRefName": "old", "headRefOid": "x"}
    asked = []

    def listed(slug, state):
        asked.append(state)
        return ([dict(row, number=9, headRefName="z")] if state == "all" else [row]), ""
    monkeypatch.setattr(mod, "PRS_MAX", 1)
    monkeypatch.setattr(mod.Repo, "_list_prs", staticmethod(listed))
    out = _run(env)
    assert wt.exists() and "PR #1 is open" in out["kept"][real(wt)] and asked == ["all", "open"]


# ---- The order of the removals never decides (the janitor's real run, 2026-12-23) ----
# It planned to keep a folder, because a worktree in it belonged to a repo in a sibling. It
# deleted the sibling first, the link was then dead, and the kept folder went too.

@pytest.mark.parametrize("repo_in,tree_in", [("aa", "zz"), ("zz", "aa")])
@pytest.mark.parametrize("link", ["alive", "dead"])
def test_a_tree_holding_another_repos_worktree_stays_in_either_order(salv, repo_in, tree_in, link):
    _ignore(salv, "scratch")
    holder, other = salv.make(repo_in), salv.make(tree_in)
    clone = _clone(salv, holder / "scratch" / "repo")
    git(clone, "worktree", "add", "-q", "-b", "side", str(other / "scratch" / "inner"))
    (other / "scratch" / "inner" / "only.md").write_text(NEEDLE + "\n")
    if link == "dead":
        os.rename(clone, salv.tmp / "elsewhere")
    for _ in range(2):
        out = _run(salv)
        assert (other / "scratch" / "inner" / "only.md").exists() and real(other) in out["kept"]
    assert holder.exists() is (link == "alive"), "control: a sibling with no repo in it goes"


@pytest.mark.parametrize("kind", ["bare", "bare, objects is a link", "separate git dir"])
def test_a_repo_without_a_dot_git_name_keeps_the_tree(salv, kind):
    """A bare repo or a separate git dir has no .git name. Its worktree is somewhere else,
    and it is dead the moment this tree goes, whatever the archive holds."""
    _ignore(salv, "scratch")
    wt, away = salv.make("done"), salv.tmp / "away"
    store = wt / "scratch" / "store"
    store.parent.mkdir()
    if kind.startswith("bare"):
        git(salv.tmp, "clone", "-q", "--bare", str(salv.tmp / "origin.git"), str(store))
        git(store, "worktree", "add", "-q", "-b", "side", str(away))
        if kind != "bare":
            os.rename(store / "objects", salv.tmp / "objects-elsewhere")
            os.symlink(salv.tmp / "objects-elsewhere", store / "objects")
    else:
        git(salv.tmp, "clone", "-q", "--separate-git-dir", str(store),
            str(salv.tmp / "origin.git"), str(away))
    out = _run(salv)
    assert git(away, "status", "--porcelain") == ""
    why = out["kept"][real(wt)]      # disk_janitor.py may see it first and say INNER_TREE
    assert wt.exists() and (mod.INNER_REPO in why or mod.INNER_TREE in why)


# ---- Held elsewhere means off this machine ----
#
# SCAR, 2026-12-23, second review of the janitor's follow-up. `--remotes` counts every ref
# under refs/remotes, whatever its URL is. A repo cloned from a folder read that folder's
# own objects as "held by a remote", and the folder went.

def _local_forms(env):
    """name -> git config args that make origin a place on this machine."""
    bare, hub = str(env.tmp / "origin.git"), env.tmp / "src" / "github.com" / "acme" / "widget"
    hub.parent.mkdir(parents=True, exist_ok=True)
    if not hub.exists():
        os.symlink(bare, hub)
    url = "remote.origin.url"
    return {"path": [(url, bare)], "file url": [(url, "file://" + bare)],
            "localhost": [(url, "ssh://git@localhost/acme/widget.git")],
            "loopback": [(url, "git://127.0.0.1/github.com/acme/widget.git")],
            "folder called github.com": [(url, str(hub))],
            "insteadOf": [(f"url.{bare}.insteadOf", "git@github.com:acme/widget.git")],
            "pushurl": [("remote.origin.pushurl", bare)]}


NOT_FOUND = "echo 'gh: Not Found (HTTP 404)' >&2\nexit 1"      # these pushes never reached GitHub


def _restores_alone(env, row, commit):
    """The bundle needs nothing that is only on this machine: an empty repo reads it."""
    empty = env.tmp / "empty.git"
    git(env.tmp, "init", "-q", "--bare", str(empty))
    git(empty, "fetch", "-q", row["bundle"], f"{row['ref']}:refs/heads/back")
    return git(empty, "rev-parse", "back") == commit


@pytest.mark.parametrize("form", ["path", "file url", "localhost", "loopback",
                                  "folder called github.com", "insteadOf", "pushurl"])
def test_a_remote_on_this_machine_holds_no_commit(salv, form):
    wt = salv.make("done", merged=True)
    head = git(wt, "rev-parse", "HEAD")
    git(salv.primary, "fetch", "-q", "origin")
    for key, val in _local_forms(salv)[form]:
        git(salv.primary, "config", key, val)
    _gh_commit_api(salv, NOT_FOUND)
    out = _run(salv)
    assert out["removed"] == [real(wt)], out
    row = _rows(salv.dest)[-1]
    assert row["bundle"] and _restores_alone(salv, row, head)


@pytest.mark.parametrize("second", ["own name", "writes into origin/"])
def test_a_second_remote_on_this_machine_holds_no_file(salv, second):
    """origin is GitHub, and the file is only on a remote that is a folder here."""
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    side = salv.tmp / "side"
    git(salv.tmp, "clone", "-q", str(salv.tmp / "origin.git"), str(side))
    (side / "x.txt").write_text("only on this machine\n")
    git(side, "add", ".")
    git(side, "commit", "-qm", "side")
    git(side, "branch", "-m", "sidework")
    git(salv.primary, "remote", "add", "here", str(side))
    if second != "own name":
        git(salv.primary, "config", "remote.here.fetch", "+refs/heads/*:refs/remotes/origin/*")
    git(salv.primary, "fetch", "-q", "here")
    (wt / "x.local").write_text("only on this machine\n")
    assert _run(salv)["removed"] == [real(wt)]
    assert len(_tars(salv.dest)) == 1


def test_a_repo_that_borrows_objects_proves_nothing(salv):
    """git clone -s and --reference: the objects its remote refs reach are another folder's."""
    git(salv.primary, "fetch", "-q", "origin")
    wt = salv.make("done", merged=True)
    info = salv.primary / ".git" / "objects" / "info"
    info.mkdir(exist_ok=True)
    (info / "alternates").write_text(str(salv.tmp / "origin.git" / "objects") + "\n")
    _gh_commit_api(salv, NOT_FOUND)
    head = git(wt, "rev-parse", "HEAD")
    assert _run(salv)["removed"] == [real(wt)]
    assert _restores_alone(salv, _rows(salv.dest)[-1], head)


def test_a_secret_in_a_commit_only_a_local_remote_holds_keeps_the_tree(salv):
    wt = salv.make("done")
    (wt / ".env").write_text("TOKEN=made-up\n")
    git(wt, "add", "-f", ".env")
    git(wt, "commit", "-qm", "secret")
    git(wt, "rm", "-q", ".env")
    git(wt, "commit", "-qm", "only its history has it")
    git(wt, "push", "-q", "origin", "HEAD:main")
    git(salv.primary, "config", "remote.origin.url", str(salv.tmp / "origin.git"))
    out = _run(salv)
    assert wt.exists() and "secret file" in out["kept"][real(wt)]
    assert not list(salv.dest.glob("*.bundle"))


# ---- The disk floor is the only stop on a save ----
#
# Founder, 2026-12-22: no made-up resource limits; the one disk stop is the 5 GB floor.
# 500 MB for the folder, 500 MB for a save and 50 MB for the files of a tree stopped the
# cleaning exactly when the disk needed it.

def _internal(salv):
    """Saves go to the internal folder, as they do while no Storage volume is mounted."""
    fb = salv.tmp / "fallback"
    fb.mkdir()
    salv.cfg.update({"salvage_dir": str(salv.tmp / "not-mounted"), "salvage_fallback_dir": str(fb)})
    return fb


def _sparse(path, nbytes):
    with open(path, "wb") as fh:
        fh.truncate(nbytes)


def test_a_full_save_folder_does_not_stop_a_save(salv):
    fb = _internal(salv)
    _sparse(fb / "old.bundle", 3 * 2**30)
    wt = salv.make("done")
    (wt / "new.md").write_text("work\n")
    assert _run(salv)["removed"] == [real(wt)]
    assert len(_tars(fb)) == 1 and (fb / "old.bundle").exists()


def test_a_big_save_goes_through(salv):
    fb = _internal(salv)
    wt = salv.make("done", merged=True)
    _sparse(wt / "big.bin", 60 * 2**20)
    assert _run(salv)["removed"] == [real(wt)] and len(_tars(fb)) == 1


@pytest.mark.parametrize("free,goes", [(5.0005, False), (5.5, True), (4.9, False)])
def test_a_save_that_would_pass_the_floor_is_refused_with_the_numbers(salv, monkeypatch, free, goes):
    fb = _internal(salv)
    salv.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: free)
    wt = salv.make("done", merged=True)
    _sparse(wt / "big.bin", 20 * 2**20)
    out = _run(salv)
    assert wt.exists() is not goes
    if not goes:
        why = out["kept"][real(wt)]
        assert mod.NOWHERE in why and "21.0 MB" in why, why
        assert f"{free:.2f} GB free" in why and "5 GB floor" in why and "\n" not in why, why
        assert list(fb.iterdir()) == []


def test_a_tree_with_nothing_to_save_goes_under_the_floor(salv, monkeypatch):
    _internal(salv)
    salv.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: 1.0)
    wt = salv.make("done", merged=True)
    assert _run(salv)["removed"] == [real(wt)]


def test_a_bundle_that_would_pass_the_floor_is_never_written(salv, monkeypatch):
    fb = _internal(salv)
    salv.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: 5.0005)
    wt = salv.make("heavy")
    (wt / "blob.bin").write_bytes(os.urandom(2_000_000))
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "big")
    git(wt, "rm", "-q", "blob.bin")
    git(wt, "commit", "-qm", "only its history is big")
    out = _run(salv)
    assert wt.exists() and "5 GB floor" in out["kept"][real(wt)]
    assert list(fb.iterdir()) == [] and not git(salv.primary, "for-each-ref", "refs/kipi-salvage")


def test_a_pr_ref_written_by_hand_is_no_proof(env):
    """pr-review-agent.sh writes refs/remotes/pr/<N> itself. GitHub is asked, not the ref."""
    wt = _review_tree(env, 12)
    git(env.tmp / "origin.git", "update-ref", "-d", "refs/pull/12/head")
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    _gh_has_no_commit(env)
    out = _run(env)
    assert wt.exists() and out["kept"][real(wt)] == mod.DETACHED_LOCAL


def test_a_save_that_is_there_already_needs_no_room(salv, monkeypatch):
    fb = _internal(salv)
    wt = salv.make("done", merged=True)
    git(wt, "commit", "-q", "--allow-empty", "-m", "only a commit")
    _gh_has_no_commit(salv)
    with monkeypatch.context() as m:
        m.setattr(mod, "remove", lambda *_a, **_k: (False, "refused"))
        assert _run(salv)["removed"] == [] and len(list(fb.glob("*.bundle"))) == 1
    salv.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: 4.0)
    assert _run(salv)["removed"] == [real(wt)]


# ---- The deletion review of 2026-12-23, one test per finding ----

@pytest.mark.parametrize("lost", [False, True])
def test_a_file_over_100_mb_is_saved(salv, lost):
    """The janitor gives such a file no id, so its archive never read back as proven."""
    _ignore(salv, "*.dylib")
    wt = salv.make("done", merged=True)
    _sparse(wt / "libbig.dylib", 101 * 2**20)
    if lost:
        shutil.rmtree(salv.primary / ".git" / "worktrees" / "done")
        assert mod.JANITOR_EXIT in _run(salv)["kept"][real(wt)]
    else:
        assert _run(salv)["removed"] == [real(wt)] and len(_tars(salv.dest)) == 1


@pytest.mark.parametrize("what", ["submodule", "mode"])
def test_what_is_staged_without_new_bytes_is_saved(salv, what):
    wt = salv.make("done")
    git(wt, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},vendor")
    (wt / ".gitmodules").write_text('[submodule "vendor"]\n\tpath = vendor\n\turl = x\n\tignore = all\n')
    git(wt, "add", ".gitmodules")
    git(wt, "commit", "-qm", "submodule")
    git(wt, "push", "-q", "origin", "HEAD:main")
    if what == "submodule":
        git(wt, "update-index", "--cacheinfo", f"160000,{'2' * 40},vendor")
        want = f"160000 commit {'2' * 40}\tvendor"
    else:
        git(wt, "update-index", "--chmod=+x", "a.txt")
        want = f"100755 blob {git(wt, 'rev-parse', 'HEAD:a.txt')}\ta.txt"
    assert _run(salv)["removed"] == [real(wt)]
    row = _rows(salv.dest)[-1]
    assert want in git(salv.primary, "ls-tree", row["ref"]).splitlines(), row


def test_a_ref_that_came_from_a_folder_is_not_githubs(salv):
    """git clone <folder>, then set-url to GitHub: the address is right and the ref is not."""
    wt = cut(salv, salv.tmp / "wt" / "det", "--detach")
    git(wt, "commit", "-q", "--allow-empty", "-m", "GitHub never had this")
    head = git(wt, "rev-parse", "HEAD")
    git(salv.primary, "update-ref", "refs/remotes/origin/main", head)
    assert _run(salv)["removed"] == [real(wt)]
    assert _restores_alone(salv, _rows(salv.dest)[-1], head)


@pytest.mark.parametrize("who", ["another tree", "the main checkout", "a chain of links",
                                 "other letter case", "a hook link", "core.hooksPath"])
def test_a_tree_that_another_checkout_links_into_stays(salv, who):
    _ignore(salv, "node_modules")
    wt, other = salv.make("done", merged=True), salv.make("live")
    (wt / "node_modules").mkdir()
    (wt / "node_modules" / "x.js").write_text("x\n")
    salv.prs.write_text(json.dumps([{**_pr(7, "OPEN"), "headRefName": "live"}]))
    user, inside = salv.primary, wt / "node_modules"
    link = user / "node_modules"
    if who == "another tree":
        link = other / "node_modules"
    elif who == "a chain of links":
        shared = salv.tmp / "shared"
        inside.rename(shared)
        inside.symlink_to(shared)
    elif who == "other letter case":
        inside = wt.parent / "DONE" / "node_modules"
        if not inside.exists():
            pytest.skip("this disk tells letter case apart")
    elif who == "a hook link":
        link = user / ".git" / "hooks" / "pre-commit"
        link.parent.mkdir(exist_ok=True)
        inside = inside / "x.js"
    if who == "core.hooksPath":
        git(user, "config", "core.hooksPath", str(inside))
    else:
        os.symlink(inside, link)
    out = _run(salv)
    assert wt.exists() and mod.LINKED_FROM in out["kept"][real(wt)]


def test_a_write_during_the_last_census_keeps_the_tree(salv, monkeypatch):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (wt / "result.local").write_text("old\n")
    true_census, calls = mod.held_dirs, []

    def census():
        calls.append(1)
        if len(calls) == 2:
            (wt / "result.local").write_text("old, and the new result\n")
        return true_census()

    monkeypatch.setattr(mod, "held_dirs", census)
    out = _run(salv)
    assert len(calls) == 2 and "changed during salvage" in out["kept"][real(wt)]


def test_the_documented_restore_brings_back_the_tree(salv):
    """Absolute links stop `python3 -m tarfile`, macOS tar drops `._` files, and what the
    row lists as deleted goes first: a file can be a folder now, or differ only in case."""
    for name in ("conf", "readme"):
        (salv.primary / name).write_text(name + "\n")
    (salv.primary / "data").mkdir()
    (salv.primary / "data" / "d.txt").write_text("d\n")
    git(salv.primary, "add", ".")
    git(salv.primary, "commit", "-qm", "more")
    git(salv.primary, "push", "-q", "origin", "HEAD:main")
    wt = salv.make("done")
    (wt / ".venv").mkdir()
    os.symlink("/usr/bin/true", wt / ".venv" / "python")
    (wt / "._z").write_text("not a resource fork\n")
    (wt / "conf").unlink()
    (wt / "conf").mkdir()
    (wt / "conf" / "a.md").write_text("in a folder now\n")
    shutil.rmtree(wt / "data")
    os.symlink("conf", wt / "data")
    git(wt, "mv", "readme", "README")
    (wt / "README").write_text("capitals\n")
    (wt / "zz.md").write_text("after all of them\n")
    want = {str(p.relative_to(wt)): os.readlink(p) if p.is_symlink() else p.read_text()
            for p in wt.rglob("*") if p.name != ".git" and (p.is_symlink() or p.is_file())}
    _run(salv)
    row = _rows(salv.dest)[-1]
    back = salv.tmp / "back"
    git(salv.primary, "worktree", "add", "-q", "--detach", str(back), row["commit"])
    for rel in row["deleted"]:
        (back / rel).unlink()
        if not list((back / rel).parent.iterdir()):
            (back / rel).parent.rmdir()
    line = " ".join(re.search(r"`(python3 -c.*?)`", mod.__doc__, re.S).group(1).split())
    cmd = line.replace("<files_tar>", row["files_tar"]).replace("<path>", str(back))
    subprocess.run(cmd, shell=True, check=True)
    assert want == {str(p.relative_to(back)): os.readlink(p) if p.is_symlink() else p.read_text()
                    for p in back.rglob("*") if p.name != ".git" and (p.is_symlink() or p.is_file())}


def test_a_private_ref_to_a_blob_keeps_the_tree(salv):
    wt = salv.make("done", merged=True)
    (salv.tmp / "blob").write_text("only here\n")
    git(wt, "update-ref", "refs/worktree/keep", git(wt, "hash-object", "-w", str(salv.tmp / "blob")))
    out = _run(salv)
    assert wt.exists() and mod.LOST_COMMIT in out["kept"][real(wt)]


def test_a_sha256_id_is_an_id():
    assert mod.OBJECT_ID.findall("a" * 64 + " " + "b" * 40) == ["a" * 64, "b" * 40]


def test_an_ignored_file_is_saved_by_name_when_history_has_its_bytes(salv):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (wt / "prompt.local").write_text("a\n")            # a.txt in the base commit
    (salv.primary / "same.local").write_text("twin\n")
    (wt / "same.local").write_text("twin\n")           # the main checkout has it, by name
    assert _run(salv)["removed"] == [real(wt)]
    with tarfile.open(_tars(salv.dest)[0]) as tar:
        assert tar.getnames() == ["prompt.local"]


def test_a_shallow_repo_github_does_not_have_keeps_the_tree(salv):
    wt = salv.make("done")
    git(salv.primary, "config", "remote.origin.url", str(salv.tmp / "origin.git"))
    (salv.primary / ".git" / "shallow").write_text(git(wt, "rev-parse", "HEAD~1") + "\n")
    out = _run(salv)
    assert wt.exists() and "shallow" in out["kept"][real(wt)] and list(salv.dest.glob("*.bundle")) == []


def test_a_file_dated_in_the_future_does_not_keep_the_tree(salv):
    wt = salv.make("done", merged=True)
    os.utime(wt / "a.txt", (LATER + 365 * 86400,) * 2)
    assert _run(salv)["removed"] == [real(wt)]


def test_the_proof_does_not_write_to_the_index(salv):
    wt = salv.make("done")
    (wt / "new.md").write_text("work\n")
    os.utime(wt / "a.txt", (1_000_000_000,) * 2)
    index = salv.primary / ".git" / "worktrees" / "done" / "index"
    before = index.read_bytes()
    mod.run(salv.cfg, apply=False, now=LATER)
    assert index.read_bytes() == before
    assert _run(salv)["removed"] == [real(wt)]


@pytest.mark.parametrize("answer,goes", [
    (NOT_FOUND, True),
    ("echo 'error connecting to api.github.com' >&2\nexit 1", False)])
def test_when_github_cannot_tell_nothing_goes_unsaved(salv, answer, goes):
    """It says "not found" for a repo we may not see too: then all of it is saved first."""
    wt = salv.make("done", merged=True)
    head = git(wt, "rev-parse", "HEAD")
    _gh_commit_api(salv, answer)
    out = _run(salv)
    if goes:
        assert out["removed"] == [real(wt)] and _restores_alone(salv, _rows(salv.dest)[-1], head)
    else:
        assert wt.exists() and out["kept"][real(wt)] == mod.COMMIT_LOOKUP_FAILED


def test_a_replaced_history_does_not_make_a_commit_merged(salv):
    """git replace --graft: main then reads as if it held this tree's own commit."""
    wt = salv.make("done")
    git(wt, "checkout", "-q", "--orphan", "alone")      # from main, the graft would be a loop
    git(wt, "commit", "-qm", "no parent")
    head = git(wt, "rev-parse", "HEAD")
    git(salv.primary, "replace", "--graft", "origin/main", head)
    assert git(salv.primary, "merge-base", "origin/main", head) == head
    assert _run(salv)["removed"] == [real(wt)]
    assert git(salv.primary, "for-each-ref", "--contains", head, "refs/kipi-salvage/")


CERT = "-----BEGIN CERTIFICATE-----\nTUlJ\n-----END CERTIFICATE-----\n"
KEY = CERT.replace("CERTIFICATE", "PRIVATE " + "KEY")


@pytest.mark.parametrize("text,goes", [("# Issuer: made up\n" + CERT * 2, True), (CERT + KEY, False),
                                       ("no marker at all\n", False)])
@pytest.mark.parametrize("lost", [False, True])
def test_a_file_of_public_certificates_is_no_secret(salv, text, goes, lost):
    """pip puts certifi/cacert.pem in every venv, and it kept each such tree for ever."""
    _ignore(salv, ".venv/")
    wt = salv.make("done", merged=True)
    (wt / ".venv").mkdir()
    (wt / ".venv" / "cacert.pem").write_text(text)
    if lost:
        shutil.rmtree(salv.primary / ".git" / "worktrees" / "done")
        assert (mod.JANITOR_EXIT in _run(salv)["kept"][real(wt)]) is goes
    else:
        assert (_run(salv)["removed"] == [real(wt)]) is goes and wt.exists() is not goes
    assert len(list(salv.dest.glob("*.tar.gz"))) == int(goes)


def test_a_key_in_a_commit_is_a_secret_even_when_the_file_is_a_certificate_now(salv):
    wt = salv.make("done")
    (wt / "x.pem").write_text(KEY)
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "key")
    (wt / "x.pem").write_text(CERT)
    git(wt, "commit", "-qam", "certificate")
    assert "x.pem is a secret file" in _run(salv)["kept"][real(wt)] and wt.exists()


def test_a_tree_of_a_repo_that_moved_is_not_archived_as_lost(salv):
    wt = salv.make("done")
    (wt / "a.txt").write_text("staged\n")
    git(wt, "add", ".")
    salv.primary.rename(salv.primary.parent / "renamed")
    out = _run(salv)
    assert mod.MOVED in out["kept"][real(wt)] and _tars(salv.dest) == []


def test_a_graft_file_does_not_make_a_commit_merged(salv):
    wt = salv.make("done")
    git(wt, "checkout", "-q", "--orphan", "alone")
    git(wt, "commit", "-qm", "no parent")
    head = git(wt, "rev-parse", "HEAD")
    info = salv.primary / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "grafts").write_text(f"{git(salv.primary, 'rev-parse', 'origin/main')} {head}\n")
    assert _run(salv)["removed"] == [real(wt)]
    assert _rows(salv.dest)[-1]["commit"] == head


def test_a_process_in_a_folder_with_an_accent_is_seen(salv, monkeypatch):
    """launchd sets no locale, and lsof then writes the letter as \\xc3\\xa9."""
    wt = salv.make("caf\u00e9", merged=True)
    for name in ("LC_ALL", "LC_CTYPE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    proc = subprocess.Popen(["sleep", "60"], cwd=wt)
    try:
        out = _run(salv)
    finally:
        proc.kill()
        proc.wait()
    assert wt.exists() and "process is working in it" in out["kept"][real(wt)]


def test_a_checked_out_submodule_is_not_called_a_linked_tree(salv):
    """Then the log promised that an inner tree goes first, and there was none."""
    wt = salv.make("done", merged=True)
    at = salv.primary / ".git" / "worktrees" / "done" / "modules" / "vendor"
    at.parent.mkdir()
    git(salv.tmp, "init", "-q", f"--separate-git-dir={at}", str(wt / "vendor"))
    why = _run(salv)["kept"][real(wt)]
    assert mod.INNER_REPO in why and mod.keep_exit(why) is None


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
@pytest.mark.parametrize("change", ["old bytes", "deleted"])
def test_a_change_git_was_told_not_to_see_is_recorded(salv, flag, change):
    wt = salv.make("done", merged=True)
    (wt / "a.txt").write_text("second\n")
    git(wt, "commit", "-qam", "second")
    git(wt, "push", "-q", "origin", "HEAD:main")
    (salv.primary / "a.txt").write_text("second\n")
    git(wt, "update-index", flag, "a.txt")
    if change == "deleted":
        (wt / "a.txt").unlink()
    else:
        (wt / "a.txt").write_text("a\n")
    assert _run(salv)["removed"] == [real(wt)]
    if change == "deleted" and flag == "--skip-worktree":
        assert _tars(salv.dest) == []       # a sparse checkout: that is how it always looks
    elif change == "deleted":
        assert _rows(salv.dest)[-1]["deleted"] == ["a.txt"]
    else:
        with tarfile.open(_tars(salv.dest)[0]) as tar:
            assert "a.txt" in tar.getnames()

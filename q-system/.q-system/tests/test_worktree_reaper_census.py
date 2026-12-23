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
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_worktree_reaper import (  # noqa: E402,F401
    LATER, _gh_commit_api, env, git, mod, salv)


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


def test_a_tar_another_run_made_is_never_deleted(salv, monkeypatch):
    """Both runs find no tar, then the other one finishes first."""
    wt = salv.make("done", merged=True)
    (wt / "only.txt").write_text("x")
    made = []

    def other_run_first(tree, paths, tar):
        with open(tar, "wb") as fh:
            fh.write(b"the other run's save")
        made.append(tar)
        return tar_files(tree, paths, tar)

    tar_files = mod._tar_files
    monkeypatch.setattr(mod, "_tar_files", other_run_first)
    got, why = mod.save_unshown(real(wt), ["only.txt"], salv.cfg, "s")
    assert got is None and "exists already" in why
    with open(made[0], "rb") as fh:
        assert fh.read() == b"the other run's save"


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


# ---- PR 1503, the review with tools: what a second look at the reaper found ----

def _run(env, now=LATER):
    return mod.run(env.cfg, apply=True, now=now)


def _ignore(env, *lines):
    (env.primary / ".git" / "info" / "exclude").write_text("\n".join(lines) + "\n")


def _tars(folder):
    return sorted(folder.glob("unshown__*.tgz"))


def _gh_has_no_commit(env):
    _gh_commit_api(env, "echo 'gh: No commit found for SHA (HTTP 422)' >&2\nexit 1")


@pytest.mark.parametrize("dirty", [False, True])
def test_a_file_git_ignores_is_saved_and_reads_back_before_the_tree_goes(salv, tmp_path_factory, dirty):
    # kipi-road-prd, 2026-12-22: the only copy of a PRD's findings was in an ignored
    # folder, so git status said nothing and the bundle did not hold it.
    _ignore(salv, "findings/", "node_modules/")
    wt = salv.make("done", merged=True)
    (wt / "findings").mkdir()
    (wt / "findings" / "prd.jsonl").write_text("only copy\n")
    (wt / "node_modules").mkdir()
    (wt / "node_modules" / "x.js").write_text("rebuilt by npm\n")
    if dirty:
        (wt / "notes.md").write_text("unsaved\n")
    out = _run(salv)
    assert out["removed"] == [real(wt)] and not wt.exists()
    tar, = _tars(salv.dest)
    back = tmp_path_factory.mktemp("back")
    subprocess.run(["tar", "-xzf", str(tar), "-C", str(back)], check=True)
    assert (back / "findings" / "prd.jsonl").read_text() == "only copy\n"
    assert not (back / "node_modules").exists()
    row = json.loads((salv.dest / mod.SALVAGE_LOG).read_text().splitlines()[-1])
    assert row["unshown_tar"] == str(tar) and row["removed"] is True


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
    assert wt.exists() and "nowhere to be saved" in out["kept"][real(wt)]


def test_ignored_files_over_the_cap_keep_the_tree(salv):
    _ignore(salv, "*.local")
    salv.cfg["salvage_max_mb"] = 0.001
    wt = salv.make("done", merged=True)
    (wt / "big.local").write_bytes(b"x" * 5000)
    out = _run(salv)
    assert wt.exists() and "over the" in out["kept"][real(wt)] and _tars(salv.dest) == []


def test_a_tar_that_does_not_read_back_keeps_the_tree(salv, monkeypatch):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (wt / "one.local").write_text("only copy\n")
    true_add = mod.tarfile.TarFile.add

    def short(self, name, arcname=None, **k):
        info = self.gettarinfo(name, arcname)
        info.size = 0
        self.addfile(info)
    monkeypatch.setattr(mod.tarfile.TarFile, "add", short)
    out = _run(salv)
    assert wt.exists() and "does not read back" in out["kept"][real(wt)] and _tars(salv.dest) == []
    monkeypatch.setattr(mod.tarfile.TarFile, "add", true_add)
    assert _run(salv)["removed"] == [real(wt)], "control: an honest tar lets the tree go"


@pytest.mark.parametrize("dirty", [False, True])
def test_an_ignored_file_written_during_the_save_keeps_the_tree(salv, monkeypatch, dirty):
    _ignore(salv, "*.local")
    wt = salv.make("done", merged=True)
    (wt / "one.local").write_text("first\n")
    if dirty:
        (wt / "notes.md").write_text("unsaved\n")
    true_tar = mod._tar_files

    def then_write(*a):
        bad = true_tar(*a)
        (wt / "one.local").write_text("written after the tar\n")
        return bad
    monkeypatch.setattr(mod, "_tar_files", then_write)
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


def test_a_clone_inside_an_ignored_folder_is_saved_whole(salv, tmp_path_factory):
    _ignore(salv, "scratch/")
    wt = salv.make("done", merged=True)
    (wt / "scratch").mkdir()
    clone = wt / "scratch" / "clone"
    subprocess.run(["git", "clone", "-q", str(salv.tmp / "origin.git"), str(clone)], check=True)
    (clone / "new.txt").write_text("unpushed\n")
    git(clone, "add", ".")
    git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "unpushed work")
    sha = git(clone, "rev-parse", "HEAD")
    assert _run(salv)["removed"] == [real(wt)]
    back = tmp_path_factory.mktemp("back")
    subprocess.run(["tar", "-xzf", str(_tars(salv.dest)[0]), "-C", str(back)], check=True)
    assert git(back / "scratch" / "clone", "rev-parse", "HEAD") == sha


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
    assert git(salv.primary, "show", f"{row['ref']}:a.txt") == "on disk"
    assert git(salv.primary, "show", f"{row['ref']}^2:a.txt") == "staged"


def test_a_half_removed_tree_never_answers_as_the_repo_around_it(salv, monkeypatch):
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
    # linear-worker.sh reaches salvage() without a verdict, through --salvage-only.
    assert ".git file is gone" in mod.salvage(real(wt), salv.cfg, "s")[1]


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
    assert out["kept"][real(wt)] == mod.JUST_CUT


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



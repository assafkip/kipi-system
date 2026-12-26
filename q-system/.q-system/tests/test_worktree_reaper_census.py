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
    assert sorted(out["unread"]) == sorted([real(shut), real(env.tmp / "no-such-home")])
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
    assert f"gone: {real(vanished)} ({mod.MISSING})" in lines, "no owner removed it in this run"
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
    (la / "com.kipi.new.plist").write_bytes(plistlib.dumps({"ProgramArguments": [f"{pin}/run.sh"]}))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert pin.exists() and real(pin) in out["pinned"]
    assert sorted(out["removed"]) == sorted([real(longer), real(shorter)])


@pytest.mark.parametrize("label", ["com.kipi.pr-owner", "com.alice.cua-leads-sweep"])
def test_a_job_tree_is_kept_by_its_plist_and_goes_when_the_job_is_retired(env, monkeypatch, label):
    """The shipped pins, not a fixture's: a pattern over jobs/* kept five trees of retired
    jobs, 2.1 GB, for good (2026-12-23)."""
    monkeypatch.setenv("HOME", str(env.tmp))
    env.cfg["pinned"] = mod.load_config()["pinned"]
    job = cut(env, env.tmp / ".local" / "state" / "kipi" / "jobs" / label / "repo", "--detach")
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    plist = la / f"{label}.plist"
    plist.write_bytes(plistlib.dumps({"ProgramArguments": ["/bin/bash", f"{job}/run.sh"]}))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["pinned"] == [real(job)] and job.exists()
    plist.rename(la / f"{label}.plist.retired-2026-12-22")
    assert mod.run(env.cfg, apply=True, now=LATER)["removed"] == [real(job)]


@pytest.mark.parametrize("home", ["$HOME", "${HOME}", "~"])
def test_a_plist_that_names_its_checkout_from_home_pins_it(env, monkeypatch, home):
    monkeypatch.setenv("HOME", real(env.tmp))
    pin = cut(env, env.tmp / "new-runner", "--detach")
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    (la / "com.kipi.new.plist").write_bytes(
        plistlib.dumps({"ProgramArguments": ["sh", "-c", f"cd {home}/new-runner; ./run.sh"]}))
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


def test_a_lane_cut_hours_ago_with_no_commit_is_kept_even_when_its_ticket_is_closed(salv, monkeypatch):
    # A new lane sits exactly at origin/main, so it reads "already on main", and an agent
    # that reads or waits writes nothing. The job sees lanes from their first second.
    wt = cut(salv, salv.tmp / "wt" / "ask-4242", "-b", "sana/ask-4242")
    salv.cfg.update(ticket_team="ASK", salvage_idle_hours=2, min_idle_hours=6)
    monkeypatch.setattr(mod, "ticket_states", lambda team, nums: {4242: True})
    now = time.time()
    for hours in (0, 3):
        out = mod.run(salv.cfg, apply=True, now=now + hours * 3600)
        assert wt.exists() and mod.TOUCHED in out["kept"][real(wt)]
    assert mod.run(salv.cfg, apply=True, now=now + 7 * 3600)["removed"] == [real(wt)]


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
    dry = mod.run(salv.cfg, apply=False, now=LATER)
    assert dry["removed"] == [] and "secret file" in dry["kept"][real(wt)]
    out = _run(salv)
    assert wt.exists() and "secret file" in out["kept"][real(wt)] and _tars(salv.dest) == []
    (salv.primary / ".env").write_text("KEY=fixture\n")
    assert _run(salv)["removed"] == [real(wt)], "control: the main checkout holds the same one"


@pytest.mark.parametrize("edited", [False, True])
def test_a_file_a_sparse_checkout_leaves_out_keeps_no_tree(salv, edited):
    # Old design pictures are left out of the trees to spare the disk (2026-12-23).
    # An absent one is HEAD's own. One that somebody put back and changed is work.
    wt = salv.make("done", merged=False)
    (wt / "design").mkdir()
    (wt / "design" / "old.txt").write_text("a picture\n")
    git(wt, "add", ".")
    git(wt, "commit", "-q", "-m", "pictures")
    git(wt, "push", "-q", "origin", "HEAD:main")
    git(wt, "sparse-checkout", "set", "--no-cone", "/*", "!/design/")
    assert not (wt / "design").exists(), "control: git left it out"
    if edited:
        (wt / "design").mkdir()
        (wt / "design" / "old.txt").write_text("a new picture\n")
    out = _run(salv)
    assert out["removed"] == [real(wt)], out["kept"]
    assert len(_tars(salv.dest)) == edited


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_an_edit_git_was_told_not_to_look_at_is_saved(salv, flag):
    wt = salv.make("done", merged=True)
    git(wt, "update-index", flag, "a.txt")
    (wt / "a.txt").write_text("hidden edit\n")
    assert git(wt, "status", "--porcelain") == "", "control: git status is silent"
    assert _run(salv)["removed"] == [real(wt)] and len(_tars(salv.dest)) == 1


@pytest.mark.parametrize("moved", [False, True])
def test_a_main_checkout_copy_that_changes_during_the_last_census_keeps_the_tree(
        salv, monkeypatch, moved):
    _ignore(salv, "notes.md")
    wt = salv.make("done", merged=True)
    (wt / "notes.md").write_text("the only words\n")
    (salv.primary / "notes.md").write_text("the only words\n")
    true_census = mod.held_dirs
    calls = []

    def census():
        calls.append(1)
        if len(calls) > 1:
            if moved:
                (salv.primary / "notes.md").rename(salv.tmp / "notes.md")
            else:
                (salv.primary / "notes.md").write_text("other words\n")
        return true_census()
    monkeypatch.setattr(mod, "held_dirs", census)
    assert mod.CHANGED in _run(salv)["kept"][real(wt)] and len(calls) > 1
    assert (wt / "notes.md").read_text() == "the only words\n"


@pytest.mark.parametrize("ref", ["remotes/origin/gone-there", "prefetch/remotes/origin/x"])
def test_a_commit_only_a_tracking_ref_still_names_is_saved(salv, ref):
    # Pushed once, left behind, its branch deleted on GitHub. The tracking ref stays
    # here until the next prune, and it was the last name of the commit.
    wt = salv.make("done", merged=True)
    git(wt, "checkout", "-q", "--detach")
    git(wt, "commit", "-q", "--allow-empty", "-m", "an idea")
    sha = git(wt, "rev-parse", "HEAD")
    git(salv.primary, "update-ref", f"refs/{ref}", sha)
    git(wt, "checkout", "-q", "done")
    assert _run(salv)["removed"] == [real(wt)] and _saved_ref(salv, sha)


def test_a_fetch_saves_none_of_the_branches_it_lists(salv):
    wt = salv.make("done", merged=True)
    other = git(salv.primary, "commit-tree", "-m", "theirs", "HEAD^{tree}")
    git(salv.primary, "update-ref", "refs/remotes/origin/theirs", other)
    gitdir = salv.primary / ".git" / "worktrees" / "done"
    (gitdir / "FETCH_HEAD").write_text(f"{other}\tnot-for-merge\tbranch 'theirs' of x\n")
    assert _run(salv)["removed"] == [real(wt)] and not _saved_ref(salv, other)


def test_a_tree_that_once_stood_on_the_default_branch_saves_nothing(salv):
    # Under the disk floor a needless save keeps a tree that holds nothing of its own.
    wt = salv.make("done", merged=True)
    newer = git(salv.primary, "commit-tree", "-p", "origin/main", "-m", "newer", "HEAD^{tree}")
    git(salv.primary, "update-ref", "refs/remotes/origin/main", newer)
    git(wt, "checkout", "-q", "--detach", newer)
    git(wt, "checkout", "-q", "done")
    assert _run(salv)["removed"] == [real(wt)] and not _saved_ref(salv, newer)


def test_a_config_that_names_no_repo_is_red(salv, capsys):
    salv.cfg["repo_homes"] = []
    assert _run(salv)["blind"] and "names no repo_homes" in capsys.readouterr().out


def test_a_file_whose_executable_bit_git_does_not_report_is_saved(salv):
    git(salv.primary, "config", "core.fileMode", "false")
    wt = salv.make("done", merged=True)
    (wt / "a.txt").chmod(0o755)
    assert git(wt, "status", "--porcelain") == "", "control: git status is silent"
    assert _run(salv)["removed"] == [real(wt)] and len(_tars(salv.dest)) == 1


def test_a_commit_in_the_reflog_of_head_that_is_checked_out_elsewhere_too_is_saved(salv):
    # `--all` counts every linked tree's HEAD, so two trees at one commit vouched for
    # each other, and each of them could go.
    one = cut(salv, salv.tmp / "one", "--detach")
    git(one, "commit", "-q", "--allow-empty", "-m", "only detached trees have it")
    sha = git(one, "rev-parse", "HEAD")
    git(salv.primary, "worktree", "add", "-q", "--detach", str(salv.tmp / "two"), sha)
    git(one, "checkout", "-q", "origin/main")
    git(salv.primary, "worktree", "lock", str(salv.tmp / "two"))
    assert _run(salv)["removed"] == [real(one)] and _saved_ref(salv, sha)


def test_a_change_in_the_git_folder_during_the_save_keeps_the_tree(salv, monkeypatch):
    # `git add` of bytes that are on the disk already changes no file of the tree.
    wt = salv.make("done", merged=True)
    (wt / "n.md").write_text("w\n")
    true_save = mod._save_files

    def then_add(*a):
        tar = true_save(*a)
        git(wt, "add", "n.md")
        return tar
    monkeypatch.setattr(mod, "_save_files", then_add)
    assert mod.CHANGED in _run(salv)["kept"][real(wt)] and wt.exists()


def test_untracked_files_a_repo_hides_from_status_still_keep_the_tree(env):
    git(env.primary, "config", "status.showUntrackedFiles", "no")
    wt = env.make("done", merged=True)
    (wt / "notes.md").write_text("unsaved\n")
    out = _run(env)
    assert wt.exists() and mod.NOWHERE in out["kept"][real(wt)]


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
    assert (inner / "only.md").exists() and "inner/.git" in out["kept"][real(outer)]


def test_a_clone_inside_an_ignored_folder_keeps_the_tree(salv):
    _ignore(salv, "scratch/")
    wt = salv.make("done", merged=True)
    (wt / "scratch").mkdir()
    _clone(salv, wt / "scratch" / "clone")
    out = _run(salv)
    assert wt.exists() and mod.INNER_REPO in out["kept"][real(wt)]


def test_a_damaged_link_inside_keeps_the_tree_and_the_line_names_the_link(salv):
    # It once read "the inner tree goes first", and there was no inner tree to go.
    _ignore(salv, "scratch/")
    wt = salv.make("done", merged=True)
    (wt / "scratch").mkdir()
    link = _clone(salv, wt / "scratch" / "clone") / ".git" / "worktrees" / "gone" / "gitdir"
    link.parent.mkdir(parents=True)
    link.write_bytes(b"\0\0 not a path\n")
    why = _run(salv)["kept"][real(wt)]
    assert wt.exists() and "worktrees/gone" in why and "goes first" not in why, why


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
    assert wt.exists() and mod.NOWHERE in out["kept"][real(wt)]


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
    assert mod.NO_GIT_FILE == out["kept"][real(wt)] and out["failed"] == []


def test_a_copy_of_a_live_tree_is_kept_and_never_a_failed_remove(env):
    wt = env.make("live", merged=True)
    git(env.primary, "worktree", "lock", str(wt))
    copy = env.tmp / "backup" / "live"
    copy.parent.mkdir()
    subprocess.run(["cp", "-Rp", str(wt), str(copy)], check=True)
    out = _run(env)
    assert out["failed"] == [] and copy.exists() and wt.exists()
    assert out["kept"][real(copy)] == mod.NOT_LISTED


def test_a_repo_seven_folders_deep_is_walked_to(env):
    deep = env.tmp / "p" / "1" / "2" / "3" / "4" / "5" / "6" / "7"
    deep.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", str(env.tmp / "origin.git"), str(deep)], check=True)
    git(deep, "worktree", "add", "-q", "-b", "q", str(env.tmp / "zz"))
    env.cfg.update(repo_homes=[str(env.tmp / "p")], lost_homes=[])
    assert mod.candidates(env.cfg) == [real(env.tmp / "zz")]


@pytest.mark.parametrize("shape", ["binary", "amp", "quot", "symlink", "space"])
def test_every_way_a_plist_can_name_its_checkout_pins_it(env, shape):
    pin = cut(env, env.tmp / ("my runner" if shape == "space" else "runner"), "--detach")
    (env.tmp / "ln").symlink_to(pin)
    la = env.tmp / "LaunchAgents"
    la.mkdir()
    body = {
        "binary": plistlib.dumps({"WorkingDirectory": str(pin)}, fmt=plistlib.FMT_BINARY),
        "amp": plistlib.dumps({"ProgramArguments": ["sh", "-c", f"cd {pin}&& ./run"]}),
        "quot": plistlib.dumps({"ProgramArguments": ["sh", "-c", f'cd "{pin}"; ./r']}),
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


def test_a_commit_only_the_trees_reflog_names_is_saved(salv):
    wt = cut(salv, salv.tmp / "det", "--detach")
    (wt / "w.txt").write_text(NEEDLE)
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "w")
    git(wt, "checkout", "-q", "origin/main")
    assert _run(salv)["removed"] == [real(wt)] and _held(salv)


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


@pytest.mark.mac_only  # skips on a GitHub runner, so the commit runs it (ASK-7719)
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
    env.make("a", merged=down != "all of it")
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
    salv.cfg.update(min_idle_hours=1 / 3600, salvage_idle_hours=1 / 3600)
    f = wt / {"ignored": "findings/f", "nested": "docs/deep/f", "shown": "f"}[where]
    time.sleep(1.2)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("w\n")
    wrote = os.stat(f).st_ctime
    out = _run(salv, now=wrote + 0.5)
    assert wt.exists() and mod.TOUCHED in out["kept"][real(wt)]
    assert _run(salv, now=wrote + 1.1)["removed"] == [real(wt)], "control: a second later it goes"


def test_a_failed_git_call_is_no_answer(salv):
    with pytest.raises(mod.Keep, match="check failed"):
        mod._git_bytes(str(salv.primary), "rev-parse", "--verify", "no-such-ref")


def test_a_failed_read_of_the_remotes_is_not_on_a_remote_already(salv):
    wt = salv.make("lonely")
    (salv.primary / ".git" / "refs" / "remotes" / "origin" / "broken").write_text("1" * 40 + "\n")
    _run(salv)
    assert wt.exists()


def test_a_main_checkout_that_links_into_the_tree_holds_nothing(salv):
    """The twin is the tree's own file."""
    _ignore(salv, "deep/")
    wt = salv.make("done", merged=True)
    (wt / "deep" / "findings").mkdir(parents=True)
    (wt / "deep" / "findings" / "f").write_text(NEEDLE + "\n")
    (salv.primary / "deep").mkdir()
    (salv.primary / "deep" / "findings").symlink_to(wt / "deep" / "findings")
    _run(salv)
    assert not wt.exists() and _held(salv)


@pytest.mark.parametrize("name", ["modules/sub/HEAD"])
def test_an_unknown_name_in_the_trees_git_folder_keeps_it(env, name):
    # `git worktree remove` deletes that folder too. A submodule's commits live in modules/.
    wt = env.make("done", merged=True)
    at = os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), name)
    os.makedirs(os.path.dirname(at), exist_ok=True)
    with open(at, "w") as fh:
        fh.write("x\n")
    out = _run(env)
    assert wt.exists() and mod.UNFINISHED in out["kept"][real(wt)]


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

def test_a_commit_only_fetch_head_names_is_saved(salv):
    wt = salv.make("done", merged=True)
    clone = _clone(salv, salv.tmp / "far" / "clone")
    (clone / "fix.txt").write_text(NEEDLE + "\n")
    git(clone, "add", ".")
    git(clone, "commit", "-qm", "fix")
    git(wt, "fetch", "-q", str(clone), "HEAD")
    assert _run(salv)["removed"] == [real(wt)] and _held(salv)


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
    salv.cfg["salvage_idle_hours"] = 0.5
    why = _run(salv, now=time.time() + 3 * 3600)["kept"][real(wt)]
    assert mod.UNFINISHED in why and mod.keep_exit(why) is not None and wt.exists()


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


def test_salvage_only_with_no_log_to_write_says_so(salv, capsys):
    wt = salv.make("lane")
    (salv.dest / mod.SALVAGE_LOG).mkdir()
    assert mod.salvage_only(str(wt), salv.cfg) == 1
    assert "not salvaged: " in capsys.readouterr().out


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


def _saved_ref(env, commit):
    return git(env.primary, "for-each-ref", "--contains", commit, mod.SALVAGE_REF)


NOT_FOUND = "echo 'gh: Not Found (HTTP 404)' >&2\nexit 1"      # these pushes never reached GitHub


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


def _under_the_floor(salv, monkeypatch, free):
    fb = _internal(salv)
    salv.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: free)
    return fb


def test_under_the_floor_a_tree_bigger_than_its_save_is_saved_and_goes(salv, monkeypatch):
    # At 4.98 GB free every tree with work stayed, with 0.0 MB to write, so the cleanup
    # could not end the shortage it was for (2026-12-23).
    fb = _under_the_floor(salv, monkeypatch, 4.9)
    wt = salv.make("done", merged=True)
    (wt / "note.md").write_text("only here\n")
    assert mod.run(salv.cfg, apply=False, now=LATER)["removed"] == [real(wt)], "a dry run says so"
    assert _run(salv)["removed"] == [real(wt)]
    with tarfile.open(_tars(fb)[0]) as tar:
        assert tar.extractfile("note.md").read() == b"only here\n"


@pytest.mark.parametrize("why", ["another disk", "a second name", "does not fit"])
def test_under_the_floor_a_removal_that_gives_nothing_back_keeps_the_tree(salv, monkeypatch, why):
    fb = _under_the_floor(salv, monkeypatch, 0.0001 if why == "does not fit" else 4.9)
    wt = salv.make("done", merged=True)
    (wt / "note.md").write_bytes(os.urandom(200_000))
    true_stat = os.stat
    if why == "another disk":
        monkeypatch.setattr(mod, "_disk_of", lambda p: -1 if str(p) == str(fb) else true_stat(p).st_dev)
    if why == "a second name":
        os.link(wt / "note.md", salv.tmp / "second-name")
    out = _run(salv)
    assert wt.exists() and mod.NOWHERE in out["kept"][real(wt)] and list(fb.iterdir()) == []


def test_a_save_that_removes_nothing_stops_at_the_floor(salv, monkeypatch, capsys):
    # --salvage-only keeps its tree, so what the tree holds is not given back.
    fb = _under_the_floor(salv, monkeypatch, 4.9)
    wt = salv.make("lane")
    (wt / "note.md").write_text("only here\n")
    assert mod.salvage_only(str(wt), salv.cfg) == 1 and list(fb.iterdir()) == []
    assert "5 GB floor" in capsys.readouterr().out


def test_a_bundle_and_an_archive_count_together_against_the_floor(salv, monkeypatch):
    # Each passed alone, both before the first write, and the two went under the floor.
    fb = _under_the_floor(salv, monkeypatch, 5 + 3_000_000 / 2**30)
    wt = salv.make("heavy")
    (wt / "blob.bin").write_bytes(os.urandom(2_000_000))
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "big")
    git(wt, "rm", "-q", "blob.bin")
    git(wt, "commit", "-qm", "gone from the tree, still in its history")
    (wt / "new.bin").write_bytes(os.urandom(2_000_000))
    out = _run(salv)
    assert wt.exists() and "5 GB floor" in out["kept"][real(wt)] and list(fb.iterdir()) == []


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
    assert list(fb.iterdir()) == []


def test_a_pr_ref_written_by_hand_is_no_proof(env):
    """pr-review-agent.sh writes refs/remotes/pr/<N> itself. GitHub is asked, not the ref."""
    wt = _review_tree(env, 12)
    git(env.tmp / "origin.git", "update-ref", "-d", "refs/pull/12/head")
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    _gh_has_no_commit(env)
    out = _run(env)
    assert wt.exists() and mod.NOWHERE in out["kept"][real(wt)]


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
    assert _saved_ref(salv, head)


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
        # `readme` is README on macOS. On a disk that tells them apart it is not in the row's
        # commit, so there is nothing to remove (red on GitHub's Linux only, 2026-12-23).
        (back / rel).unlink(missing_ok=True)
        if not list((back / rel).parent.iterdir()):
            (back / rel).parent.rmdir()
    line = " ".join(re.search(r"`(python3 -c.*?)`", mod.__doc__, re.S).group(1).split())
    cmd = line.replace("<files_tar>", row["files_tar"]).replace("<path>", str(back))
    subprocess.run(cmd, shell=True, check=True)
    assert want == {str(p.relative_to(back)): os.readlink(p) if p.is_symlink() else p.read_text()
                    for p in back.rglob("*") if p.name != ".git" and (p.is_symlink() or p.is_file())}


def test_a_private_ref_to_a_file_keeps_the_tree(salv):
    wt = salv.make("done", merged=True)
    (salv.tmp / "blob").write_text("only here\n")
    git(wt, "update-ref", "refs/worktree/keep", git(wt, "hash-object", "-w", str(salv.tmp / "blob")))
    out = _run(salv)
    assert wt.exists() and "a private ref to a file" in out["kept"][real(wt)]


def test_a_commit_only_a_private_tag_leads_to_is_saved(salv):
    # Round 3: `cat-file` said "tag", the check looked for "commit", and the tree went
    # without a line about it.
    wt = salv.make("done", merged=True)
    lone = git(wt, "commit-tree", "-m", NEEDLE, "HEAD^{tree}")
    tag = f"object {lone}\ntype commit\ntag t\ntagger t <t@example.com> 1 +0000\n\nt\n"
    made = subprocess.run(["git", "-C", str(wt), "mktag"], input=tag, text=True,
                          capture_output=True, check=True).stdout.strip()
    git(wt, "update-ref", "refs/worktree/t", made)
    assert _run(salv)["removed"] == [real(wt)] and _saved_ref(salv, lone)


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
        assert out["removed"] == [real(wt)] and _saved_ref(salv, head)
    else:
        assert wt.exists() and mod.COMMIT_LOOKUP_FAILED in out["kept"][real(wt)]


def test_a_tree_of_a_repo_that_moved_is_not_archived_as_lost(salv):
    wt = salv.make("done")
    (wt / "a.txt").write_text("staged\n")
    git(wt, "add", ".")
    salv.primary.rename(salv.primary.parent / "renamed")
    out = _run(salv)
    assert mod.MOVED in out["kept"][real(wt)] and _tars(salv.dest) == []


@pytest.mark.parametrize("name", ["caf\u00e9", "a\tb", "a\\b"])
def test_a_name_lsof_writes_in_code_keeps_its_tree(salv, name):
    """lsof prints these as an escape code, so a process in the tree was not seen in it."""
    wt = salv.make("plain", merged=True)
    odd = wt.parent / name
    git(salv.primary, "worktree", "move", str(wt), str(odd))
    assert _run(salv)["kept"][real(odd)] == mod.ODD_PATH and odd.exists()


@pytest.mark.parametrize("name", ["with space", "a'b", "a[1]~x"])
def test_a_plain_name_is_no_reason_to_keep(salv, name):
    wt = salv.make("plain", merged=True)
    git(salv.primary, "worktree", "move", str(wt), str(wt.parent / name))
    assert _run(salv)["removed"] == [real(wt.parent / name)]


def test_one_slow_git_call_does_not_end_the_run(salv, monkeypatch):
    slow, quick = salv.make("slow", merged=True), salv.make("quick", merged=True)
    salv.cfg["ticket_team"] = "ASK"
    true = mod._git

    def git_(cwd, *args, **k):
        if os.path.realpath(cwd) == real(slow):
            raise subprocess.TimeoutExpired("git", 60)
        return true(cwd, *args, **k)
    monkeypatch.setattr(mod, "_git", git_)
    out = _run(salv)
    assert out["removed"] == [real(quick)] and "check failed" in out["kept"][real(slow)]

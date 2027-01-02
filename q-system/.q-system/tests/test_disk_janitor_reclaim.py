"""ASK-4234: the disk janitor reclaims what actually filled the disk.

Every case runs the real script against a temp HOME / TMPBASE / CLAUDETMP, so it
can never touch a live path (fable-discipline). Measured 2026-11-18: six
leaked consulting verify.sh staged snapshots (tmp.*/wt, 466 MB each, 2.8 GB)
sat under the 7-day tmp-mktemp-shell age gate while a commit needed 5 GiB free,
and review-scratch run./ctx. dirs held 0.6 GB that no rule covered.

Holds memory note clear-disk-routine (founder 2026-11-19, "clear space on the
disk. we have done this a million times"): the janitor and its floor job are that
routine, run by code instead of by hand (ASK-7149).
"""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import pytest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "disk_janitor.py")


def git(*a, cwd=None):
    # A commit starts git's own upkeep in the background, which writes into .git after age() made the
    # folder old: "skip-young" on a slow machine, PR 1728's first run (ASK-7562).
    return subprocess.run(["git", "-c", "maintenance.auto=false"] + list(a), cwd=cwd, check=True, capture_output=True, text=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")).stdout.strip()


def age(path, hours):
    t = time.time() - hours * 3600
    for root, dirs, files in os.walk(path, followlinks=False):
        for n in dirs + files:
            try:
                os.utime(os.path.join(root, n), (t, t), follow_symlinks=False)
            except OSError:
                pass
    os.utime(path, (t, t), follow_symlinks=False)


class Env(object):
    def __init__(self):
        self.td = tempfile.TemporaryDirectory()
        base = os.path.realpath(self.td.name)
        self.home = os.path.join(base, "home")
        self.tmpbase = os.path.join(base, "var")
        self.claude = os.path.join(base, "claude-tmp")
        self.T = os.path.join(self.tmpbase, "T")
        self.systmp = os.path.join(base, "private-tmp")   # ASK-7790: stands in for /private/tmp
        os.makedirs(self.systmp)
        for d in (self.home, self.T, self.claude, os.path.join(self.home, ".config", "kipi")):
            os.makedirs(d)
        self.repo = os.path.join(base, "repo")
        os.makedirs(self.repo)
        git("init", "-q", "-b", "main", cwd=self.repo)
        with open(os.path.join(self.repo, "a.txt"), "w") as fh:
            fh.write("x")
        git("add", ".", cwd=self.repo)
        git("commit", "-qm", "c", cwd=self.repo)

    def snapshot(self, name, hours):
        """What verify.sh leaves behind: mktemp -d with a detached worktree at wt/."""
        d = os.path.join(self.T, name)
        os.makedirs(d)
        git("worktree", "add", "-q", "--detach", os.path.join(d, "wt"), "HEAD", cwd=self.repo)
        with open(os.path.join(d, "verify-select-plugin"), "w") as fh:
            fh.write("x")
        age(d, hours)
        return d

    def run(self, rules, live=()):
        env = dict(os.environ, JANITOR_HOME=self.home, JANITOR_TMPBASE=self.tmpbase,
                   JANITOR_SYSTMP=self.systmp,
                   JANITOR_CLAUDETMP=self.claude, JANITOR_LIVE=json.dumps(None if live is None else list(live)),
                   JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100", JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1")
        r = subprocess.run([sys.executable, SCRIPT, "--apply", "--rules", rules, "--json"],
                           capture_output=True, text=True, env=env, timeout=120)
        return r

    def worktrees(self):
        return subprocess.run(["git", "-C", self.repo, "worktree", "list"], capture_output=True,
                              text=True).stdout


class StagedSnapshots(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def test_week_old_snapshot_is_pruned_not_orphaned(self):
        # codex PR 841 P2: tmp-mktemp-shell (7 d) used to win and leave .git/worktrees behind.
        d = self.e.snapshot("tmp.WeekOld1234", hours=24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        self.assertNotIn("tmp.WeekOld1234", self.e.worktrees())
        self.assertFalse(os.path.exists(os.path.join(self.e.repo, ".git", "worktrees", "wt")),
                         "registration must be pruned")


class ReviewScratch(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.base = os.path.join(self.e.home, ".config", "kipi", "review-scratch")
        os.makedirs(self.base)

    def mk(self, name, hours, locked=False):
        d = os.path.join(self.base, name)
        os.makedirs(os.path.join(d, "sub", ".claims"))
        with open(os.path.join(d, "sub", ".claims", "f"), "w") as fh:
            fh.write("x")
        if locked:
            os.chmod(os.path.join(d, "sub", ".claims"), 0)
        age(d, hours)
        return d

    def test_old_run_and_ctx_dirs_go_young_and_hand_dirs_stay(self):
        old_run = self.mk("run.AbC123", 30)
        old_ctx = self.mk("ctx.XyZ789", 30)
        young = self.mk("run.Young1", 2)
        hand = self.mk("sana344", 300)
        r = self.e.run("review-scratch-runs")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(old_run))
        self.assertFalse(os.path.exists(old_ctx))
        self.assertTrue(os.path.exists(young), "a running review owns it")
        self.assertTrue(os.path.exists(hand), "hand-made dirs are not run dirs")

    def test_mode_000_subdir_does_not_block_removal(self):
        # Measured: run.qAyFXZ/.../.claims was mode 000 and `du` hit Permission denied.
        d = self.mk("run.Locked12", 30, locked=True)
        r = self.e.run("review-scratch-runs")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        summary = json.loads(r.stdout)
        self.assertEqual(summary.get("errors"), 0)

    def test_mode_000_target_itself_is_removed(self):
        d = self.mk("run.TopLock12", 30)
        age(d, 30)
        os.chmod(d, 0)
        r = self.e.run("review-scratch-runs")
        self.assertFalse(os.path.exists(d))
        self.assertEqual(json.loads(r.stdout).get("errors"), 0)

    def wip(self):
        base = os.path.join(self.e.home, ".config", "kipi", "worktrees")
        os.makedirs(base)
        d = os.path.join(base, "wip")
        git("worktree", "add", "-q", "--detach", d, "HEAD", cwd=self.e.repo)
        return d

    def test_git_gated_mode_000_checkout_is_skipped_not_errored(self):
        # PR 841 round 4, finding 2: a mode-000 git-gated target errored and paged on
        # every run forever. The gate cannot read it, so it is a skip, and quiet.
        d = self.wip()
        with open(os.path.join(d, "unsaved.txt"), "w") as fh:
            fh.write("work")
        age(d, 24 * 40)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        r = self.e.run("kipi-worktrees")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        summary = json.loads(r.stdout)
        self.assertEqual(summary.get("errors"), 0, "unreadable is a keep, not a page")
        self.assertEqual(summary["rules"]["kipi-worktrees"].get("skip-unreadable"), 1)
        os.chmod(d, 0o700)
        self.assertTrue(os.path.exists(os.path.join(d, "unsaved.txt")))

    def test_unreadable_subdir_is_not_read_as_clean(self):
        # PR 841 round 4, finding 1: git status exits 0 with empty stdout and puts
        # "Permission denied" on stderr when a subdir is mode 000, so git_state said
        # clean and rmtree destroyed every readable file of a worktree with work in it.
        d = self.wip()
        os.makedirs(os.path.join(d, "sub"))
        with open(os.path.join(d, "sub", "unsaved.txt"), "w") as fh:
            fh.write("UNSAVED WORK")
        age(d, 24 * 40)
        os.chmod(os.path.join(d, "sub"), 0)
        self.addCleanup(os.chmod, os.path.join(d, "sub"), 0o700)
        r = self.e.run("kipi-worktrees")
        summary = json.loads(r.stdout)
        self.assertEqual(summary.get("errors"), 0, r.stdout)
        self.assertEqual(summary["rules"]["kipi-worktrees"].get("skip-git-error"), 1, r.stdout)
        self.assertTrue(os.path.exists(os.path.join(d, "a.txt")), "nothing readable was removed either")
        os.chmod(os.path.join(d, "sub"), 0o700)
        self.assertTrue(os.path.exists(os.path.join(d, "sub", "unsaved.txt")))

    def test_run_dir_held_by_a_live_process_is_kept(self):
        d = self.mk("run.Live1234", 30)
        self.e.run("review-scratch-runs", live=[os.path.join(d, "sub")])
        self.assertTrue(os.path.exists(d))


# Birth time, F_LOG2PHYS_EXT and `cp -c` are macOS/APFS only; the janitor runs on
# the Mac mini, and CI is Linux (verify run 44414270275: no st_birthtime). On a
# platform without birth time the gate keeps every clone (skip-procs-unknown).
@pytest.mark.mac_only  # no GitHub check can run it, so the commit does (ASK-7719)
@unittest.skipUnless(sys.platform == "darwin", "APFS clone mechanics are macOS only")
class ChromeCodeSignClones(unittest.TestCase):
    """ASK-3976. Chrome makes X/<bundle-id>.code_sign_clone/code_sign_clone.<rand>
    at every launch and leaks it when the launch is killed. The old rule targeted
    the parent folder, which always holds the live clone, so it never fired
    (skip open files every day since 2026-09-29). Each clone's main binary is a
    hardlink of the app's, so lsof +D shows an open file in every clone; liveness
    is read from birth time instead: a clone born within seconds of a running main
    process's start is that process's clone."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.parent = os.path.join(self.e.tmpbase, "X", "com.google.Chrome.code_sign_clone")
        os.makedirs(self.parent)
        app = os.path.join(self.e.td.name, "Apps", "Google Chrome.app", "Contents")
        os.makedirs(os.path.join(app, "MacOS"))
        with open(os.path.join(app, "Info.plist"), "wb") as fh:
            import plistlib
            plistlib.dump({"CFBundleIdentifier": "com.google.Chrome"}, fh)
        self.exe = os.path.join(app, "MacOS", "Google Chrome")

    def clone(self, name, hours_ago=0.0):
        d = os.path.join(self.parent, name)
        os.makedirs(os.path.join(d, "Google Chrome.app.bundle", "Contents", "MacOS"))
        with open(os.path.join(d, "Google Chrome.app.bundle", "Contents", "MacOS", "Google Chrome"), "w") as fh:
            fh.write("bin")
        if hours_ago:
            # APFS moves the birth time back when mtime is set before it.
            age(d, hours_ago)
        born = os.stat(d).st_birthtime
        if hours_ago:
            self.assertLess(born, time.time() - hours_ago * 3600 + 60, "fixture could not age the birth time")
        return d, born

    def run_clones(self, procs):
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_CLAUDETMP=self.e.claude, JANITOR_LIVE="[]", JANITOR_NO_NOTIFY="1",
                   JANITOR_FREE_GB="100", JANITOR_NO_UV="1", JANITOR_NOW=str(time.time() + 2 * 3600),
                   JANITOR_PROCS=json.dumps(procs), JANITOR_APPS=os.path.join(self.e.td.name, "Apps"))
        r = subprocess.run([sys.executable, SCRIPT, "--apply", "--rules", "chrome-code-sign-clone", "--json"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return json.loads(r.stdout)

    def test_orphan_goes_and_the_live_clone_stays(self):
        live, born = self.clone("code_sign_clone.LowSzi")
        orphan, _ = self.clone("code_sign_clone.jx3zJL", hours_ago=12)
        # Measured: LowSzi born 11:10:54, its Chrome (pid 43484) started 11:10:53.
        s = self.run_clones([{"start": born - 1, "exe": self.exe}])
        self.assertTrue(os.path.exists(live), "the running Chrome's clone must stay")
        self.assertFalse(os.path.exists(orphan), "a clone no running Chrome owns is an orphan")
        self.assertEqual(s["rules"]["chrome-code-sign-clone"].get("skip-live-clone"), 1, s)

    def test_parent_folder_is_never_the_target(self):
        self.clone("code_sign_clone.AAAAAA")
        self.run_clones([])
        self.assertTrue(os.path.isdir(self.parent), "only the code_sign_clone.* children are targets")

    def test_live_main_with_no_clone_born_at_its_start_keeps_every_clone(self):
        # Negative control: a running Chrome whose clone cannot be told apart.
        a, born = self.clone("code_sign_clone.AAAAAA")
        b, _ = self.clone("code_sign_clone.BBBBBB", hours_ago=12)
        s = self.run_clones([{"start": born - 3600, "exe": self.exe}])
        self.assertTrue(os.path.exists(a) and os.path.exists(b), s)

    def test_unreadable_process_table_keeps_every_clone(self):
        a, _ = self.clone("code_sign_clone.AAAAAA")
        s = self.run_clones(None)
        self.assertTrue(os.path.exists(a), s)

    def framework(self, clone_dir, how):
        """A 2 MB framework in the installed app, put into the clone by APFS
        clonefile (cp -c, what Chrome does) or by a real copy (what an app update
        leaves an orphan holding)."""
        rel = os.path.join("Contents", "Frameworks", "F.framework", "F")
        src = os.path.join(self.e.td.name, "Apps", "Google Chrome.app", rel)
        if not os.path.exists(src):
            os.makedirs(os.path.dirname(src))
            with open(src, "wb") as fh:
                fh.write(os.urandom(2 << 20))
        dst = os.path.join(clone_dir, "Google Chrome.app.bundle", rel)
        os.makedirs(os.path.dirname(dst))
        subprocess.run(["cp", "-c" if how == "clone" else "-X", src, dst], check=True)

    def test_clone_sharing_the_apps_blocks_counts_zero_freed(self):
        shared, _ = self.clone("code_sign_clone.Shared", hours_ago=12)
        self.framework(shared, "clone")
        s = self.run_clones([])
        self.assertFalse(os.path.exists(shared))
        self.assertEqual(s["bytes"], 0, "a clone of the app frees about nothing")
        self.assertGreater(s["shared_bytes_not_freed"]["chrome-code-sign-clone"], 2 << 20 - 1)

    def test_clone_that_owns_its_blocks_counts_as_freed(self):
        # Negative control for the probe: after an update the orphan's blocks are its own.
        owned, _ = self.clone("code_sign_clone.Owned1", hours_ago=12)
        self.framework(owned, "copy")
        s = self.run_clones([])
        self.assertFalse(os.path.exists(owned))
        self.assertGreaterEqual(s["bytes"], 2 << 20)
        self.assertEqual(s["shared_bytes_not_freed"], {})

    def test_helper_processes_are_not_main_processes(self):
        # A helper started at an orphan's birth must not make it look live, and a
        # helper with no clone must not freeze the rule.
        a, born = self.clone("code_sign_clone.AAAAAA")
        helper = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(self.exe))), "Contents",
                              "Frameworks", "X.framework", "Helpers", "Google Chrome Helper.app",
                              "Contents", "MacOS", "Google Chrome Helper")
        # Real helpers carry com.google.Chrome.helper; give this one the main id so
        # the test pins the structural exclusion, not the id difference.
        hplist = os.path.join(os.path.dirname(os.path.dirname(helper)), "Info.plist")
        os.makedirs(os.path.dirname(helper))
        with open(hplist, "wb") as fh:
            import plistlib
            plistlib.dump({"CFBundleIdentifier": "com.google.Chrome"}, fh)
        self.run_clones([{"start": born - 1, "exe": helper}])
        self.assertFalse(os.path.exists(a))

    # PR 849 review, finding 1 (major): the gate failed open. A running Chrome it
    # could not resolve left `starts` empty, and an empty `starts` deleted every clone.
    def test_running_chrome_with_unreadable_plist_keeps_every_clone(self):
        live, born = self.clone("code_sign_clone.LiveLv")
        orphan, _ = self.clone("code_sign_clone.Orphan", hours_ago=12)
        plist = os.path.join(os.path.dirname(os.path.dirname(self.exe)), "Info.plist")
        os.chmod(plist, 0)
        self.addCleanup(os.chmod, plist, 0o600)
        s = self.run_clones([{"start": born - 1, "exe": self.exe}])
        self.assertTrue(os.path.exists(live), s)
        self.assertTrue(os.path.exists(orphan), "unknown owner means keep, not delete: %s" % s)

    def test_running_app_whose_bundle_id_differs_from_the_folder_keeps_every_clone(self):
        live, born = self.clone("code_sign_clone.LiveLv")
        orphan, _ = self.clone("code_sign_clone.Orphan", hours_ago=12)
        import plistlib
        with open(os.path.join(os.path.dirname(os.path.dirname(self.exe)), "Info.plist"), "wb") as fh:
            plistlib.dump({"CFBundleIdentifier": "com.google.Chrome.beta"}, fh)
        s = self.run_clones([{"start": born - 1, "exe": self.exe}])
        self.assertTrue(os.path.exists(live) and os.path.exists(orphan), s)

    def test_unlistable_clone_folder_is_a_skip_not_a_crash(self):
        # Finding 6: os.listdir(parent) was unguarded. run_rule's own listdir would
        # skip an unreadable parent, so the race (folder gone mid-run) is hit directly.
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import disk_janitor as dj
        a, born = self.clone("code_sign_clone.AAAAAA")
        ctx = type("C", (), {})()
        ctx.processes = lambda: [(born + 1000, self.exe)]
        ctx.bundle_cache = {}
        real_listdir = os.listdir

        def flaky(p):
            if p == self.parent:
                raise PermissionError(13, "Permission denied", p)
            return real_listdir(p)
        dj.os.listdir = flaky
        try:
            verdict = dj.clone_live_gate(ctx, a)
        finally:
            dj.os.listdir = real_listdir
        self.assertEqual(verdict[0], "skip-procs-unknown", verdict)


class GitGatedRulesKeepWhatGitCannotVouchFor(unittest.TestCase):
    """PR 849 review, findings 2 and 3."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.base = os.path.join(self.e.home, ".config", "kipi", "worktrees")
        os.makedirs(self.base)
        with open(os.path.join(self.e.repo, ".git", "info", "exclude"), "a") as fh:
            fh.write(".env\n__pycache__/\n")

    def wt(self, name):
        d = os.path.join(self.base, name)
        git("worktree", "add", "-q", "--detach", d, "HEAD", cwd=self.e.repo)
        return d

    def test_old_plain_folder_under_a_worktree_parent_survives(self):
        d = os.path.join(self.base, "notes")
        os.makedirs(d)
        with open(os.path.join(d, "draft.md"), "w") as fh:
            fh.write("only copy")
        age(d, 24 * 40)
        r = self.e.run("kipi-worktrees")
        self.assertTrue(os.path.exists(os.path.join(d, "draft.md")), r.stdout)
        self.assertEqual(json.loads(r.stdout)["rules"]["kipi-worktrees"].get("skip-not-a-repo"), 1)

    def test_dangling_dot_git_symlink_is_not_read_as_no_repo(self):
        d = os.path.join(self.base, "dangling")
        os.makedirs(d)
        os.symlink(os.path.join(self.e.td.name, "gone"), os.path.join(d, ".git"))
        with open(os.path.join(d, "work.txt"), "w") as fh:
            fh.write("x")
        age(d, 24 * 40)
        self.e.run("kipi-worktrees")
        self.assertTrue(os.path.exists(os.path.join(d, "work.txt")))

    def test_clean_worktree_with_an_ignored_env_file_survives(self):
        d = self.wt("withenv")
        with open(os.path.join(d, ".env"), "w") as fh:
            fh.write("TOKEN=local-only")
        age(d, 24 * 40)
        r = self.e.run("kipi-worktrees")
        self.assertTrue(os.path.exists(os.path.join(d, ".env")), r.stdout)

    def test_worktree_with_only_bytecode_caches_still_goes(self):
        # Control: without this exemption every tree that ran a test is kept forever.
        d = self.wt("pyc")
        os.makedirs(os.path.join(d, "__pycache__"))
        with open(os.path.join(d, "__pycache__", "a.cpython-39.pyc"), "w") as fh:
            fh.write("x")
        age(d, 24 * 40)
        r = self.e.run("kipi-worktrees")
        self.assertFalse(os.path.exists(d), r.stdout)


class CensusFailure(unittest.TestCase):
    """PR 849 review, finding 4: lsof failing left an empty census, and only the
    session rule checked live_ok."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def test_short_age_rule_is_skipped_when_lsof_failed(self):
        d = self.e.snapshot("tmp.CensusGone1", hours=24 * 8)
        r = self.e.run("tmp-mktemp-shell", live=None)
        self.assertTrue(os.path.exists(d), r.stdout)
        self.assertEqual(json.loads(r.stdout)["rules"]["tmp-mktemp-shell"].get("skip-census-unknown"), 1)

    def test_day_old_rule_without_a_gate_still_runs(self):
        # Control: the age gate alone bounds a rule of a day or more.
        d = os.path.join(self.e.T, "tmpabcdef12")
        os.makedirs(d)
        age(d, 24 * 3)
        r = self.e.run("tmp-mkdtemp", live=None)
        self.assertFalse(os.path.exists(d), r.stdout)


class MktempShellKeepsParkedWork(unittest.TestCase):
    """ASK-5443: tmp-mktemp-shell had no git gate. The trees tmp-verify-staged keeps
    (skip-not-snapshot) fell through to it at day 7 and were rmtree'd, uncommitted
    work included."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def parked(self, name, detach=True):
        d = os.path.join(self.e.T, name)
        os.makedirs(d)
        wt = os.path.join(d, "wt")
        if detach:
            git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=self.e.repo)
        else:
            git("worktree", "add", "-q", "-b", "agent-" + name, wt, cwd=self.e.repo)
        return d, wt

    def test_parked_worktree_with_uncommitted_file_survives(self):
        d, wt = self.parked("tmp.Dirty12345")
        with open(os.path.join(wt, "work.txt"), "w") as fh:
            fh.write("uncommitted")
        age(d, 24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(os.path.join(wt, "work.txt")), r.stdout)

    def test_dirty_checkout_at_the_top_level_survives(self):
        d = os.path.join(self.e.T, "tmp.TopDirty123")
        git("clone", "-q", self.e.repo, d)
        with open(os.path.join(d, "a.txt"), "w") as fh:
            fh.write("edited")
        age(d, 24 * 10)
        self.e.run("tmp-mktemp-shell")
        self.assertTrue(os.path.exists(d))

    def test_ignored_file_counts_as_work(self):
        d, wt = self.parked("tmp.Ignored123")
        with open(os.path.join(wt, ".gitignore"), "w") as fh:
            fh.write("secret.env\n")
        git("add", ".gitignore", cwd=wt)
        git("commit", "-qm", "ignore", cwd=wt)
        with open(os.path.join(wt, "secret.env"), "w") as fh:
            fh.write("k=v")
        age(d, 24 * 10)
        self.e.run("tmp-mktemp-shell")
        self.assertTrue(os.path.exists(os.path.join(wt, "secret.env")))

    def test_detached_commit_on_no_ref_survives(self):
        d, wt = self.parked("tmp.NoRef12345")
        git("commit", "-q", "--allow-empty", "-m", "only copy", cwd=wt)
        age(d, 24 * 10)
        self.e.run("tmp-mktemp-shell")
        self.assertTrue(os.path.exists(d), "a commit on no ref may be the only copy")

    def test_clean_branch_worktree_goes_and_is_pruned(self):
        d, wt = self.parked("tmp.CleanBr123", detach=False)
        age(d, 24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d), r.stdout)
        self.assertNotIn("tmp.CleanBr123", self.e.worktrees(), "registration must be pruned")

    def standalone(self, name):
        # PR 853 review: a standalone clone (.git is a dir) holds its branches itself.
        # Unlike a linked worktree, "on a branch" does not mean the commits live elsewhere.
        d = os.path.join(self.e.T, name)
        os.makedirs(d)
        cl = os.path.join(d, "wt")
        git("clone", "-q", self.e.repo, cl)
        return d, cl

    def test_standalone_clone_with_unpushed_branch_survives(self):
        d, cl = self.standalone("tmp.Unpushed12")
        git("checkout", "-q", "-b", "agent-local", "--track", "origin/main", cwd=cl)
        git("commit", "-q", "--allow-empty", "-m", "only copy", cwd=cl)
        age(d, 24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(d), "an unpushed local branch may be the only copy: " + r.stdout)

    def test_standalone_clone_with_branch_lacking_upstream_survives(self):
        d, cl = self.standalone("tmp.NoUpstr123")
        git("checkout", "-q", "-b", "agent-local", cwd=cl)
        age(d, 24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(d), "a branch with no upstream cannot be shown pushed: " + r.stdout)

    def test_standalone_clone_fully_pushed_still_goes(self):
        # Control: the clone gate must not keep every clone. main tracks origin/main,
        # not ahead. A second synced branch is named "ahead-synced" so a gate that
        # matches the whole line instead of the track field fails here.
        d, cl = self.standalone("tmp.Synced1234")
        git("branch", "-q", "--track", "ahead-synced", "origin/main", cwd=cl)
        age(d, 24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d), r.stdout)

    def test_plain_old_mktemp_dir_without_git_still_goes(self):
        # Negative control: the gate must not turn the rule into a keep-everything.
        d = os.path.join(self.e.T, "tmp.Plain12345")
        os.makedirs(os.path.join(d, "sub"))
        with open(os.path.join(d, "sub", "f.txt"), "w") as fh:
            fh.write("x")
        age(d, 24 * 10)
        r = self.e.run("tmp-mktemp-shell")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d), r.stdout)


class PsParser(unittest.TestCase):
    """PR 849 review, finding 7: every Chrome test injected JANITOR_PROCS, so the
    real ps parser was never run. The fixture is real ps output; read its
    provenance field."""

    def setUp(self):
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import disk_janitor
        self.dj = disk_janitor
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                               "ps-lstart-comm-2026-11-18.json")) as fh:
            self.fx = json.load(fh)

    def test_parses_every_captured_line(self):
        procs = self.dj.parse_ps_lstart(self.fx["stdout"])
        self.assertIsNotNone(procs)
        self.assertEqual(len(procs), len(self.fx["stdout"].splitlines()))

    def test_paths_with_spaces_and_start_times_survive(self):
        procs = self.dj.parse_ps_lstart(self.fx["stdout"])
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        starts = sorted(s for s, exe in procs if exe == chrome)
        want = sorted(time.mktime(time.strptime(t, "%a %b %d %H:%M:%S %Y"))
                      for t in ("Wed Nov 18 11:10:53 2026", "Wed Nov 18 15:03:29 2026"))
        self.assertEqual(starts, want)
        mains = [exe for _s, exe in procs if self.dj.MAIN_EXE_RE.match(exe)
                 and "/Contents/" not in self.dj.MAIN_EXE_RE.match(exe).group(1)]
        self.assertEqual(mains.count(chrome), 2)
        self.assertFalse(any("Helper" in m for m in mains), "helpers are not main processes")

    def test_a_line_with_an_unparseable_date_makes_the_table_unknown(self):
        bad = self.fx["stdout"] + "Xyz Nov 18 11:10:53 2026     /bin/x\n"
        self.assertIsNone(self.dj.parse_ps_lstart(bad))


class OneDiskFloor(unittest.TestCase):
    """ASK-5453: one floor for the fleet, and an exhausted alert that names a next step."""

    def setUp(self):
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import disk_janitor
        self.dj = disk_janitor
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "worktree_disk_floor", os.path.join(os.path.dirname(SCRIPT), "worktree-disk-floor.py"))
        self.wdf = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.wdf)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-r", "--", self.tmp]))

    def _with_reaper_floor(self, value):
        cfg = os.path.join(self.tmp, "reaper.json")
        with open(cfg, "w") as fh:
            json.dump({"refuse_worktree_below_gb": value}, fh)
        old = os.environ.get("KIPI_WORKTREE_REAPER_CONFIG")
        os.environ["KIPI_WORKTREE_REAPER_CONFIG"] = cfg
        self.addCleanup(lambda: os.environ.pop("KIPI_WORKTREE_REAPER_CONFIG", None)
                        if old is None else os.environ.__setitem__("KIPI_WORKTREE_REAPER_CONFIG", old))

    def test_janitor_floor_is_the_refuse_floor(self):
        for value in (7, 13.5):
            self._with_reaper_floor(value)
            reaper = self.wdf._reaper()
            self.assertEqual(self.dj.floor_gb(), self.wdf.floor_of(reaper.load_config(), reaper)[0])
            self.assertEqual(self.dj.floor_gb(), float(value))

    def test_janitor_escalates_below_the_reaper_warning_never_at_it(self):
        """PR #1169 round 2: on the 10 GB alarm tier both detectors filed daily."""
        os.environ.pop("KIPI_WORKTREE_REAPER_CONFIG", None)
        cfg = self.wdf._reaper().load_config()
        self.assertLess(self.dj.floor_gb(), float(cfg["alarm_below_gb"]))

    def _deployed_copy_floor(self, with_src):
        """The launchd shape: a lone copy of disk_janitor.py, run by /usr/bin/python3 -I."""
        dep = os.path.join(self.tmp, "deployed-%s" % with_src)
        os.makedirs(dep)
        subprocess.run(["cp", SCRIPT, dep], check=True)
        if with_src:
            with open(os.path.join(dep, "disk_janitor.py.src"), "w") as fh:
                fh.write(os.path.dirname(os.path.abspath(SCRIPT)) + "\n")
        cfg = os.path.join(self.tmp, "reaper13.json")
        with open(cfg, "w") as fh:
            json.dump({"refuse_worktree_below_gb": 13}, fh)
        env = dict(os.environ, KIPI_WORKTREE_REAPER_CONFIG=cfg)
        r = subprocess.run([sys.executable, "-I", "-c",
                            "import sys;sys.path.insert(0,sys.argv[1]);import disk_janitor as d;"
                            "print(d.floor_gb())", dep],
                           capture_output=True, text=True, env=env)
        return r.stdout.strip(), r.stderr

    def test_deployed_copy_reads_the_floor_through_its_src_pointer(self):
        out, _ = self._deployed_copy_floor(with_src=True)
        self.assertEqual(out, "13.0")

    def test_deployed_copy_without_a_pointer_says_it_fell_back(self):
        out, err = self._deployed_copy_floor(with_src=False)
        self.assertEqual(out, "5.0")
        self.assertIn("floor read FAILED", err)

    def test_exhausted_alert_names_the_largest_dirs(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(home, "big"))
        os.makedirs(os.path.join(home, "small"))
        with open(os.path.join(home, "big", "blob"), "wb") as fh:
            fh.write(os.urandom(3 * 1024 * 1024))  # real blocks: du counts allocation
        msg = self.dj.exhausted_message(4.0, 5.0, home, min_gb=0.002)
        self.assertIn("~/big", msg)
        self.assertNotIn("~/small", msg)
        self.assertNotIn("real data", msg)

    def test_a_dir_out_of_time_is_named_not_dropped(self):
        home = os.path.join(self.tmp, "home2")
        os.makedirs(os.path.join(home, "slow"))
        parts = self.dj.largest_dirs(home, min_gb=0.0, total_s=0.0)
        self.assertEqual(parts, ["TIMEOUT slow"])


class FloorFilesNoTicket(unittest.TestCase):
    """Founder ruling 2026-12-21 (ASK-7790): "Never open a ticket on that stop".
    The real 2026-12-21 reading was "disk-floor: 4.9 GB free, floor 5 GB -> UNDER",
    and that day's low disk was macOS swap, which no ticket builder can free.
    An apply run under the floor, or under HARD_FLOOR_GB, logs and sends nothing
    to slack-notify.sh; a delete error, a defect a builder can fix, still does."""

    def setUp(self):
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import disk_janitor
        self.dj = disk_janitor
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-r", "--", self.tmp]))
        dirs = {}
        for k in ("home", "tmpbase", "claudetmp", "systmp", "repo"):
            dirs[k] = os.path.join(self.tmp, k)
            os.makedirs(dirs[k])
        scripts = os.path.join(dirs["repo"], "q-system", ".q-system", "scripts")
        os.makedirs(scripts)
        self.sent = os.path.join(self.tmp, "sent.txt")
        with open(os.path.join(scripts, "slack-notify.sh"), "w") as fh:
            fh.write('printf "%%s\\n" "$1" >> "%s"\n' % self.sent)
        env = {"JANITOR_HOME": dirs["home"], "JANITOR_TMPBASE": dirs["tmpbase"],
               "JANITOR_CLAUDETMP": dirs["claudetmp"], "JANITOR_SYSTMP": dirs["systmp"],
               "JANITOR_REPO": dirs["repo"], "JANITOR_NO_UV": "1"}
        for k, v in env.items():
            old = os.environ.get(k)
            os.environ[k] = v
            self.addCleanup(lambda k=k, old=old: os.environ.pop(k, None) if old is None
                            else os.environ.__setitem__(k, old))
        os.environ.pop("JANITOR_NO_NOTIFY", None)
        self.home = dirs["home"]

    def _apply(self, free, errors=0):
        import argparse
        orig_free, orig_rule = self.dj.free_gb, self.dj.run_rule
        self.dj.free_gb = lambda path: free

        def rule(ctx, r):
            for i in range(errors):
                ctx.fail(r.name, os.path.join(self.tmp, "home", "x%d" % i), "denied")
        self.dj.run_rule = rule
        try:
            args = argparse.Namespace(floor_gb=5.0, opencode=False, json=False)
            with open(os.devnull, "w") as null:
                old = sys.stdout
                sys.stdout = null
                try:
                    self.dj.run_janitor("apply", [self.dj.RULES[0]], args)
                finally:
                    sys.stdout = old
        finally:
            self.dj.free_gb, self.dj.run_rule = orig_free, orig_rule
        sent = open(self.sent).read().splitlines() if os.path.exists(self.sent) else []
        with open(self.dj._log_path(self.home)) as fh:
            log = [json.loads(ln) for ln in fh if ln.strip()]
        return sent, log

    def test_under_the_floor_logs_and_files_no_ticket(self):
        sent, log = self._apply(4.9)
        self.assertEqual(sent, [], "the floor filed a ticket")
        self.assertTrue([r for r in log if r.get("action") == "exhausted"], log)

    def test_under_the_hard_floor_logs_and_pages_nothing(self):
        sent, log = self._apply(1.5)
        self.assertEqual(sent, [], "the hard floor paged")
        self.assertTrue([r for r in log if r.get("action") == "hard-floor"], log)

    def test_a_delete_error_still_reaches_sana(self):
        sent, _ = self._apply(40.0, errors=2)
        self.assertEqual(len(sent), 1, sent)
        self.assertIn("2 delete errors", sent[0])


class OpenCodeEventTrim(unittest.TestCase):
    """ASK-7844: the janitor trims OpenCode's append-only event log. Every db here
    is built by the test under a temp HOME; the live store is never opened."""

    NOW = 2000000000.0

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.dir = os.path.join(self.e.home, ".local", "share", "opencode")
        os.makedirs(self.dir)
        self.db = os.path.join(self.dir, "opencode.db")
        self.config({"opencode_vacuum_min_gb": 0.001})

    def config(self, data):
        with open(os.path.join(self.e.home, ".config", "kipi", "disk-janitor.json"), "w") as fh:
            json.dump(data, fh)

    def build(self, drop=None, workspace=False, share=False, no_messages=False, events=800):
        import sqlite3
        con = sqlite3.connect(self.db, isolation_level=None)
        con.execute("PRAGMA journal_mode=WAL")
        ddl = {"session": "id TEXT PRIMARY KEY, time_updated INTEGER",
               "event": "id TEXT PRIMARY KEY, aggregate_id TEXT, seq INTEGER, type TEXT, data TEXT",
               "event_sequence": "aggregate_id TEXT, seq INTEGER, owner_id TEXT",
               "message": "id TEXT, session_id TEXT, data TEXT",
               "part": "id TEXT, message_id TEXT, session_id TEXT, data TEXT",
               "workspace": "id TEXT", "session_share": "session_id TEXT, id TEXT"}
        for t, cols in ddl.items():
            if t != drop:
                con.execute("CREATE TABLE %s (%s)" % (t, cols))
        old_ms = int((self.NOW - 7 * 3600) * 1000)
        young_ms = int((self.NOW - 1 * 3600) * 1000)
        con.execute("INSERT INTO session VALUES ('old', ?), ('young', ?)", (old_ms, young_ms))
        blob = "x" * 2048
        for sid in ("old", "young"):
            con.execute("INSERT INTO event_sequence VALUES (?, 1, 'o')", (sid,))
            if not no_messages:
                con.execute("INSERT INTO message VALUES (?, ?, 'm')", ("m-" + sid, sid))
                con.execute("INSERT INTO part VALUES (?, ?, ?, 'p')", ("p-" + sid, "m-" + sid, sid))
            for i in range(events):
                con.execute("INSERT INTO event VALUES (?, ?, ?, 't', ?)", ("%s-%d" % (sid, i), sid, i, blob))
        if workspace and drop != "workspace":
            con.execute("INSERT INTO workspace VALUES ('w')")
        if share and drop != "session_share":
            con.execute("INSERT INTO session_share VALUES ('old', 's')")
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()

    def run_janitor(self, mode="--apply", live=(), free_gb="100", rules="opencode-events"):
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_CLAUDETMP=self.e.claude, JANITOR_NOW=str(self.NOW),
                   JANITOR_LIVE=json.dumps(None if live is None else list(live)),
                   JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB=free_gb, JANITOR_NO_OPENFILES="1",
                   JANITOR_NO_UV="1")
        r = subprocess.run([sys.executable, SCRIPT, mode, "--rules", rules],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def counts(self):
        import sqlite3
        con = sqlite3.connect("file:%s?mode=ro" % self.db, uri=True)
        try:
            ev = dict(con.execute("SELECT aggregate_id, count(*) FROM event GROUP BY aggregate_id"))
            other = dict((t, con.execute("SELECT count(*) FROM %s" % t).fetchone()[0])
                         for t in ("session", "message", "part", "event_sequence"))
            return ev, other
        finally:
            con.close()

    def test_idle_session_events_go_young_and_other_tables_stay(self):
        self.build()
        out = self.run_janitor()
        ev, other = self.counts()
        self.assertEqual(ev, {"young": 800}, out)
        self.assertEqual(other, {"session": 2, "message": 2, "part": 2, "event_sequence": 2})
        self.assertIn("deleted 800 event rows from 1 sessions idle over 6h", out)

    def test_idle_hours_come_from_config(self):
        self.build()
        self.config({"opencode_idle_hours": 8, "opencode_vacuum_min_gb": 0.001})
        self.run_janitor()
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_dry_prints_the_plan_and_deletes_nothing(self):
        self.build()
        out = self.run_janitor("--dry")
        self.assertIn("would delete 800 event rows from 1 sessions", out)
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_empty_message_table_refuses(self):
        self.build(no_messages=True)
        with sqlite3.connect(self.db) as con:
            con.execute("UPDATE session SET time_updated = -1 WHERE id = 'old'")
        out = self.run_janitor()
        self.assertIn("message or part is empty", out)
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_workspace_row_refuses(self):
        self.build(workspace=True)
        out = self.run_janitor()
        self.assertIn("refused: workspace or session_share", out)
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_session_share_row_refuses(self):
        self.build(share=True)
        out = self.run_janitor()
        self.assertIn("refused: workspace or session_share", out)
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_missing_db_is_a_skip_not_an_error(self):
        out = self.run_janitor()
        self.assertIn("opencode-events: skip, no db", out)
        self.assertFalse(os.path.exists(self.db))

    def test_unexpected_schema_is_a_skip(self):
        self.build(drop="session_share")
        out = self.run_janitor()
        self.assertIn("schema: session_share lacks", out)
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_busy_db_is_a_skip_not_an_error(self):
        import sqlite3
        self.build()
        holder = sqlite3.connect(self.db, isolation_level=None)
        holder.execute("BEGIN EXCLUSIVE")
        try:
            out = self.run_janitor()
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertIn("opencode-events: skip, sqlite:", out)
        self.assertEqual(self.counts()[0], {"old": 800, "young": 800})

    def test_large_freelist_is_vacuumed(self):
        self.build()
        size0 = os.path.getsize(self.db)
        out = self.run_janitor()
        self.assertIn("vacuumed", out)
        self.assertLess(os.path.getsize(self.db), size0)

    def test_small_freelist_is_not_vacuumed(self):
        self.build()
        self.config({"opencode_vacuum_min_gb": 1.0})
        out = self.run_janitor()
        self.assertIn("no vacuum (freelist", out)

    def test_no_vacuum_while_opencode_holds_the_db(self):
        self.build()
        out = self.run_janitor(live=[self.db + "-wal"])
        self.assertIn("an opencode process has the db open", out)
        self.assertEqual(self.counts()[0], {"young": 800})

    def test_no_vacuum_when_the_census_failed(self):
        self.build()
        out = self.run_janitor(live=None)
        self.assertIn("lsof census failed", out)

    def test_no_vacuum_when_the_rewrite_would_pass_the_fleets_stop(self):
        """ASK-7562: enough for the copy is not enough. The db here is a few MB, so just over
        the 5 GB stop covers the copy many times and still leaves less than the stop."""
        self.build()
        size0 = os.path.getsize(self.db)
        out = self.run_janitor(free_gb="5.0001")
        self.assertIn("must leave 5 GB free", out)
        self.assertEqual(os.path.getsize(self.db), size0)

    def test_the_rewrite_is_counted_twice(self):
        import re
        self.build()
        self.run_janitor(live=[self.db + "-wal"])       # trims, no rewrite: the file is as it was
        import sqlite3
        con = sqlite3.connect(self.db)
        page, pages, empty = [con.execute("PRAGMA " + n).fetchone()[0]
                              for n in ("page_size", "page_count", "freelist_count")]
        con.close()
        used = (pages - empty) * page / 1e9
        out = self.run_janitor(free_gb="%.9f" % (5 + 1.5 * used))
        self.assertIn("no vacuum (it writes", out)
        out = self.run_janitor(free_gb="%.9f" % (5 + 2.5 * used))
        self.assertIsNotNone(re.search(r"; vacuumed", out), out)

    def test_after_the_first_rewrite_empty_pages_go_back_in_steps(self):
        """With the db open in a builder and no room for a rewrite, as on most of 2026-12-24."""
        import sqlite3
        self.build()
        self.assertIn("vacuumed", self.run_janitor())
        con = sqlite3.connect(self.db)
        con.execute("UPDATE session SET time_updated = 0")
        con.commit()
        con.close()
        size1 = os.path.getsize(self.db)
        reader = sqlite3.connect(self.db)
        self.addCleanup(reader.close)
        reader.execute("SELECT count(*) FROM session").fetchone()
        out = self.run_janitor(live=[self.db + "-wal"], free_gb="5.0001")
        self.assertIn("in steps", out)
        self.assertNotIn("stopped", out)
        self.assertLess(os.path.getsize(self.db), size1)
        self.assertEqual(self.counts()[0], {})
        self.assertEqual(reader.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_the_steps_stop_while_a_reader_holds_the_wal(self):
        import sqlite3
        self.build()
        self.run_janitor()
        con = sqlite3.connect(self.db)
        con.execute("UPDATE session SET time_updated = 0")
        con.commit()
        con.close()
        reader = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM session").fetchone()
        out = self.run_janitor(live=[self.db + "-wal"])
        self.assertIn("stopped, a reader holds the WAL", out)

    def test_a_held_wal_does_not_grow_with_each_run(self):
        """Runs 2 and 3 once added 2.4 MB each and gave nothing back (PR 1728, first read)."""
        import sqlite3
        self.build(events=2500)
        self.run_janitor()
        con = sqlite3.connect(self.db)
        con.execute("UPDATE session SET time_updated = 0")
        con.commit()
        con.close()
        reader = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM session").fetchone()
        sizes = []
        for _ in range(3):
            self.assertIn("stopped, a reader holds the WAL", self.run_janitor(live=[self.db + "-wal"]))
            sizes.append(os.path.getsize(self.db + "-wal"))
        self.assertGreater(sizes[0], 0)
        self.assertEqual(sizes, sizes[:1] * 3)
        reader.execute("COMMIT")
        size = os.path.getsize(self.db)
        self.assertNotIn("stopped", self.run_janitor(live=[self.db + "-wal"]))
        self.assertLess(os.path.getsize(self.db), size)

    def test_the_steps_stop_when_the_time_of_the_run_is_over(self):
        """ASK-8351: one run gives back a part, and the next run goes on from there."""
        self.build(events=4000)
        self.run_janitor()
        con = sqlite3.connect(self.db)
        con.execute("UPDATE session SET time_updated = 0")
        con.commit()
        con.close()
        self.config({"opencode_vacuum_min_gb": 0.001, "opencode_seconds": 0})
        sizes = [os.path.getsize(self.db)]
        for _ in range(2):
            out = self.run_janitor()
            self.assertIn("stopped, the time for this run is over", out)
            sizes.append(os.path.getsize(self.db))
        self.assertGreater(sizes[0], sizes[1])
        self.assertGreater(sizes[1], sizes[2])
        self.config({"opencode_vacuum_min_gb": 0.001, "opencode_seconds": "soon"})
        out = self.run_janitor()
        self.assertIn("in steps", out)
        self.assertNotIn("stopped", out)

    def test_rows_a_killed_builder_left_in_the_wal_count_as_used(self):
        """The file's length misses them, so a rewrite was allowed without room (PR 1728, first read)."""
        import sqlite3
        self.build()
        subprocess.run([sys.executable, "-c", (
            "import os, sqlite3, sys\n"
            "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
            "c.execute('PRAGMA wal_autocheckpoint=0')\n"
            "c.execute('BEGIN')\n"
            "for i in range(6000):\n"
            "    c.execute('INSERT INTO event VALUES (?, ?, ?, ?, ?)', ('k%d' % i, 'young', i, 't', 'x' * 2048))\n"
            "c.execute('COMMIT')\n"
            "os._exit(0)\n"), self.db], check=True)
        main = os.path.getsize(self.db)
        self.assertGreater(os.path.getsize(self.db + "-wal"), 2 * main)
        out = self.run_janitor(free_gb="%.9f" % (5 + 3 * main / 1e9))     # room for the file, not for the rows
        self.assertIn("no vacuum (it writes", out)
        self.assertEqual(self.counts()[0], {"young": 6800})
        self.assertIn("; vacuumed", self.run_janitor(free_gb="6"))


def _load(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class OpenCodeChatTrim(unittest.TestCase):
    """ASK-8351: old chats go whole, and every row of a chat that stays is untouched."""
    NOW, setUp, config = OpenCodeEventTrim.NOW, OpenCodeEventTrim.setUp, OpenCodeEventTrim.config
    OLD, YOUNG = int((NOW - 8 * 86400) * 1000), int((NOW - 6 * 86400) * 1000)
    TABLES = ("part", "message", "todo", "session_context_epoch", "session_input", "session_message", "session_share")

    def run_janitor(self, *args, **kw):
        return OpenCodeEventTrim.run_janitor(self, *args, **dict({"rules": "opencode-chats"}, **kw))

    def sql(self, *lines):
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as con:
            return [con.execute(line).fetchall() for line in lines]

    def build(self, *chats, rows=1):
        ref = "session_id TEXT REFERENCES session(id), data TEXT"
        self.sql("PRAGMA auto_vacuum=INCREMENTAL", "PRAGMA journal_mode=WAL", "CREATE TABLE workspace (id TEXT)",
                 "CREATE TABLE session (id TEXT PRIMARY KEY, parent_id TEXT, directory TEXT, time_updated INTEGER)",
                 "CREATE TABLE event (aggregate_id TEXT, data TEXT)", "CREATE TABLE event_sequence (aggregate_id TEXT)",
                 *("CREATE TABLE %s (%s)" % (t, ref) for t in self.TABLES))
        with contextlib.closing(sqlite3.connect(self.db)) as con:
            for chat in chats:
                con.execute("INSERT INTO session VALUES (?, ?, ?, ?)", chat)
                con.execute("INSERT INTO event_sequence VALUES (?)", chat[:1])
                for t in ("event",) + self.TABLES[:-1]:
                    con.executemany("INSERT INTO %s VALUES (?, ?)" % t, [(chat[0], "x" * 2048)] * rows)
            con.commit()

    def rows(self):
        out = {}
        for t in ("event", "event_sequence", "session") + self.TABLES:
            for row in self.sql("SELECT * FROM %s" % t)[0]:
                out.setdefault(row[0], []).append((t, row))
        return out

    def stays(self, text, **kw):
        before = self.rows()
        out = self.run_janitor(**kw)
        self.assertIn("opencode-chats: skip, " + text, out)
        self.assertEqual(self.rows(), before)

    def test_old_families_go_and_every_other_row_stays(self):
        old, young, client = self.OLD, self.YOUNG, "/h/consulting/projects"
        go = [("old", None, "/w", old), ("p1", None, "/w", old), ("c1", "p1", "/w", old), ("lost", "gone", "/w", old)]
        stay = [("young", None, "/w", young), ("p2", None, "/w", old), ("c2", "p2", "/w", old), ("g2", "c2", "/w", young),
                ("p3", None, "/w", young), ("c3", "p3", "/w", old), ("client", None, client + "/acme/x", old),
                ("top", None, client, old), ("p4", None, client.upper() + "/acme", old), ("c4", "p4", "/w", old),
                ("nowhere", None, "", old), ("undated", None, "/w", None),
                ("loop1", "loop2", "/w", old), ("loop2", "loop1", "/w", young),
                ("s1", "away", "/w", old), ("s2", "away", "/w", young)]
        self.build(*go, *stay)
        before = self.rows()
        self.assertIn("would delete 4 of 20 chats", self.run_janitor("--dry"))
        self.assertEqual(self.rows(), before)
        self.assertIn("deleted 4 of 20 chats, no change in 7 days; kept 5 as old in client", self.run_janitor())
        self.assertEqual(self.rows(), dict((c[0], before[c[0]]) for c in stay))

    def test_what_cannot_be_judged_is_a_skip_and_nothing_goes(self):
        self.build(("old", None, "/w", self.OLD))
        self.stays("an opencode process has the db open", live=[self.db + "-wal"])
        self.stays("lsof failed", live=None)
        self.stays("0.50 GB free", free_gb="0.5")
        for table in ("new (session_id TEXT)", "new (chat TEXT REFERENCES SESSION(id))",
                      "new (part_id TEXT)", "new (m TEXT REFERENCES message(id))"):
            self.sql("CREATE TABLE " + table)
            self.stays("schema: not the known tables: new")
            self.sql("DROP TABLE new")
        self.sql("INSERT INTO workspace VALUES ('w')")
        self.stays("refused: workspace or session_share rows exist")
        self.sql("DELETE FROM workspace")
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            self.stays("sqlite: database is locked")
        self.assertIn("deleted 1 of 1", self.run_janitor())

    def test_space_goes_back_with_no_chat_due_and_when_no_message_is_left(self, both="opencode-chats,opencode-events"):
        self.build(("a", None, "/w", self.YOUNG), ("b", None, "/w", self.YOUNG), rows=600)
        self.sql("DELETE FROM part")
        size = os.path.getsize(self.db)
        self.assertIn("deleted 0 of 2 chats", self.run_janitor(rules=both))
        self.assertLess(os.path.getsize(self.db), size)
        # As OpenCode makes it: with no steps yet, the one full rewrite has to be reached too (PR 2014, round 1).
        self.sql("UPDATE session SET time_updated = 0", "PRAGMA auto_vacuum=NONE", "VACUUM")
        out = self.run_janitor(rules=both)
        self.assertIn("deleted 2 of 2 chats", out)
        self.assertRegex(out, "refused: message or part is empty; events may be the only copy; vacuumed")
        self.assertEqual((self.rows(), self.sql("PRAGMA freelist_count")), ({}, [[(0,)]]))

    def test_each_batch_asks_again_who_has_it_and_which_chats_are_old(self):
        self.build(*((i, None, "/w", self.OLD) for i in "abcd"))
        dj, looks = _load("janitor_chats", SCRIPT), []

        def look(ctx, db):
            looks.append(db)
            self.sql("UPDATE session SET time_updated = %d WHERE id = 'b'" % self.YOUNG)
            return len(looks) == 3
        ctx = SimpleNamespace(now=self.NOW, home=self.e.home)
        with mock.patch.multiple(dj, _opencode_held_now=look, OPENCODE_CHAT_BATCH=1, free_gb=lambda p: 9), \
                contextlib.closing(dj.sqlite3.connect(self.db, isolation_level=None)) as con:
            got = dj._delete_old_chats(ctx, con, self.db, self.NOW * 1000 - 7 * 86400000, time.monotonic() + 60)
            self.assertEqual(got, (2, "an opencode process has the db open"))
            self.assertEqual(sorted(self.rows()), ["b", "d"])
            dj._opencode_held_now = lambda ctx, db: False
            self.sql("UPDATE session SET time_updated = 0")
            got = dj._delete_old_chats(ctx, con, self.db, self.NOW * 1000, 0)
            self.assertEqual(got, (1, "the time for this run is over"))

    def test_the_fresh_look_sees_another_process_and_not_itself(self):
        self.build()
        dj = _load("janitor_held", SCRIPT)
        with mock.patch.dict(os.environ), contextlib.closing(dj.sqlite3.connect(self.db)) as con:
            os.environ.pop("JANITOR_LIVE", None)
            con.execute("SELECT 1 FROM session").fetchall()
            self.assertIs(dj._opencode_held_now(None, self.db), False)
            with open(self.db) as held, subprocess.Popen(["sleep", "60"], stdin=held) as other:
                self.assertIs(dj._opencode_held_now(None, self.db), True)
                other.kill()
            for rc, err in ((2, ""), (1, "lsof: WARNING: can't stat()")):
                bad = SimpleNamespace(returncode=rc, stdout="%d\n" % os.getpid(), stderr=err)
                with mock.patch.object(dj.subprocess, "run", return_value=bad):
                    self.assertIsNone(dj._opencode_held_now(None, self.db))
        self.assertIsNone(dj._opencode_held_now(None, self.db), "without our own pid it is no answer")


def fingerprint(d):
    return _load("janitor_fp", SCRIPT).tree_fingerprint(os.path.realpath(d))


class ReaperOrphans(unittest.TestCase):
    """ASK-7790. Founder, 2026-12-21: "I don't think any work tree anywhere should
    be untouched forever." A tree git has lost is deleted only once the reaper has
    archived it and recorded the archive."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.manifest = os.path.join(self.e.home, ".config", "kipi", "worktree-orphans.jsonl")

    def orphan(self, parent, name, gitdir_exists=False):
        d = os.path.join(parent, name)
        os.makedirs(d)
        gd = os.path.join(self.e.repo, ".git", "worktrees", name)
        if gitdir_exists:
            os.makedirs(gd)
            # As git writes it: with no gitdir file, any `git worktree prune` (git gc runs
            # one) removes the registration, and the tree is then a true orphan.
            with open(os.path.join(gd, "gitdir"), "w") as fh:
                fh.write(os.path.join(d, ".git") + "\n")
        with open(os.path.join(d, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % gd)
        with open(os.path.join(d, "work.txt"), "w") as fh:
            fh.write("x")
        return d

    def record(self, d, verified=True):
        tar = os.path.join(self.e.home, "archive-%s.tgz" % os.path.basename(d))
        subprocess.run(["tar", "-czf", tar, "-C", os.path.dirname(d), os.path.basename(d)], check=True)
        with open(self.manifest, "a") as fh:
            fh.write(json.dumps({"tree": os.path.realpath(d), "tar": tar, "verified": verified,
                                 "fingerprint": fingerprint(d)}) + "\n")

    def test_an_archived_orphan_is_deleted_in_every_parent(self):
        wts = os.path.join(self.e.home, ".config", "kipi", "worktrees")
        os.makedirs(wts)
        a = self.orphan(wts, "ask-1")
        b = self.orphan(self.e.systmp, "chief-7400-test-1")
        c = self.orphan(os.path.join(self.e.claude, "s", "abc", "scratchpad"), "mut1")
        for d in (a, b, c):
            self.record(d)
        r = self.e.run("reaper-orphans")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        for d in (a, b, c):
            self.assertFalse(os.path.exists(d), d)

    def test_no_archive_on_record_keeps_it(self):
        d = self.orphan(self.e.systmp, "lost")
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(d))

    def test_an_unverified_record_keeps_it(self):
        d = self.orphan(self.e.systmp, "lost")
        self.record(d, verified=False)
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(d))

    def test_a_tree_whose_git_dir_exists_is_never_an_orphan(self):
        d = self.orphan(self.e.systmp, "alive", gitdir_exists=True)
        self.record(d)
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(d))

    def test_a_live_orphan_is_kept(self):
        d = self.orphan(self.e.systmp, "busy")
        self.record(d)
        self.e.run("reaper-orphans", live=[os.path.realpath(d)])
        self.assertTrue(os.path.exists(d))

    def test_a_plain_folder_in_private_tmp_is_never_touched(self):
        d = os.path.join(self.e.systmp, "someones-files")
        os.makedirs(d)
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(d))

    def test_work_written_after_the_archive_keeps_it(self):
        # Review #1354 blocker: a path-only record would delete this unarchived.
        d = self.orphan(self.e.systmp, "lost")
        self.record(d)
        with open(os.path.join(d, "late.txt"), "w") as fh:
            fh.write("written after the tar")
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(os.path.join(d, "late.txt")))

    def test_a_new_tree_at_an_archived_path_is_kept(self):
        d = self.orphan(self.e.systmp, "lost")
        self.record(d)
        subprocess.run(["find", d, "-mindepth", "1", "-delete"], check=True)
        with open(os.path.join(d, ".git"), "w") as fh:
            fh.write("gitdir: /nowhere/at/all\n")
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(os.path.join(d, ".git")))

    def test_reaper_and_janitor_fingerprints_agree(self):
        d = self.orphan(self.e.systmp, "lost")
        reaper = _load("reaper_fp", os.path.join(os.path.dirname(SCRIPT), "worktree-reaper.py"))
        self.assertEqual(reaper.tree_fingerprint(os.path.realpath(d)), fingerprint(d))

    def test_a_same_size_rewrite_with_its_mtime_restored_keeps_it(self):
        # Review #1354 round 2: metadata alone compared equal here.
        d = self.orphan(self.e.systmp, "lost")
        f = os.path.join(d, "work.txt")
        st = os.stat(f)
        self.record(d)
        with open(f, "w") as fh:
            fh.write("y")
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(f))


class TestTempPrefixes(unittest.TestCase):
    """ASK-7790: tmp-test-prefixes removes a named test's temp folder once it is a
    day untouched, and keeps anything with a .git, a live owner pid, or an open file.
    On 2026-12-22 these prefixes were over 10,000 of 18,615 temp-folder entries."""

    REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(SCRIPT), "..", "..", ".."))

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def made(self, name, hours=30, files=("home/.claude/audit/log",)):
        d = os.path.join(self.e.T, name)
        for f in files:
            p = os.path.join(d, f)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write("x" * 100)
        os.makedirs(d, exist_ok=True)
        age(d, hours)
        return d

    def log(self):
        p = os.path.join(self.e.home, ".config", "kipi", "disk-janitor.log")
        with open(p) as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def last_log(self, mode="apply"):
        p = os.path.join(self.e.home, ".config", "kipi",
                         "disk-janitor-last-%s.log" % mode)
        with open(p) as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_a_listed_folder_a_day_untouched_is_removed(self):
        d = self.made("mcpsql-abc123")
        r = self.e.run("tmp-test-prefixes")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d), r.stdout)

    def test_a_folder_touched_within_the_day_stays(self):
        d = self.made("rtflags-abc123", hours=20)
        self.e.run("tmp-test-prefixes")
        self.assertTrue(os.path.exists(d))

    def test_a_folder_that_holds_a_git_dir_stays(self):
        d = self.made("arm-new-jobs-abc123", files=("skeleton/.git/HEAD", "skeleton/a.txt"))
        self.e.run("tmp-test-prefixes")
        self.assertTrue(os.path.exists(os.path.join(d, "skeleton", "a.txt")))
        self.assertTrue(any(r.get("reason", "").startswith("holds a .git") for r in self.last_log()))

    def test_a_registered_worktree_inside_stays(self):
        d = self.made("argvspell-abc123")
        git("worktree", "add", "-q", "--detach", os.path.join(d, "wt"), "HEAD", cwd=self.e.repo)
        age(d, 30)
        self.e.run("tmp-test-prefixes")
        self.assertTrue(os.path.exists(os.path.join(d, "wt", "a.txt")))
        self.assertIn(os.path.join(d, "wt"), self.e.worktrees())

    def test_a_live_owner_pid_keeps_its_folder(self):
        d = self.made("kipi-model-gate-pytest-%d" % os.getpid())
        self.e.run("tmp-test-prefixes")
        self.assertTrue(os.path.exists(d))

    def test_a_dead_owner_pid_does_not_keep_its_folder(self):
        p = subprocess.Popen(["true"])
        p.wait()
        d = self.made("kipi-model-gate-pytest-%d" % p.pid)
        self.e.run("tmp-test-prefixes")
        self.assertFalse(os.path.exists(d))

    def test_an_open_file_keeps_its_folder(self):
        d = self.made("fleetprefix-abc123")
        self.e.run("tmp-test-prefixes", live=[os.path.join(os.path.realpath(d), "home", ".claude", "audit", "log")])
        self.assertTrue(os.path.exists(d))

    def test_a_name_off_the_list_stays(self):
        kept = [self.made(n) for n in ("x-mcpsql-abc123", "mcpsqlabc123", "tmpfolder-of-a-person")]
        self.e.run("tmp-test-prefixes")
        for d in kept:
            self.assertTrue(os.path.exists(d), d)

    def test_dry_mode_names_the_folder_and_its_bytes_and_removes_nothing(self):
        d = self.made("ecl-home-abc123")
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude, JANITOR_LIVE="[]",
                   JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100", JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1")
        r = subprocess.run([sys.executable, SCRIPT, "--dry", "--rules", "tmp-test-prefixes", "--json"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(d))
        rows = [x for x in self.last_log("dry") if x.get("action") == "would-delete"]
        self.assertEqual([x["path"] for x in rows], [d])
        self.assertGreater(rows[0]["bytes"], 0)

    def test_every_listed_prefix_names_a_creator_that_makes_it(self):
        spec = __import__("importlib.util").util.spec_from_file_location("dj_prefixes", SCRIPT)
        mod = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(mod.TEST_TEMP_PREFIXES)
        for prefix, creator in mod.TEST_TEMP_PREFIXES:
            path = os.path.join(self.REPO_ROOT, creator)
            self.assertTrue(os.path.isfile(path), "%s: creator %s is gone" % (prefix, creator))
            with open(path) as fh:
                self.assertIn(prefix, fh.read(), "%s no longer makes %s" % (creator, prefix))


class LowDiskRun(unittest.TestCase):
    """ASK-7790: free disk fell from 11 GB to 7 GB in 17 minutes on 2026-12-22 with
    4.5 GB of junk standing: test temp folders 6 to 24 hours old, and what builds left
    in T/opencode, which no rule named. The low-disk run waited for 5 GB, the level
    at which the fleet had already stopped. Names below are that day's."""

    HOUR = 3600.0

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.cfg = os.path.join(self.e.home, ".config", "kipi", "worktree-reaper.json")
        with open(self.cfg, "w") as fh:
            json.dump({"refuse_worktree_below_gb": 5}, fh)
        self.oc = os.path.join(self.e.T, "opencode")
        os.makedirs(self.oc)

    def made(self, rel, hours, files=("home/.claude/audit/log",)):
        d = os.path.join(self.e.T, rel)
        for f in files:
            p = os.path.join(d, f)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write("x" * 100)
        age(d, hours)
        return d

    def janitor(self, *argv, free="8", live=(), ahead_h=0.0):
        """ahead_h moves the janitor's clock forward: a file's ctime cannot be set
        back, so this is the only way to make one that reads old."""
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude,
                   JANITOR_LIVE=json.dumps(None if live is None else list(live)), JANITOR_FREE_GB=free,
                   JANITOR_NOW=str(time.time() + ahead_h * self.HOUR), JANITOR_NO_NOTIFY="1",
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1", KIPI_WORKTREE_REAPER_CONFIG=self.cfg)
        env.pop("JANITOR_LOG", None)
        r = subprocess.run([sys.executable, SCRIPT] + list(argv), capture_output=True, text=True,
                           env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def low_disk(self, **kw):
        return self.janitor("--floor-check", **kw)

    def ran(self, **kw):
        return "disk-janitor apply run" in self.low_disk(**kw)

    # -- the trigger level

    def test_the_run_starts_above_the_level_that_stops_the_fleet(self):
        self.assertTrue(self.ran(free="9.9"))

    def test_the_run_does_not_start_with_room_left(self):
        self.assertFalse(self.ran(free="10.0"))

    def test_the_level_follows_the_configured_stop(self):
        with open(self.cfg, "w") as fh:
            json.dump({"refuse_worktree_below_gb": 8}, fh)
        self.assertTrue(self.ran(free="12.9"))

    def test_one_run_an_hour_while_it_stays_low(self):
        self.assertTrue(self.ran(free="9"))
        self.assertFalse(self.ran(free="8", ahead_h=0.5))
        self.assertTrue(self.ran(free="8", ahead_h=1.1))

    def test_falling_under_the_stop_does_not_wait_out_the_hour(self):
        self.assertTrue(self.ran(free="9"))
        self.assertTrue(self.ran(free="4.9", ahead_h=0.2))
        self.assertFalse(self.ran(free="4.8", ahead_h=0.4), "one run per hour under the stop too")

    def test_the_summary_line_names_the_level_and_the_cause(self):
        line = self.low_disk(free="8").splitlines()[0]
        self.assertIn("starts under 10 GB, fleet stops at 5 GB", line)
        self.assertIn("swap", line)

    # -- test temp folders

    NAMES = ("mcpsql-k3v9x2ab", "rtflags-p0q8w7er", "fleetprefix-zz81mmca", "argvspell-0a9s8d7f",
             "kipi-triage-health-suite-u7y6t5r4", "ask777-guard-m1n2b3v4", "tmp7iqnmf83", "tmp.EKpWOtmlJf")

    def test_folders_idle_over_six_hours_go_and_newer_ones_stay(self):
        old = [self.made(n, 7) for n in self.NAMES]
        new = [self.made(n + "x", 5) for n in self.NAMES if not n.startswith("tmp7")]
        self.low_disk()
        self.assertEqual([d for d in old if os.path.exists(d)], [])
        self.assertEqual([d for d in new if not os.path.exists(d)], [])

    def test_the_daily_run_keeps_its_own_ages(self):
        kept = [self.made(n, 20) for n in self.NAMES] + [self.made("tmp.Week0ldAbc", 6 * 24)]
        self.janitor("--apply")
        self.assertEqual([d for d in kept if not os.path.exists(d)], [])

    def test_one_new_file_deep_inside_keeps_the_folder(self):
        d = self.made("mcpsql-k3v9x2ab", 20, files=("a/b/old", "a/b/new"))
        os.utime(os.path.join(d, "a", "b", "new"))
        self.low_disk()
        self.assertTrue(os.path.exists(os.path.join(d, "a", "b", "old")))

    def test_a_folder_a_process_holds_stays(self):
        d = self.made("mcpsql-k3v9x2ab", 20)
        s = self.made("tmp.EKpWOtmlJf", 20)
        self.low_disk(live=[os.path.join(d, "home", ".claude", "audit", "log"), s])
        self.assertTrue(os.path.exists(d) and os.path.exists(s))

    def test_registered_worktrees_stay(self):
        kept = []
        for i, name in enumerate(("mcpsql-k3v9x2ab", "tmp7iqnmf83", "tmp.EKpWOtmlJf", "opencode/ask7614-red.AY7MMS")):
            d = os.path.join(self.e.T, name)
            wt = os.path.join(d, "deep", "wt")
            os.makedirs(os.path.dirname(wt))
            git("worktree", "add", "-q", "-b", "b%d" % i, wt, "HEAD", cwd=self.e.repo)
            age(d, 20)
            kept.append(wt)
        self.low_disk(ahead_h=20)
        for wt in kept:
            self.assertTrue(os.path.exists(os.path.join(wt, "a.txt")), wt)
            self.assertIn(wt, self.e.worktrees())

    def test_a_worktree_of_a_repo_in_the_same_folder_does_not_keep_it(self):
        # What a test leaves: its own repo and that repo's worktree, both in one mkdtemp.
        d = os.path.join(self.e.T, "tmp7iqnmf83")
        git("clone", "-q", self.e.repo, os.path.join(d, "repo"))
        git("worktree", "add", "-q", "--detach", os.path.join(d, "wt"), cwd=os.path.join(d, "repo"))
        age(d, 7)
        self.low_disk()
        self.assertFalse(os.path.exists(d))

    def test_a_clone_deep_in_a_shell_temp_dir_stays(self):
        d = os.path.join(self.e.T, "tmp.EKpWOtmlJf")
        git("clone", "-q", self.e.repo, os.path.join(d, "a", "b", "clone"))
        age(d, 20)
        self.low_disk()
        self.assertTrue(os.path.exists(d))

    # -- T/opencode

    def test_idle_opencode_entries_go_and_newer_ones_stay(self):
        old = [self.made("opencode/ask7548-mutants-_uz4g8mh", 0, files=("tree/a.py", "run.log")),
               self.made("opencode/__pycache__", 0, files=("m.cpython-312.pyc",))]
        note = os.path.join(self.oc, "notes.md")
        with open(note, "w") as fh:
            fh.write("n")
        mixed = self.made("opencode/ask-7683-mutants", 0, files=("old.log", "new.log"))
        fresh = os.path.join(self.oc, "build.log")
        with open(fresh, "w") as fh:
            fh.write("b")
        one_hour = time.time() + 6 * self.HOUR
        for p in (os.path.join(mixed, "new.log"), fresh):
            os.utime(p, (one_hour, one_hour))
        self.low_disk(ahead_h=7)
        self.assertEqual([p for p in old + [note] if os.path.exists(p)], [])
        self.assertTrue(os.path.exists(os.path.join(mixed, "old.log")) and os.path.exists(fresh))
        self.assertTrue(os.path.isdir(self.oc), "the folder opencode writes to is never the target")

    def test_a_tree_copied_with_its_old_times_is_new(self):
        # cp -Rp and tar keep mtimes, so a tree a build made a minute ago reads weeks old.
        d = self.made("opencode/ask-7560-merged.T8iPwY", 24 * 30, files=("tree/a.py",))
        self.low_disk()
        self.assertTrue(os.path.exists(os.path.join(d, "tree", "a.py")))
        self.janitor("--apply", ahead_h=7)
        self.assertTrue(os.path.exists(os.path.join(d, "tree", "a.py")), "the daily run gives it a day")
        self.low_disk(ahead_h=7)
        self.assertFalse(os.path.exists(d))

    def test_an_opencode_entry_with_a_git_or_a_process_stays(self):
        g = self.made("opencode/robin", 0, files=(".git/HEAD", "x"))
        p = self.made("opencode/replay-proto", 0, files=("x",))
        self.low_disk(ahead_h=20, live=[os.path.join(p, "x")])
        self.assertTrue(os.path.exists(g) and os.path.exists(p))

    def test_the_daily_run_takes_opencode_entries_after_a_day(self):
        d = self.made("opencode/ask7320-tor", 0, files=("x",))
        self.janitor("--apply", ahead_h=20)
        self.assertTrue(os.path.exists(d))
        self.janitor("--apply", ahead_h=25)
        self.assertFalse(os.path.exists(d))

    def test_every_folder_in_the_other_opencode_folder_goes_after_a_day(self):
        # /private/tmp/opencode: 188 of 280 entries had no ticket in their name, and no rule.
        # Our own documents lie there too (PR 1692's review), so what goes is saved first.
        def other(name, text):
            d = os.path.join(self.e.systmp, "opencode", name)
            os.makedirs(d)
            with open(os.path.join(d, "pricing.docx"), "w") as fh:
                fh.write(text)
            return d
        plain, git_dir, ticket = other("capmut3.0o4COU", "a"), other("base", "b"), other("ASK-7914-mutant", "c")
        git("init", "-q", cwd=git_dir)
        git("add", "-A", cwd=git_dir)
        git("commit", "-qm", "only here", cwd=git_dir)
        busy = other("capmut4", "d")
        live = [os.path.join(busy, "pricing.docx")]
        loose = os.path.join(self.e.systmp, "opencode", "source review.pdf")
        with open(loose, "w") as fh:
            fh.write("e")
        everything = (plain, git_dir, ticket, busy, loose)
        age(plain, 24 * 30)      # copied here today with its old times
        self.janitor("--apply", ahead_h=20, live=live)
        self.assertEqual([d for d in everything if not os.path.exists(d)], [])
        out = json.loads(self.janitor("--apply", "--json", ahead_h=25, live=live))
        self.assertEqual(out["rules"]["systmp-opencode"].get("delete"), 3)
        self.assertNotIn("skip-unreadable", out["rules"]["systmp-opencode"])
        self.assertEqual([d for d in everything if os.path.exists(d)], [busy, loose])
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        saved = {}
        for n in os.listdir(store):
            if n.endswith(".tar.gz"):
                with tarfile.open(os.path.join(store, n)) as tf:
                    for m in tf.getmembers():
                        saved.setdefault(m.name, []).append(tf.extractfile(m).read() if m.isfile() else b"")
        self.assertEqual(sorted(saved["pricing.docx"]), [b"a", b"b", b"c"])
        self.assertTrue(any(n.startswith(".git/objects/") for n in saved), sorted(saved))

    # -- the plan

    def test_a_dry_run_can_show_what_the_low_disk_run_would_take(self):
        d = self.made("mcpsql-k3v9x2ab", 7)
        self.assertNotIn(d, self.janitor("--dry"))
        self.assertIn(d, self.janitor("--dry", "--low-disk"))
        self.assertTrue(os.path.exists(d))


class LockedAndGitLeftovers(unittest.TestCase):
    """ASK-7790, what the check of PR 1476 found. A killed test-kipi-update-safety.sh
    leaves tmp.X/inst/projects/nested/locked at mode 000; the low-disk run could not
    delete it, exited 1 and sent Sana a delete-error alert each time it tried."""

    HOUR = 3600.0
    made = LowDiskRun.made

    def setUp(self):
        LowDiskRun.setUp(self)
        self.sent = os.path.join(self.e.home, "sent.txt")
        scripts = os.path.join(self.e.home, "stubrepo", "q-system", ".q-system", "scripts")
        os.makedirs(scripts)
        self.stub = os.path.join(scripts, "slack-notify.sh")
        self.stub_exits(0)

    def stub_exits(self, code):
        with open(self.stub, "w") as fh:
            fh.write('printf "%%s\\n" "$1" >> "%s"\nexit %d\n' % (self.sent, code))

    def run_low(self, ahead_h=0.0, argv=("--floor-check",)):
        """The real path with a stub alert script. Returns (exit code, stdout)."""
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude, JANITOR_LIVE="[]",
                   JANITOR_FREE_GB="8", JANITOR_NOW=str(time.time() + ahead_h * self.HOUR),
                   JANITOR_REPO=os.path.join(self.e.home, "stubrepo"), JANITOR_NO_OPENFILES="1",
                   JANITOR_NO_UV="1", KIPI_WORKTREE_REAPER_CONFIG=self.cfg)
        for k in ("JANITOR_LOG", "JANITOR_NO_NOTIFY"):
            env.pop(k, None)
        r = subprocess.run([sys.executable, SCRIPT] + list(argv), capture_output=True, text=True,
                           env=env, timeout=120)
        return r.returncode, r.stdout

    def alerts(self):
        if not os.path.exists(self.sent):
            return []
        with open(self.sent) as fh:
            return fh.read().splitlines()

    def locked(self, name, inside=()):
        """The leftover as found: inst/projects/nested/locked at mode 000, no .git."""
        d = self.made(name, 7, files=("inst/q-system/tracked.md",))
        lock = os.path.join(d, "inst", "projects", "nested", "locked")
        os.makedirs(lock)
        for f in inside:
            os.makedirs(os.path.dirname(os.path.join(lock, f)), exist_ok=True)
            with open(os.path.join(lock, f), "w") as fh:
                fh.write("x")
        age(d, 7)
        os.chmod(lock, 0)
        self.addCleanup(lambda: os.path.isdir(lock) and os.chmod(lock, 0o700))
        return d, lock

    def undeletable(self, name):
        """A folder that stays: its parent refuses the unlink. No unlock reaches a
        rule's parent, so this is a failure the janitor cannot fix itself."""
        d = self.made(name, 7)
        os.chmod(self.e.T, 0o555)
        self.addCleanup(os.chmod, self.e.T, 0o755)
        return d

    # -- F1: the locked folder

    def test_a_locked_leftover_goes_and_nobody_is_paged(self):
        for i, name in enumerate(("tmp.8LWc55wJFS", "tmp7iqnmf83", "mcpsql-k3v9x2ab")):
            d, _ = self.locked(name, inside=("deep/f",) if i else ())
            code, out = self.run_low(ahead_h=2 * i)
            self.assertFalse(os.path.exists(d), out)
            self.assertEqual((code, self.alerts()), (0, []))

    def test_a_git_hidden_in_a_locked_folder_is_kept_and_locked_again(self):
        _, lock = self.locked("tmp.8LWc55wJFS", inside=("repo/.git/HEAD", "repo/work.txt"))
        code, _ = self.run_low()
        self.assertEqual(os.stat(lock).st_mode & 0o777, 0, "its mode was not put back")
        os.chmod(lock, 0o700)
        self.assertTrue(os.path.exists(os.path.join(lock, "repo", "work.txt")))
        self.assertEqual((code, self.alerts()), (0, []))

    def test_nothing_is_unlocked_beside_a_visible_git(self):
        # tmp-mkdtemp passes a test's own repo, so the .git check here is the unlock's own.
        d, lock = self.locked("tmp7iqnmf83")
        git("init", "-q", os.path.join(d, "repo"))
        age(d, 7)
        before = os.stat(lock).st_ctime_ns
        code, _ = self.run_low()
        self.assertTrue(os.path.exists(os.path.join(d, "repo", ".git")))
        self.assertEqual(os.stat(lock).st_ctime_ns, before, "it was unlocked")
        self.assertEqual((code, self.alerts()), (0, []))

    def test_a_young_file_in_a_locked_folder_keeps_it(self):
        _, lock = self.locked("tmp.8LWc55wJFS", inside=("sub/build.log",))
        os.chmod(lock, 0o700)
        os.utime(os.path.join(lock, "sub", "build.log"))
        os.chmod(lock, 0)
        self.run_low()
        self.assertEqual(os.stat(lock).st_mode & 0o777, 0, "its mode was not put back")

    def test_the_unlock_never_follows_a_link(self):
        out = os.path.join(self.e.home, "outside")
        os.makedirs(out)
        os.chmod(out, 0o500)
        d, _ = self.locked("tmp.8LWc55wJFS")
        os.symlink(out, os.path.join(d, "inst", "link"))
        age(d, 7)
        self.run_low()
        self.assertFalse(os.path.exists(d))
        self.assertEqual(os.stat(out).st_mode & 0o777, 0o500)

    # -- F1: one alert for one path

    def test_a_save_store_that_stays_broken_is_one_alert_until_it_works(self):
        d = os.path.join(self.e.T, "tmpstoredow")
        git("clone", "-q", self.e.repo, d)
        with open(os.path.join(d, "only.txt"), "w") as fh:
            fh.write("only here")
        age(d, 30)
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        os.makedirs(store)
        os.chmod(store, 0o500)
        self.addCleanup(os.chmod, store, 0o700)
        argv = ("--apply", "--rules", "tmp-mkdtemp")
        other = self.undeletable("tmpcannotgo")      # its path sorts before the store
        # The second run asks for no save, and the store is still broken.
        idle = ("--apply", "--rules", "tmp-pymp")
        for h, a in ((30, argv), (37, idle), (44, argv)):
            self.assertEqual(self.run_low(ahead_h=h, argv=a)[0], 0)
        self.assertTrue(os.path.exists(os.path.join(d, "only.txt")))
        self.assertTrue(os.path.exists(other))
        self.assertEqual(len(self.alerts()), 1, self.alerts())
        self.assertIn("2 delete errors", self.alerts()[0])
        self.assertIn("the save store (cannot write salvage tar", self.alerts()[0])
        self.assertIn("Permission denied", self.alerts()[0])
        os.chmod(store, 0o700)
        os.chmod(self.e.T, 0o755)
        self.run_low(ahead_h=51, argv=argv)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(len(self.alerts()), 1)
        with open(os.path.join(self.e.home, ".config", "kipi", "disk-janitor-floor.json")) as fh:
            self.assertNotIn("the save store", fh.read())

    def test_a_path_that_keeps_failing_is_one_alert(self):
        d = self.undeletable("tmp.8LWc55wJFS")
        runs = [self.run_low(ahead_h=h) for h in (0, 7, 14)]
        self.assertTrue(os.path.exists(d))
        self.assertEqual(len(self.alerts()), 1, self.alerts())
        self.assertIn(d, self.alerts()[0])
        self.assertEqual([c for c, _ in runs], [0, 0, 0], "launchd-health files a second ticket on exit 1")
        for _, out in runs:
            # tmp-no-git and tmp-mktemp-shell both match an old no-git folder, so
            # the run can count two failed attempts. The alert is still one per path.
            self.assertIn("delete errors", out.splitlines()[0])

    def test_a_second_path_is_a_second_alert_and_a_gone_one_is_forgotten(self):
        self.undeletable("tmp.8LWc55wJFS")
        self.run_low()
        os.chmod(self.e.T, 0o755)
        new = self.undeletable("tmp.2WRzML9e8R")
        self.run_low(ahead_h=7)
        self.assertEqual(len(self.alerts()), 2, self.alerts())
        self.assertIn(new, self.alerts()[1])
        os.chmod(self.e.T, 0o755)
        self.run_low(ahead_h=14)
        self.undeletable("tmp.8LWc55wJFS")
        self.run_low(ahead_h=21)
        self.assertEqual(len(self.alerts()), 3, "the same name failing again later is a new failure")

    def test_an_alert_that_did_not_go_out_is_sent_again_and_exits_1(self):
        self.undeletable("tmp.8LWc55wJFS")
        self.stub_exits(1)
        self.assertEqual(self.run_low()[0], 1)
        self.stub_exits(0)
        self.assertEqual(self.run_low(ahead_h=7)[0], 0)
        self.assertEqual(len(self.alerts()), 2)

    def test_a_clean_run_in_between_never_hides_a_failure_nobody_heard(self):
        # PR 1478 review: alert P; P goes; P fails again and the alert does not go out;
        # a run that never looks at P; P fails once more. It must be said, not swallowed.
        self.undeletable("tmp.8LWc55wJFS")
        self.assertEqual(self.run_low()[0], 0)
        os.chmod(self.e.T, 0o755)
        self.run_low(ahead_h=7)
        d = self.undeletable("tmp.8LWc55wJFS")
        self.stub_exits(1)
        self.assertEqual(self.run_low(ahead_h=14)[0], 1)
        self.assertEqual(self.run_low(ahead_h=15, argv=("--apply", "--rules", "npx-cache"))[0], 0)
        self.assertEqual(self.run_low(ahead_h=21)[0], 1, "still failing, still unheard")
        self.stub_exits(0)
        self.assertEqual(self.run_low(ahead_h=28)[0], 0)
        self.assertEqual(self.run_low(ahead_h=35)[0], 0)
        self.assertTrue(os.path.exists(d))
        self.assertEqual(len(self.alerts()), 4, "one heard, two that did not go out, one heard")

    # -- F2: the fleet's unit

    def test_free_space_is_counted_as_the_fleet_counts_it(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("dj_units", SCRIPT)
        dj = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dj)
        # 5.2e9 bytes: the fleet reads 4.84 and has stopped.
        real, fake = dj.shutil.disk_usage, type("U", (), {"free": int(5.2e9)})
        old = os.environ.pop("JANITOR_FREE_GB", None)
        dj.shutil.disk_usage = lambda path: fake
        try:
            fleet = dj._fleet_floor()[1].free_gb("/")
            self.assertLess(fleet, 5)
            self.assertEqual(dj.free_gb("/"), fleet)
            seen = []
            stub = type("R", (), {"free_gb": staticmethod(lambda p: seen.append(p) or 1.5)})
            dj._fleet_floor = lambda: (None, stub)
            self.assertEqual((dj.free_gb("/x"), seen), (1.5, ["/x"]), "read from the fleet's module")

            def gone():
                raise OSError("no module")
            dj._fleet_floor = gone
            self.assertAlmostEqual(dj.free_gb("/"), fleet, msg="the fallback counts the same")
        finally:
            dj.shutil.disk_usage = real
            if old is not None:
                os.environ["JANITOR_FREE_GB"] = old

    # -- F4: entries that hold a .git

    def oc_clone(self, name):
        c = os.path.join(self.oc, name)
        git("clone", "-q", self.e.repo, c)
        return c

    def test_an_opencode_git_folder_with_no_file_in_it_goes_after_a_day(self):
        # Three of the four on 2026-12-22: .git/hooks and .git/info, both empty.
        d = os.path.join(self.oc, "salvage.VOkiCs")
        os.makedirs(os.path.join(d, ".git", "hooks"))
        self.run_low(ahead_h=25)
        self.assertFalse(os.path.exists(d))

    def test_a_clean_pushed_opencode_clone_goes_after_a_day_not_six_hours(self):
        d = self.oc_clone("robin")
        self.run_low(ahead_h=20)
        self.assertTrue(os.path.exists(d))
        self.run_low(ahead_h=25)
        self.assertFalse(os.path.exists(d))

    def saved(self, folder=""):
        """{member name: bytes} of the salvage tars in the sandbox home (of `folder`)."""
        out = {}
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        for n in os.listdir(store) if os.path.isdir(store) else []:
            if os.path.basename(folder) not in n:
                continue
            with tarfile.open(os.path.join(store, n)) as tf:
                for m in tf.getmembers():
                    if m.isfile() or m.islnk():     # an equal file is a link to it (ASK-7790)
                        out[m.name] = tf.extractfile(m).read()
        return out

    def unpushed_bare(self, folder):
        """A bare repo in `folder` with one commit no remote has. Returns its file text."""
        bare = os.path.join(folder, "o.git")
        git("clone", "-q", "--bare", self.e.repo, bare)
        w = os.path.join(self.e.home, "w-" + os.path.basename(folder))
        git("clone", "-q", bare, w)
        with open(os.path.join(w, "mine.txt"), "w") as fh:
            fh.write("only here")
        git("add", "mine.txt", cwd=w)
        git("commit", "-q", "-m", "mine", cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/mine", cwd=w)
        shutil.rmtree(w)
        return git("rev-parse", "mine", cwd=bare)

    def restored_has(self, sha, prefix):
        """True when the bare repo rebuilt from the saves holds commit `sha`."""
        top = os.path.join(self.e.home, "restored", prefix)
        for name, data in self.saved().items():
            f = os.path.join(top, name)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "wb") as fh:
                fh.write(data)
        bare = os.path.join(top, "o.git")
        os.makedirs(os.path.join(bare, "refs"), exist_ok=True)
        with open(os.path.join(bare, "HEAD"), "w") as fh:
            fh.write("ref: refs/heads/main\n")
        return subprocess.run(["git", "--git-dir", bare, "show", sha + ":mine.txt"],
                              capture_output=True, text=True).stdout == "only here"

    def test_a_bare_repo_with_unpushed_commits_is_saved_before_it_goes(self):
        # On a569047bf the bare repo of each of these went with its commit.
        for parent, rule in ((self.oc, "opencode-tmp"), (self.e.T, "tmp-mkdtemp")):
            with self.subTest(rule=rule):
                d = os.path.join(parent, "tmpq8hbare7")
                os.makedirs(d)
                sha = self.unpushed_bare(d)
                age(d, 30)
                self.run_low(ahead_h=30, argv=("--apply",))
                self.assertFalse(os.path.exists(d))
                self.assertTrue(self.restored_has(sha, rule))

    def test_the_daily_shell_temp_rule_saves_a_bare_repo_and_a_stash(self):
        # mktemp_shell_gate reads .git one level down, and no stash.
        d = os.path.join(self.e.T, "tmp.BareRep123")
        os.makedirs(d)
        sha = self.unpushed_bare(d)
        c = os.path.join(d, "c")
        git("clone", "-q", self.e.repo, c)
        with open(os.path.join(c, "a.txt"), "w") as fh:
            fh.write("stashed")
        git("stash", "-q", cwd=c)
        age(d, 8 * 24)
        self.run_low(ahead_h=0, argv=("--apply",))
        self.assertFalse(os.path.exists(d))
        self.assertTrue(self.restored_has(sha, "shell"))
        self.assertIn("c/.git/refs/stash", self.saved())

    def test_the_daily_shell_temp_rule_keeps_a_changed_worktree_two_levels_down(self):
        d = os.path.join(self.e.T, "tmp.DeepWt1234")
        wt = os.path.join(d, "a", "wt")
        os.makedirs(os.path.dirname(wt))
        git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=self.e.repo)
        with open(os.path.join(wt, "mine.txt"), "w") as fh:
            fh.write("x")
        age(d, 8 * 24)
        self.run_low(argv=("--apply",))
        self.assertTrue(os.path.exists(os.path.join(wt, "mine.txt")))

    def run_limit(self, rule):
        """The rule in this process, with the janitor's now ahead of the files."""
        module = _load("janitor_small_limit", SCRIPT)
        out = io.StringIO()
        env = {"JANITOR_HOME": self.e.home, "JANITOR_TMPBASE": self.e.tmpbase,
               "JANITOR_SYSTMP": self.e.systmp, "JANITOR_CLAUDETMP": self.e.claude,
               "JANITOR_LIVE": "[]", "JANITOR_FREE_GB": "8", "JANITOR_NO_OPENFILES": "1",
               "JANITOR_NO_UV": "1", "JANITOR_NO_NOTIFY": "1",
               "JANITOR_NOW": str(time.time() + 30 * self.HOUR),
               "KIPI_WORKTREE_REAPER_CONFIG": self.cfg}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            self.assertEqual(module.main(["--apply", "--json", "--rules", rule]), 0)
        return json.loads(out.getvalue())

    def pushed_clone(self, where, size=200000):
        """A clone in one pack, every commit on the remote of a fleet repo."""
        hub = os.path.join(self.e.home, "hub.git")
        if not os.path.isdir(hub):
            git("init", "-q", "--bare", hub)
            with open(os.path.join(self.e.repo, "big.bin"), "wb") as fh:
                fh.write(os.urandom(size))
            git("add", "-A", cwd=self.e.repo)
            git("commit", "-qm", "big", cwd=self.e.repo)
            # Out of the checkout again, so the pack is most of the clone.
            os.unlink(os.path.join(self.e.repo, "big.bin"))
            git("commit", "-qam", "gone", cwd=self.e.repo)
            git("push", "-q", hub, "HEAD:refs/heads/main", cwd=self.e.repo)
            fleet = os.path.join(self.e.home, "projects", "fleet")
            git("clone", "-q", "-b", "main", hub, fleet)
            git("remote", "set-url", "origin", "https://github.com/o/r.git", cwd=fleet)
        git("clone", "-q", "--no-local", "-b", "main", hub, where)
        git("repack", "-adq", cwd=where)
        return where

    def test_a_pushed_clone_over_the_save_limit_stays_and_is_named(self):
        # A pack is saved, whatever a remote has. Two reviews found a way to lose one
        # that was called held.
        for parent, name, rule in ((self.oc, "bigpush", "opencode-tmp"),
                                   (self.e.T, "tmpbigpush1", "tmp-mkdtemp"),
                                   (self.e.T, "tmp.BigPush123", "tmp-mktemp-shell")):
            with self.subTest(rule=rule):
                d = self.pushed_clone(os.path.join(parent, name), size=int(1.5 * 1024 * 1024))
                age(d, 8 * 24)
                s = self.run_limit(rule)
                self.assertTrue(os.path.exists(d))
                self.assertEqual(s["rules"][rule], {"skip-save-too-big": 1})
                self.assertIn(d, " ".join(s["unsaved"]))

    def test_a_pack_is_saved_when_a_fleet_repo_borrowed_it_and_then_got_a_github_url(self):
        d = self.pushed_clone(os.path.join(self.e.T, "tmplender01"))
        with open(os.path.join(d, "mine.txt"), "w") as fh:
            fh.write("only here")
        git("add", "-A", cwd=d)
        git("commit", "-qm", "mine", cwd=d)
        git("tag", "-a", "v1", "-m", "my words", cwd=d)
        git("repack", "-adq", cwd=d)
        packs = os.path.join(d, ".git", "objects", "pack")
        want = {}
        for n in os.listdir(packs):
            with open(os.path.join(packs, n), "rb") as fh:
                want[".git/objects/pack/" + n] = fh.read()
        self.assertTrue(any(n.endswith(".pack") for n in want))
        app = os.path.join(self.e.home, "projects", "app")
        git("clone", "-q", "-s", d, app)
        git("remote", "set-url", "origin", "https://github.com/o/app.git", cwd=app)
        age(d, 30)
        self.run_limit("tmp-mkdtemp")
        self.assertFalse(os.path.exists(d))
        saved = self.saved()
        self.assertEqual({n: saved.get(n) for n in want}, want)

    def test_the_shell_rule_saves_what_git_was_told_not_to_see_in_a_worktree(self):
        # git status says clean, so the gate passes it. It went with no save.
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                d = self.e.snapshot("tmp.Hidden" + flag.strip("-")[:4], hours=0)
                git("update-index", flag, "a.txt", cwd=os.path.join(d, "wt"))
                for rel, text in (("wt/a.txt", flag), ("beside.txt", "beside " + flag)):
                    with open(os.path.join(d, rel), "w") as fh:
                        fh.write(text)
                age(d, 8 * 24)
                self.run_low(argv=("--apply",))
                self.assertFalse(os.path.exists(d))
                saved = self.saved(d)
                self.assertEqual((saved["wt/a.txt"], saved["beside.txt"]),
                                 (flag.encode(), b"beside " + flag.encode()))

    def contents(self, path):
        """The "contents" lines for `path`, and whether each came before its delete."""
        recs = [json.loads(line) for line in self.log_lines()]
        mine = [r["action"] for r in recs if r.get("path") == path]
        if "delete" in mine and "contents" in mine:
            self.assertLess(mine.index("contents"), mine.index("delete"))
        return [r for r in recs if r.get("path") == path and r["action"] == "contents"]

    def log_lines(self):
        """Every log: a name that may not be printed may not be in any of them."""
        lines = []
        folder = os.path.join(self.e.home, ".config", "kipi")
        for name in sorted(os.listdir(folder)):
            if name.startswith("disk-janitor") and name.endswith(".log"):
                with open(os.path.join(folder, name)) as fh:
                    lines += fh.read().splitlines()
        return lines

    def test_a_delete_with_no_save_says_what_the_folder_held(self):
        for rule, name in (("tmp-mkdtemp", "tmpheld0001"), ("tmp-mktemp-shell", "tmp.Held123456")):
            with self.subTest(rule=rule):
                d = os.path.join(self.e.T, name)
                os.makedirs(os.path.join(d, "sub"))
                for i in range(24):
                    with open(os.path.join(d, "sub", "f%02d.txt" % i), "w") as fh:
                        fh.write("private words")
                with open(os.path.join(d, "top.py"), "w") as fh:
                    fh.write("x")
                age(d, 24 * 8)
                self.run_low(argv=("--apply", "--rules", rule))
                self.assertFalse(os.path.exists(d))
                (rec,) = self.contents(d)
                self.assertEqual((rec["files"], rec["git"], rec["secret"], rec["unread"]),
                                 (25, False, False, 0))
                self.assertEqual(rec["names"], ["top.py"] + ["sub/f%02d.txt" % i for i in range(19)])
                self.assertNotIn("private words", "\n".join(self.log_lines()))

    def test_no_name_is_logged_from_a_folder_with_a_secret_file(self):
        d = os.path.join(self.e.T, "tmpsecret01")
        os.makedirs(os.path.join(d, "deep"))
        for rel in ("client-list.txt", os.path.join("deep", ".env.local")):
            with open(os.path.join(d, rel), "w") as fh:
                fh.write("x")
        age(d, 24 * 8)
        self.run_low(argv=("--apply", "--rules", "tmp-mkdtemp"))
        self.assertFalse(os.path.exists(d))
        (rec,) = self.contents(d)
        self.assertEqual((rec["files"], rec["secret"]), (2, True))
        self.assertNotIn("names", rec)
        self.assertNotIn("client-list", "\n".join(self.log_lines()))

    def test_a_held_clone_that_needs_no_save_says_it_held_git(self):
        d = self.pushed_clone(os.path.join(self.e.T, "tmpheldgit1"))
        seen = []
        module = _load("janitor_contents", SCRIPT)
        fake = SimpleNamespace(log=lambda *a, **k: seen.append((a, k)))
        module.log_contents(fake, SimpleNamespace(name="r"), d)
        self.assertTrue(seen[0][1]["git"])
        # A folder that cannot be listed may hold a secret, so no name is given.
        shut = os.path.join(d, "shut")
        os.makedirs(shut)
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o700)
        module.log_contents(fake, SimpleNamespace(name="r"), d)
        self.assertEqual(seen[1][1]["unread"], 1)
        self.assertNotIn("names", seen[1][1])

    def test_a_file_that_cannot_be_read_is_named_in_the_summary(self):
        d = os.path.join(self.e.T, "tmpshutfile")
        git("init", "-q", d)
        shut = os.path.join(d, "shut.txt")
        with open(shut, "w") as fh:
            fh.write("x")
        os.chmod(shut, 0)
        age(d, 30)
        s = self.run_limit("tmp-mkdtemp")
        self.assertTrue(os.path.exists(d))
        self.assertIn(d, " ".join(s["unsaved"]))

    def test_work_around_a_snapshot_worktree_does_not_go_with_it(self):
        # tmp-verify-staged took each after an hour: it read wt/ and nothing else.
        for shape in ("bare beside", "clone beside", "worktree at the top", "bare at the top"):
            with self.subTest(shape=shape):
                d = os.path.join(self.e.T, "tmp.Around" + shape.title().replace(" ", ""))
                if shape == "worktree at the top":
                    git("worktree", "add", "-q", "-b", "side", d, cwd=self.e.repo)
                elif shape == "bare at the top":
                    git("clone", "-q", "--bare", self.e.repo, d)
                else:
                    os.makedirs(d)
                git("worktree", "add", "-q", "--detach", os.path.join(d, "wt"), "HEAD", cwd=self.e.repo)
                if shape == "bare beside":
                    self.unpushed_bare(d)
                elif shape == "clone beside":
                    git("clone", "-q", self.e.repo, os.path.join(d, "clone"))
                mine = os.path.join(d, "clone" if shape == "clone beside" else "", "mine.txt")
                with open(mine, "w") as fh:
                    fh.write("x")
                age(d, 3)
                self.run_low(argv=("--apply",))
                self.assertTrue(os.path.exists(mine))

    def test_a_dirty_worktree_with_a_relative_gitdir_stays(self):
        wt = os.path.join(self.e.T, "tmp5relgit1", "wt")
        os.makedirs(os.path.dirname(wt))
        git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=self.e.repo)
        with open(os.path.join(wt, ".git")) as fh:
            admin = fh.read().split("gitdir:", 1)[1].strip()
        with open(os.path.join(wt, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % os.path.relpath(os.path.realpath(admin), os.path.realpath(wt)))
        with open(os.path.join(wt, "mine.txt"), "w") as fh:
            fh.write("x")
        age(os.path.dirname(wt), 30)
        for argv in (("--floor-check",), ("--apply",)):
            self.run_low(argv=argv)
            self.assertTrue(os.path.exists(os.path.join(wt, "mine.txt")), argv)

    def test_a_worktree_of_an_outside_bare_repo_stays(self):
        bare = os.path.join(self.e.home, "hub.git")
        git("clone", "-q", "--bare", self.e.repo, bare)
        wt = os.path.join(self.e.T, "tmp5bareh1", "wt")
        os.makedirs(os.path.dirname(wt))
        git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=bare)
        with open(os.path.join(wt, "mine.txt"), "w") as fh:
            fh.write("x")
        age(os.path.dirname(wt), 30)
        self.run_low()
        self.assertTrue(os.path.exists(os.path.join(wt, "mine.txt")))

    def test_a_gitdir_file_that_is_no_path_does_not_stop_the_run(self):
        # A NUL stopped the run at this folder, and a fifo hung it. A damaged list
        # cannot say that no tree uses the repo, so the repo stays; a list that names a
        # damaged tree file can.
        for i, shape in enumerate(("nul", "fifo", "names a fifo", "nul in the tree's own file")):
            with self.subTest(shape=shape):
                d = os.path.join(self.e.T, "tmpbadlink%d" % i)
                git("clone", "-q", self.e.repo, d)
                admin = os.path.join(d, ".git", "worktrees", "w1")
                os.makedirs(admin)
                link = os.path.join(admin, "gitdir")
                other = os.path.join(self.e.home, "other-%d" % i)
                if shape == "fifo":
                    os.mkfifo(link)
                elif shape == "names a fifo":
                    os.mkfifo(other)
                    with open(link, "w") as fh:
                        fh.write(other)
                elif shape == "nul":
                    with open(link, "wb") as fh:
                        fh.write(b"\0" * 60)
                else:
                    with open(link, "w") as fh:
                        fh.write(other)
                    with open(other, "wb") as fh:
                        fh.write(b"gitdir: /a\0b")
                age(d, 30)
                rc, _ = self.run_low(ahead_h=30, argv=("--apply", "--rules", "tmp-mkdtemp"))
                self.assertEqual(rc, 0)
                self.assertEqual(os.path.exists(d), shape in ("nul", "fifo"))

    def test_a_worktree_whose_commits_only_a_bisect_ref_holds_stays(self):
        # refs/bisect is in the worktree's own git dir, which the prune removes.
        d = self.e.snapshot("tmp.Bisect1234", hours=0)
        wt = os.path.join(d, "wt")
        for name in ("one", "two"):
            git("commit", "-q", "--allow-empty", "-m", name, cwd=wt)
        git("update-ref", "refs/bisect/bad", "HEAD", cwd=wt)
        age(d, 8 * 24)
        self.run_low(argv=("--apply",))
        self.assertTrue(os.path.exists(wt))

    def test_a_submodule_of_a_worktree_at_the_top_stays(self):
        d = os.path.join(self.e.T, "tmp.SubMod1234")
        git("worktree", "add", "-q", "--detach", d, "HEAD", cwd=self.e.repo)
        git("-c", "protocol.file.allow=always", "submodule", "add", "-q", self.e.repo, "sub", cwd=d)
        git("commit", "-qm", "sub", cwd=d)
        git("branch", "keep-it", "HEAD", cwd=d)
        git("commit", "-q", "--allow-empty", "-m", "mine", cwd=os.path.join(d, "sub"))
        git("branch", "mine", cwd=os.path.join(d, "sub"))
        git("checkout", "-q", "HEAD~1", cwd=os.path.join(d, "sub"))
        age(d, 8 * 24)
        self.run_low(argv=("--apply",))
        self.assertTrue(os.path.exists(os.path.join(d, "sub", "a.txt")))

    def test_git_beside_a_shut_folder_is_named_in_the_summary(self):
        d = os.path.join(self.e.T, "tmpgomodcac")
        git("clone", "-q", self.e.repo, os.path.join(d, "repo"))
        shut = os.path.join(d, "shut")
        os.makedirs(shut)
        age(d, 30)
        os.chmod(shut, 0o555)
        self.addCleanup(os.chmod, shut, 0o700)
        line = self.run_low()[1].splitlines()[0]
        self.assertTrue(os.path.exists(shut))
        self.assertIn("kept for git: 1 (" + d, line)

    def repo_with_tree(self, name, tree):
        d = os.path.join(self.e.T, name)
        git("clone", "-q", self.e.repo, os.path.join(d, "skel"))
        git("worktree", "add", "-q", "--detach", tree, "HEAD", cwd=os.path.join(d, "skel"))
        age(d, 30)
        return d

    def test_a_repo_whose_worktree_is_elsewhere_stays(self):
        # 2026-12-23, first real run: the repo went, its worktree one folder on did not work.
        tree = os.path.join(self.e.home, "tree")
        d = self.repo_with_tree("tmp7mainrep", tree)
        line = self.run_low()[1].splitlines()[0]
        self.assertTrue(os.path.exists(d))
        self.assertIn("holds the repo of a worktree outside it", line)
        self.assertEqual(git("status", "--porcelain", cwd=tree), "")

    def test_a_repo_with_its_own_worktree_inside_or_a_copied_list_goes(self):
        inside = os.path.join(self.e.T, "tmp7inside1")
        self.repo_with_tree("tmp7inside1", os.path.join(inside, "tree"))
        # The copy carries the original's worktree list; that tree uses the original.
        tree = os.path.join(self.e.home, "tree")
        orig = self.repo_with_tree("tmp7orig_ab", tree)
        copy = os.path.join(self.e.T, "tmp7copy_ab")
        shutil.copytree(orig, copy, symlinks=True)
        age(copy, 30)
        self.run_low()
        self.assertEqual([os.path.exists(p) for p in (inside, copy, orig)], [False, False, True])

    def test_a_large_test_leak_with_no_git_still_goes_unsaved(self):
        # ASK-4229: 5.4 GB. Over what a save may take, and nothing in it is work.
        d = self.made("tmpw42leak_", 30)
        with open(os.path.join(d, "big"), "wb") as fh:
            fh.truncate(60 * 1024 * 1024)
        age(d, 30)
        self.run_low()
        self.assertFalse(os.path.exists(d))
        self.assertEqual(self.saved(), {})

    def test_a_shut_folder_that_hides_a_bare_repo_stays(self):
        d = os.path.join(self.e.T, "tmp7shutbar")
        shut = os.path.join(d, "shut")
        os.makedirs(shut)
        self.unpushed_bare(shut)
        age(d, 30)
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o700)
        self.run_low()
        self.assertEqual(stat.S_IMODE(os.lstat(shut).st_mode), 0)

    def test_idle_pytest_runs_in_the_user_temp_folder_go(self):
        old = self.made("pytest-of-me/pytest-7", 30)
        new = self.made("pytest-of-me/pytest-8", 30)
        with open(os.path.join(new, ".lock"), "w") as fh:
            fh.write(str(os.getpid()))
        other = self.made("pytest-of-me/notes", 30)
        self.run_low(ahead_h=2, argv=("--apply",))
        self.assertEqual([os.path.exists(p) for p in (old, new, other)], [False, True, True])

    def test_opencode_git_work_is_saved_or_kept_and_named(self):
        dirty = self.oc_clone("dirty")
        with open(os.path.join(dirty, "new.py"), "w") as fh:
            fh.write("x")
        ahead = self.oc_clone("ahead")
        git("checkout", "-q", "-b", "local", cwd=ahead)
        git("commit", "-q", "--allow-empty", "-m", "mine", cwd=ahead)
        git("checkout", "-q", "main", cwd=ahead)
        stash = self.oc_clone("stash")
        with open(os.path.join(stash, "a.txt"), "w") as fh:
            fh.write("changed")
        git("stash", "-q", cwd=stash)
        pack = self.made("opencode/salvage2.8ly9o0", 0, files=(".git/objects/pack/p.pack",))
        inner = os.path.join(self.oc, "inner")     # its remote is in the entry itself
        git("clone", "-q", "--bare", self.e.repo, os.path.join(inner, "o.git"))
        git("clone", "-q", os.path.join(inner, "o.git"), os.path.join(inner, "w"))
        # Clean and pushed, so only its registration in a repo elsewhere can keep it.
        main = os.path.join(self.e.home, "main")
        git("clone", "-q", self.e.repo, main)
        wt = os.path.join(self.oc, "wt")
        git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=main)
        for argv in (("--floor-check",), ("--apply",)):
            line = self.run_low(ahead_h=30, argv=argv)[1].splitlines()[0]
            self.assertIn("kept for git: 1 (", line)
            self.assertTrue(os.path.exists(os.path.join(wt, "a.txt")))
        self.assertEqual([d for d in (dirty, ahead, stash, pack, inner) if os.path.exists(d)], [])
        saved = self.saved()
        self.assertEqual(saved["new.py"], b"x")
        for name in (".git/refs/heads/local", ".git/refs/stash", ".git/objects/pack/p.pack"):
            self.assertIn(name, saved)

    def test_the_daily_run_keeps_a_registered_worktree_in_a_python_temp_dir(self):
        wt = os.path.join(self.e.T, "tmp7iqnmf83", "wt")
        os.makedirs(os.path.dirname(wt))
        git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=self.e.repo)
        age(os.path.dirname(wt), 30)
        out = self.run_low(argv=("--apply",))[1]
        self.assertTrue(os.path.exists(os.path.join(wt, "a.txt")))
        self.assertIn("kept for git: 1 (", out.splitlines()[0])


if __name__ == "__main__":
    unittest.main()

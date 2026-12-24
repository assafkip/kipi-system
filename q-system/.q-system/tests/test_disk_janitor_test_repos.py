#!/usr/bin/env python3
"""disk_janitor.py: the low-disk run takes the made-up repos that shell tests leave, and nothing
that could hold work (ASK-7444). Every case runs the real script on a temp HOME and temp folder."""
import importlib.util
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_disk_janitor_reclaim import SCRIPT, Env, age, git  # noqa: E402

RULE = "tmp-test-repos"


class TestRepos(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        # A real repo of ours, where the janitor looks for them.
        self.real = os.path.join(self.e.home, "projects", "consulting", "real")
        self.repo(self.real, "real work")

    def repo(self, path, text, *init):
        os.makedirs(path)
        git("init", "-q", "-b", "main", *init, cwd=path)
        with open(os.path.join(path, "f.txt"), "w") as fh:
            fh.write(text)
        git("add", ".", cwd=path)
        git("commit", "-qm", text, cwd=path)

    def leftover(self, name="tmp.Leftover12", hours=7):
        """What an updater test leaves: a skeleton, a clone of it with a commit of its own and
        an uncommitted file, a linked worktree, and a folder nobody can enter."""
        d = os.path.join(self.e.T, name)
        self.repo(os.path.join(d, "skel"), "skel " + name)
        git("clone", "-q", os.path.join(d, "skel"), os.path.join(d, "inst"))
        git("commit", "-q", "--allow-empty", "-m", "only here", cwd=os.path.join(d, "inst"))
        with open(os.path.join(d, "inst", "new.txt"), "w") as fh:
            fh.write("x")
        git("worktree", "add", "-q", "--detach", os.path.join(d, "out"), cwd=os.path.join(d, "skel"))
        age(d, hours)
        return d

    def janitor(self, low_disk=True, live=(), apply=True, rule=RULE):
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude, JANITOR_NO_NOTIFY="1",
                   JANITOR_LIVE=json.dumps(list(live)), JANITOR_FREE_GB="1" if low_disk else "100",
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1")
        mode = ["--floor-check", "--floor-gb", "5"] if low_disk and apply else ["--apply" if apply else "--dry"]
        r = subprocess.run([sys.executable, SCRIPT] + mode + ["--rules", rule, "--json"], capture_output=True,
                           text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def kept(self, d, tag):
        age(d, 7)
        out = self.janitor()
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn(tag, out)

    def test_a_leftover_of_a_test_goes_under_low_disk(self):
        d = self.leftover()
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

    def test_it_stays_until_it_is_six_hours_old(self):
        d = self.leftover(hours=5)
        self.assertIn("skip-young", self.janitor())
        self.assertTrue(os.path.isdir(d))

    def look(self, d):
        """What the janitor before this one did at each run: `git status`, which writes the index."""
        for repo in ("skel", "inst", "out"):
            f = os.path.join(d, repo, "f.txt")
            os.utime(f, (time.time() - 7 * 3600,) * 2)
            git("status", cwd=os.path.join(d, repo))
        self.assertGreater(os.stat(os.path.join(d, "skel", ".git")).st_mtime, time.time() - 600)

    def test_an_earlier_look_does_not_keep_it(self):
        d = self.leftover(hours=8)
        self.look(d)
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

    def test_a_commit_in_it_keeps_it(self):
        d = self.leftover(hours=8)
        git("commit", "-q", "--allow-empty", "-m", "new work", cwd=os.path.join(d, "inst"))
        self.assertIn("skip-young", self.janitor())
        self.assertTrue(os.path.isdir(d))

    def test_a_file_that_goes_during_the_look_makes_it_young(self):
        """Then something still works in there."""
        spec = importlib.util.spec_from_file_location("dj_clock", SCRIPT)
        dj = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dj)
        d = self.leftover(hours=8)
        ctx = mock.Mock(now=time.time())
        self.assertLess(dj.newest_written(ctx, d), ctx.now - 7 * 3600)
        with mock.patch.object(dj.os, "lstat", side_effect=FileNotFoundError):
            self.assertEqual(dj.newest_written(ctx, d), ctx.now)

    def test_it_stays_while_a_process_works_in_it(self):
        d = self.leftover()
        out = self.janitor(live=[os.path.join(d, "inst")])
        self.assertTrue(os.path.isdir(d), out)

    def test_a_remote_outside_the_folder_keeps_it(self):
        for n, url in enumerate(("https://github.com/x/y.git", "git@github.com:x/y.git", self.real,
                                 "file://" + self.real, "../../elsewhere.git")):
            with self.subTest(url):
                d = self.leftover("tmp.Remote%04d" % n)
                git("remote", "set-url", "origin", url, cwd=os.path.join(d, "inst"))
                self.kept(d, "skip-remote")

    def test_a_copy_of_a_real_repo_keeps_it(self):
        """The remote is gone, so only the first commit tells it from a made-up repo."""
        d = self.leftover()
        git("clone", "-q", self.real, os.path.join(d, "other"))
        git("remote", "remove", "origin", cwd=os.path.join(d, "other"))
        self.kept(d, "skip-real-repo")

    def test_a_worktree_of_a_repo_elsewhere_keeps_it(self):
        d = self.leftover()
        git("worktree", "add", "-q", "--detach", os.path.join(d, "outside"), cwd=self.real)
        self.kept(d, "skip-git-outside")

    def test_a_repo_whose_worktree_is_elsewhere_keeps_it(self):
        d = self.leftover()
        git("worktree", "add", "-q", "--detach", os.path.join(self.e.home, "wt"), cwd=os.path.join(d, "skel"))
        self.kept(d, "skip-git-outside")

    def test_another_name_at_the_top_keeps_it(self):
        d = self.leftover()
        with open(os.path.join(d, "my-notes.md"), "w") as fh:
            fh.write("work")
        self.kept(d, "skip-other-shape")

    def test_a_secret_keeps_it(self):
        d = self.leftover()
        with open(os.path.join(d, "inst", "id_rsa"), "w") as fh:
            fh.write("k")
        self.kept(d, "skip-secret")

    def test_what_cannot_be_read_keeps_it(self):
        d = self.leftover()
        shut = os.path.join(d, "inst", "locked")
        os.makedirs(shut)
        age(d, 7)
        os.chmod(shut, 0)
        self.addCleanup(lambda: os.path.isdir(shut) and os.chmod(shut, 0o700))
        self.assertIn("skip-unreadable", self.janitor())
        self.assertTrue(os.path.isdir(d))

    def test_a_broken_repo_keeps_it(self):
        d = self.leftover()
        with open(os.path.join(d, "skel", ".git", "refs", "heads", "main"), "w") as fh:
            fh.write("0" * 39 + "1\n")
        self.kept(d, "skip-git-error")

    def test_all_stay_when_a_real_repo_cannot_be_read(self):
        d = self.leftover()
        with open(os.path.join(self.real, ".git", "refs", "heads", "main"), "w") as fh:
            fh.write("0" * 39 + "1\n")
        self.kept(d, "skip-git-error")

    def test_a_folder_without_git_is_not_decided_here(self):
        d = os.path.join(self.e.T, "tmp.NoGit12345")
        os.makedirs(os.path.join(d, "inst"))
        os.makedirs(os.path.join(d, "skel"))
        self.kept(d, "skip-no-git")

    def test_looking_at_a_folder_does_not_make_it_young(self):
        """The low-disk run asked `git status`, which gave .git a new date, so nothing ever aged."""
        d = os.path.join(self.e.T, "tmp.OneRepo123")
        repo = os.path.join(d, "r")
        self.repo(repo, "kept: its branch is on no remote")
        age(d, 24 * 8)
        os.utime(os.path.join(repo, "f.txt"), (time.time() - 24 * 8 * 3600 + 5,) * 2)   # the index is stale
        before = os.stat(os.path.join(repo, ".git")).st_mtime
        self.assertIn("skip-unpushed", self.janitor(rule="tmp-mktemp-shell", low_disk=False))
        self.assertEqual(os.stat(os.path.join(repo, ".git")).st_mtime, before)


if __name__ == "__main__":
    unittest.main()

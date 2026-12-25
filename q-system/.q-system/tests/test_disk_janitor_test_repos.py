#!/usr/bin/env python3
"""disk_janitor.py: the low-disk run takes the made-up repos that shell tests leave, and nothing
that could hold work (ASK-7444). Every case runs the real script on a temp HOME and temp folder."""
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_disk_janitor_reclaim import SCRIPT, Env, age, git  # noqa: E402

RULE = "tmp-test-repos"
NO_GIT = "tmp-no-git"
CODEX = "codex-marketplace-work"


def git_as(author, committer, *args, cwd=None):
    """A git command with its own author and committer, to make a real address."""
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL=author,
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL=committer)
    return subprocess.run(["git", "-c", "maintenance.auto=false"] + list(args), cwd=cwd,
                          check=True, capture_output=True, text=True, env=env).stdout.strip()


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

    def shape1(self, name="tmp.Shape1234", full=False):
        """The made-up slide decks named in NO_GIT_SHAPES."""
        d = os.path.join(self.e.T, name)
        os.makedirs(d)
        for entry in ("base", "mine"):
            os.makedirs(os.path.join(d, entry))
        for entry in ("check.py", "make.py", "made-up.pdf", "base.txt", "mine.txt"):
            with open(os.path.join(d, entry), "w") as fh:
                fh.write("x")
        if full:
            for entry in ("build.py", "lesson.pptx", "note.md", "page.html", "p2.html"):
                with open(os.path.join(d, entry), "w") as fh:
                    fh.write("x")
            for entry in ("chrome", "none", "office", "words"):
                os.makedirs(os.path.join(d, entry))
        return d

    def shape2(self, name="tmp.Video12345"):
        """The video checker's fixture, with every optional name it may carry."""
        d = os.path.join(self.e.T, name)
        os.makedirs(d)
        os.makedirs(os.path.join(d, "frames"))
        for entry in ("main", "mine", "good", "poster", "poster.main", "poster.mine",
                      "no-sound", "no-sound.main", "no-sound.mine"):
            with open(os.path.join(d, entry), "w") as fh:
                fh.write("x")
        for stem in ("dash", "no-label", "no-source", "nothing", "scene-gap",
                     "too-loud", "too-quiet"):
            for suffix in ("", ".main", ".mine"):
                with open(os.path.join(d, stem + suffix), "w") as fh:
                    fh.write("x")
        for entry in ("home", "page", "rest"):
            os.makedirs(os.path.join(d, entry))
        return d

    def unknown(self, name="tmp.Unknown123"):
        """A folder whose top-level names are no TEST_REPO_SHAPES entry."""
        d = os.path.join(self.e.T, name)
        self.repo(os.path.join(d, "repo"), "made up")
        return d

    def janitor(self, low_disk=True, live=(), apply=True, rule=RULE, ahead_h=7):
        # ctime cannot be set back, so the janitor's clock moves instead: an
        # age(d, hours) fixture has that many hours of ctime age too.
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude, JANITOR_NO_NOTIFY="1",
                   JANITOR_LIVE=json.dumps(list(live)), JANITOR_FREE_GB="1" if low_disk else "100",
                   JANITOR_NOW=str(time.time() + ahead_h * 3600),
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1")
        mode = ["--floor-check", "--floor-gb", "5"] if low_disk and apply else ["--apply" if apply else "--dry"]
        r = subprocess.run([sys.executable, SCRIPT] + mode + ["--rules", rule, "--json"], capture_output=True,
                           text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def freshen(self, path, ahead_h):
        """Give the files a write just before the moved clock, after age() made them old."""
        at = time.time() + ahead_h * 3600 - 60
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    os.utime(os.path.join(root, name), (at, at), follow_symlinks=False)
                except OSError:
                    pass

    def kept(self, d, tag):
        age(d, 7)
        out = self.janitor()
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn(tag, out)

    def test_a_leftover_of_a_test_goes_under_low_disk(self):
        d = self.leftover()
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

    def test_it_stays_until_it_is_three_hours_old(self):
        d = self.leftover(hours=2.5)
        self.assertIn("skip-young", self.janitor(ahead_h=2.5))
        self.assertTrue(os.path.isdir(d))

    def test_the_daily_run_waits_six_hours(self):
        young = self.leftover("tmp.Young1234", hours=5)
        self.assertIn("skip-young", self.janitor(low_disk=False, ahead_h=5))
        self.assertTrue(os.path.isdir(young))
        # The next run is at seven hours, so move the five-hour folder out of
        # the rule's way; its ctime is now and would read as seven hours old.
        os.rename(young, os.path.join(self.e.td.name, "young-kept"))
        old = self.leftover("tmp.Leftover34", hours=7)
        out = self.janitor(low_disk=False, ahead_h=7)
        self.assertFalse(os.path.exists(old), out)

    def test_an_unknown_shape_with_test_addresses_goes(self):
        d = self.unknown()
        age(d, 7)
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

    def test_an_unknown_shape_with_sweep_test_local_goes(self):
        d = self.unknown()
        git_as("sweep@test.local", "sweep@test.local", "commit", "-q", "--allow-empty",
               "-m", "shell test", cwd=os.path.join(d, "repo"))
        age(d, 7)
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

    def test_an_unknown_shape_with_the_machines_local_identity_stays(self):
        d = self.unknown()
        git_as("someone@Some-Mac.local", "someone@Some-Mac.local", "commit", "-q",
               "--allow-empty", "-m", "real work", cwd=os.path.join(d, "repo"))
        self.kept(d, "skip-other-shape")

    def test_an_unknown_shape_with_a_real_author_stays(self):
        d = self.unknown()
        git_as("t@t.co", "t@t", "commit", "-q", "--allow-empty", "-m", "real author",
               cwd=os.path.join(d, "repo"))
        self.kept(d, "skip-other-shape")

    def test_an_unknown_shape_with_only_a_real_committer_stays(self):
        d = self.unknown()
        git_as("t@t", "t@t.co", "commit", "-q", "--allow-empty", "-m", "real committer",
               cwd=os.path.join(d, "repo"))
        self.kept(d, "skip-other-shape")

    def test_a_real_address_only_in_the_reflog_stays(self):
        d = self.unknown()
        repo = os.path.join(d, "repo")
        git_as("t@t.co", "t@t.co", "commit", "-q", "--allow-empty", "-m", "reflog only", cwd=repo)
        git("reset", "-q", "--hard", "HEAD~1", cwd=repo)
        self.kept(d, "skip-other-shape")

    def test_an_empty_repo_with_no_remote_goes(self):
        d = os.path.join(self.e.T, "tmp.EmptyRepo12")
        repo = os.path.join(d, "repo")
        os.makedirs(repo)
        git("init", "-q", "-b", "main", cwd=repo)
        age(d, 7)
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

    def test_an_empty_repo_with_a_remote_inside_stays(self):
        d = os.path.join(self.e.T, "tmp.EmptyRepo34")
        repo = os.path.join(d, "repo")
        os.makedirs(repo)
        git("init", "-q", "-b", "main", cwd=repo)
        git("remote", "add", "origin", os.path.join(d, "origin.git"), cwd=repo)
        age(d, 7)
        out = self.janitor()
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-other-shape", out)

    def test_an_unknown_shape_with_a_remote_outside_stays(self):
        d = self.unknown()
        git("remote", "add", "origin", self.real, cwd=os.path.join(d, "repo"))
        self.kept(d, "skip-remote")

    def test_a_no_git_folder_goes_at_three_and_a_half_hours_under_low_disk(self):
        d = self.shape1("tmp.NoGit12345")
        age(d, 3.5)
        out = self.janitor(rule=NO_GIT, ahead_h=3.5)
        self.assertFalse(os.path.exists(d), out)

    def test_a_no_git_folder_stays_at_two_and_a_half_hours_under_low_disk(self):
        d = self.shape1("tmp.NoGit23456")
        age(d, 2.5)
        out = self.janitor(rule=NO_GIT, ahead_h=2.5)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-young", out)

    def test_the_daily_run_takes_a_no_git_folder_at_seven_hours(self):
        d = self.shape1("tmp.NoGit34567")
        age(d, 7)
        out = self.janitor(low_disk=False, rule=NO_GIT, ahead_h=7)
        self.assertFalse(os.path.exists(d), out)

    def test_the_daily_run_keeps_a_no_git_folder_at_five_hours(self):
        d = self.shape1("tmp.NoGit45678")
        age(d, 5)
        out = self.janitor(low_disk=False, rule=NO_GIT, ahead_h=5)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-young", out)

    def test_a_no_git_folder_moved_or_copied_in_with_old_times_waits_for_the_clock(self):
        for how in ("move", "copy"):
            with self.subTest(how=how):
                src = self.shape1("tmp.Source" + how)
                age(src, 7)
                d = os.path.join(self.e.T, "tmp.NoGitMoved" if how == "move" else "tmp.NoGitCopied")
                if how == "move":
                    os.rename(src, d)
                else:
                    shutil.copytree(src, d, copy_function=shutil.copy2)
                out = self.janitor(rule=NO_GIT, ahead_h=0)
                self.assertTrue(os.path.isdir(d), out)
                self.assertIn("skip-young", out)
                out = self.janitor(rule=NO_GIT, ahead_h=7)
                self.assertFalse(os.path.exists(d), out)

    def test_an_unknown_repo_moved_or_copied_in_with_old_times_waits_for_the_clock(self):
        for how in ("move", "copy"):
            with self.subTest(how=how):
                src = os.path.join(self.e.td.name, "unknown-" + how)
                self.repo(os.path.join(src, "repo"), "made up")
                age(src, 7)
                d = os.path.join(self.e.T, "tmp.MovedRepo" if how == "move" else "tmp.CopiedRepo")
                if how == "move":
                    os.rename(src, d)
                else:
                    shutil.copytree(src, d, copy_function=shutil.copy2)
                out = self.janitor(ahead_h=0)
                self.assertTrue(os.path.isdir(d), out)
                self.assertIn("skip-young", out)
                out = self.janitor(ahead_h=7)
                self.assertFalse(os.path.exists(d), out)

    def test_shape_one_with_all_allowed_names_goes(self):
        d = self.shape1("tmp.ShapeFull1", full=True)
        age(d, 7)
        out = self.janitor(low_disk=False, rule=NO_GIT)
        self.assertFalse(os.path.exists(d), out)

    def test_the_video_shape_goes(self):
        d = self.shape2()
        age(d, 7)
        out = self.janitor(low_disk=False, rule=NO_GIT)
        self.assertFalse(os.path.exists(d), out)

    def test_an_empty_folder_goes(self):
        d = os.path.join(self.e.T, "tmp.Empty12345")
        os.makedirs(d)
        age(d, 7)
        out = self.janitor(low_disk=False, rule=NO_GIT)
        self.assertFalse(os.path.exists(d), out)

    def test_shape_one_missing_a_required_name_stays(self):
        d = self.shape1("tmp.Missing123")
        os.rmdir(os.path.join(d, "base"))
        age(d, 7)
        out = self.janitor(low_disk=False, rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-other-shape", out)

    def test_shape_one_plus_an_unknown_name_stays(self):
        d = self.shape1("tmp.Contract123")
        with open(os.path.join(d, "contract.pdf"), "w") as fh:
            fh.write("work")
        age(d, 7)
        out = self.janitor(low_disk=False, rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-other-shape", out)

    def test_documents_mail_media_and_unknown_scripts_stay_in_the_daily_run(self):
        cases = (
            ("tmp.Notes12345", ("notes.docx",)),
            ("tmp.Mail123456", ("mail.eml",)),
            ("tmp.Movie12345", ("clip.mp4",)),
            ("tmp.Scripts123", ("run.sh", "helper.py")),
        )
        for name, filenames in cases:
            with self.subTest(filenames=filenames):
                d = os.path.join(self.e.T, name)
                os.makedirs(d)
                for filename in filenames:
                    with open(os.path.join(d, filename), "w") as fh:
                        fh.write("work")
                age(d, 7)
                out = self.janitor(low_disk=False, rule=NO_GIT)
                self.assertTrue(os.path.isdir(d), out)
                self.assertIn("skip-other-shape", out)

    def test_a_secret_inside_a_no_git_folder_keeps_it(self):
        d = self.shape1("tmp.NoGit56789")
        with open(os.path.join(d, ".env"), "w") as fh:
            fh.write("TOKEN=local")
        age(d, 7)
        out = self.janitor(rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-secret", out)

    def test_a_git_three_levels_down_keeps_a_no_git_folder(self):
        d = self.shape1("tmp.NoGit67890")
        os.makedirs(os.path.join(d, "base", "b", "c", ".git"))
        age(d, 7)
        out = self.janitor(rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-git", out)

    def test_a_no_git_folder_stays_while_a_process_has_it_open(self):
        d = self.shape1("tmp.NoGit78901")
        age(d, 7)
        out = self.janitor(rule=NO_GIT, live=[os.path.join(d, "base.txt")])
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-live", out)

    def test_a_no_git_folder_that_cannot_be_read_stays(self):
        d = self.shape1("tmp.NoGit89012")
        shut = os.path.join(d, "chrome", "locked")
        os.makedirs(shut)
        age(d, 7)
        os.chmod(shut, 0)
        self.addCleanup(lambda: os.path.isdir(shut) and os.chmod(shut, 0o700))
        out = self.janitor(rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-unreadable", out)

    def test_a_package_pem_keeps_the_folder(self):
        """A name under site-packages proves nothing: a key can be added to that file.
        test_disk_janitor_packages.py holds the check by content for the saves."""
        d = self.shape1("tmp.SitePkg123")
        pkg = os.path.join(d, "chrome", "lib", "python3.11", "site-packages", "certifi")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "cacert.pem"), "w") as fh:
            fh.write("public")
        age(d, 7)
        out = self.janitor(rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-secret", out)

    def test_an_env_under_site_packages_is_still_a_secret(self):
        d = self.shape1("tmp.SitePkg234")
        pkg = os.path.join(d, "chrome", "lib", "python3.11", "site-packages", "certifi")
        os.makedirs(pkg)
        with open(os.path.join(pkg, ".env"), "w") as fh:
            fh.write("TOKEN=local")
        age(d, 7)
        out = self.janitor(rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-secret", out)

    def test_a_pem_outside_site_packages_is_still_a_secret(self):
        d = self.shape1("tmp.SitePkg345")
        pkg = os.path.join(d, "office", "certifi")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "cacert.pem"), "w") as fh:
            fh.write("private")
        age(d, 7)
        out = self.janitor(rule=NO_GIT)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-secret", out)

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
        # Only what the commit wrote moves with the clock. Freshening every file kept the
        # folder young without any commit (PR 1745 review).
        now = time.time()
        for root, _dirs, files in os.walk(os.path.join(d, "inst", ".git")):
            for name in files:
                full = os.path.join(root, name)
                if os.stat(full).st_mtime > now - 60:
                    os.utime(full, (now + 8 * 3600 - 60,) * 2)
        self.assertIn("skip-young", self.janitor(ahead_h=8))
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

    def test_an_extra_name_does_not_keep_a_folder_of_test_commits(self):
        d = self.leftover()
        with open(os.path.join(d, "my-notes.md"), "w") as fh:
            fh.write("work")
        age(d, 7)
        out = self.janitor()
        self.assertFalse(os.path.exists(d), out)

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


class CodexMarketplaceWork(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.market = os.path.join(self.e.home, ".codex", ".tmp", "marketplaces")
        self.staging = os.path.join(self.market, ".staging")
        os.makedirs(self.staging)

    def work(self, kind, suffix, hours=7, fresh=False):
        parent = self.staging if kind == "upgrade" else self.market
        d = os.path.join(parent, "marketplace-%s-%s" % (kind, suffix))
        deep = os.path.join(d, "a", "b")
        os.makedirs(deep)
        with open(os.path.join(deep, "old.txt"), "w") as fh:
            fh.write("old")
        age(d, hours)
        if fresh:
            with open(os.path.join(deep, "new.txt"), "w") as fh:
                fh.write("new")
        return d

    def janitor(self, low_disk=False, open_files=False, ahead_h=7, lsof_exit=0,
                lsof_out="held", lsof_err=""):
        bindir = os.path.join(self.e.td.name, "bin")
        os.makedirs(bindir, exist_ok=True)
        lsof = os.path.join(bindir, "lsof")
        script = "#!/bin/sh\n"
        if lsof_out:
            script += "printf '%%s\\n' %s\n" % shlex.quote(lsof_out)
        if lsof_err:
            script += "printf '%%s\\n' %s >&2\n" % shlex.quote(lsof_err)
        script += "exit %d\n" % lsof_exit
        with open(lsof, "w") as fh:
            fh.write(script)
        os.chmod(lsof, 0o755)
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude,
                   JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="1" if low_disk else "100",
                   JANITOR_LIVE="[]", JANITOR_NO_OPENFILES="0" if open_files else "1",
                   JANITOR_NOW=str(time.time() + ahead_h * 3600),
                   JANITOR_NO_UV="1")
        if open_files:
            env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
        mode = ["--floor-check", "--floor-gb", "5"] if low_disk else ["--apply"]
        r = subprocess.run([sys.executable, SCRIPT] + mode + ["--rules", CODEX, "--json"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def test_codex_marketplace_work_of_both_kinds_goes_at_seven_hours(self):
        upgrade = self.work("upgrade", "Old001")
        backup = self.work("backup", "Old002")
        self.janitor()
        self.assertFalse(os.path.exists(upgrade))
        self.assertFalse(os.path.exists(backup))

    def test_codex_marketplace_work_of_both_kinds_stays_at_five_hours(self):
        upgrade = self.work("upgrade", "Five01", hours=5)
        backup = self.work("backup", "Five02", hours=5)
        self.janitor(ahead_h=5)
        self.assertTrue(os.path.isdir(upgrade))
        self.assertTrue(os.path.isdir(backup))

    def test_codex_marketplace_work_of_both_kinds_goes_at_four_hours_under_low_disk(self):
        upgrade = self.work("upgrade", "Four01", hours=4)
        backup = self.work("backup", "Four02", hours=4)
        self.janitor(low_disk=True, ahead_h=4)
        self.assertFalse(os.path.exists(upgrade))
        self.assertFalse(os.path.exists(backup))

    def test_a_backup_renamed_into_place_with_old_contents_waits_for_the_clock(self):
        live = os.path.join(self.market, "live-marketplace")
        deep = os.path.join(live, "plugins", "old")
        os.makedirs(deep)
        with open(os.path.join(deep, "old.txt"), "w") as fh:
            fh.write("old")
        age(live, 7)
        backup = os.path.join(self.market, "marketplace-backup-New123")
        os.rename(live, backup)
        out = self.janitor(ahead_h=0)
        self.assertTrue(os.path.isdir(backup), out)
        self.assertIn("skip-young", out)
        out = self.janitor(ahead_h=6.1)
        self.assertFalse(os.path.exists(backup), out)

    def test_a_fresh_file_deep_inside_keeps_codex_marketplace_work(self):
        d = self.work("upgrade", "Fresh1", fresh=True)
        at = time.time() + 7 * 3600 - 60
        os.utime(os.path.join(d, "a", "b", "new.txt"), (at, at))
        out = self.janitor()
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-young", out)

    def test_codex_leaves_live_marketplaces_staging_locks_and_config_alone(self):
        upgrade = self.work("upgrade", "Gone01")
        backup = self.work("backup", "Gone02")
        survivors = [os.path.join(self.staging, "other-old-folder"),
                     os.path.join(self.staging, "marketplace-backup-Wrong1"),
                     os.path.join(self.market, "marketplace-upgrade-Wrong2"),
                     os.path.join(self.staging, "marketplace-upgrade-Lock01.lock"),
                     os.path.join(self.market, "marketplace-backup-Lock02.lock"),
                     os.path.join(self.market, "config.toml")]
        survivors += [os.path.join(self.market, name) for name in
                      ("kipi", "openai-codex", "claude-plugins-official", "knowledge-work-plugins")]
        survivors += [os.path.join(self.e.home, ".codex", ".tmp", "plugins", "plugin"),
                      os.path.join(self.e.home, ".codex", ".tmp", "git-abc123", "repo"),
                      os.path.join(self.e.home, ".codex", "auth.json"),
                      os.path.join(self.e.home, ".codex", "config.toml")]
        for path in survivors:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.splitext(path)[1] or os.path.basename(path).startswith(("auth", "config")):
                with open(path, "w") as fh:
                    fh.write("keep")
            else:
                os.makedirs(path, exist_ok=True)
                with open(os.path.join(path, "f.txt"), "w") as fh:
                    fh.write("keep")
        age(self.market, 7)
        age(os.path.join(self.e.home, ".codex", ".tmp", "plugins"), 7)
        age(os.path.join(self.e.home, ".codex", ".tmp", "git-abc123"), 7)
        self.janitor()
        self.assertFalse(os.path.exists(upgrade))
        self.assertFalse(os.path.exists(backup))
        self.assertTrue(os.path.isdir(self.staging))
        for path in survivors:
            self.assertTrue(os.path.lexists(path), path)

    def test_a_codex_work_symlink_stays_with_its_target(self):
        target = os.path.join(self.e.home, "codex-symlink-target")
        os.makedirs(target)
        with open(os.path.join(target, "work.txt"), "w") as fh:
            fh.write("keep")
        age(target, 7)
        link = os.path.join(self.staging, "marketplace-upgrade-Link12")
        os.symlink(target, link)
        age(link, 7)
        self.janitor()
        self.assertTrue(os.path.islink(link))
        self.assertTrue(os.path.isdir(target))
        self.assertTrue(os.path.exists(os.path.join(target, "work.txt")))

    def test_codex_marketplace_work_stays_when_lsof_sees_an_open_file(self):
        d = self.work("backup", "Open01")
        out = self.janitor(open_files=True)
        self.assertTrue(os.path.isdir(d), out)
        self.assertIn("skip-open-files", out)

    def test_codex_marketplace_work_stays_when_lsof_fails_or_warns(self):
        cases = (("Exit02", 2, "", "lsof: status error"),
                 ("Exit02Quiet", 2, "", ""),
                 ("Warn01", 0, "", "lsof: a warning"))
        for suffix, code, stdout, stderr in cases:
            with self.subTest(code=code, stderr=stderr):
                d = self.work("backup", suffix)
                out = self.janitor(open_files=True, lsof_exit=code,
                                   lsof_out=stdout, lsof_err=stderr)
                self.assertTrue(os.path.isdir(d), out)
                self.assertIn("skip-open-files", out)

    @unittest.skipUnless(sys.platform == "darwin" and os.getuid(), "macOS's lsof, as a plain user")
    def test_the_real_lsof_that_cannot_look_inside_is_no_answer(self):
        """PR 1745 review: -w hid the warning, and a held file read as nothing open."""
        spec = importlib.util.spec_from_file_location("janitor_for_lsof", SCRIPT)
        dj = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dj)
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top, True)
        shut = os.path.join(top, "sub")
        os.mkdir(shut)
        with mock.patch.dict(os.environ):
            os.environ.pop("JANITOR_NO_OPENFILES", None)
            self.assertIsNone(dj.open_files_problem(top))
            with open(os.path.join(shut, "f"), "w"):
                os.chmod(shut, 0)
                self.addCleanup(lambda: os.path.isdir(shut) and os.chmod(shut, 0o700))
                try:
                    self.assertIsNotNone(dj.open_files_problem(top))
                finally:
                    os.chmod(shut, 0o700)

    def test_codex_marketplace_work_goes_when_lsof_finds_nothing(self):
        d = self.work("backup", "None01")
        out = self.janitor(open_files=True, lsof_exit=1, lsof_out="", lsof_err="")
        self.assertFalse(os.path.exists(d), out)


if __name__ == "__main__":
    unittest.main()
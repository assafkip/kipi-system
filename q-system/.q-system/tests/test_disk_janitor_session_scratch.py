#!/usr/bin/env python3
"""Session scratch named by 12 digits, and orphans found by their record (ASK-7790, C15).

SCAR, 2026-12-22: the claude-session-scratch rule took only a parent named with a
session UUID. Claude Code had moved to /private/tmp/claude-<uid>/s/<12 digits>, so
2,204 folders (5.5 GB) were never considered, with the switch on. The digits are the
first 8 bytes of sha256(session UUID), big endian, mod 10^12: measured, 1,852 of the
2,204 matched a session known on this Mac.

Everything runs on a throwaway HOME and temp base. No live folder is read.
"""
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, Env, _load, age, fingerprint  # noqa: E402

# A real pair, read off this Mac on 2026-12-22 (the session that wrote this test).
MEASURED = ("81cc1c23-159c-4f3c-8e50-a6e382653705", "356927675798")
# Nobody's session. The janitor reads the real process table even under test, so a
# fixture named after a session that is running reads as live, and rightly stays.
SID, SHORT = "0badc0de-0000-4000-8000-000000007790", "501479420040"
RULE = "claude-session-scratch"


class ShortSessionScratch(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.reg = os.path.join(self.e.home, ".claude", "sessions")
        os.makedirs(self.reg)
        with open(os.path.join(self.e.home, ".config", "kipi", "disk-janitor.json"), "w") as fh:
            json.dump({"session_scratch_apply": True}, fh)

    def scratch(self, name, hours=12):
        d = os.path.join(self.e.claude, "s", name, "scratchpad")
        os.makedirs(d)
        with open(os.path.join(d, "f.txt"), "w") as fh:
            fh.write("x")
        age(d, hours)
        return d

    def register(self, sid, pid):
        with open(os.path.join(self.reg, "%d.json" % pid), "w") as fh:
            json.dump({"pid": pid, "sessionId": sid}, fh)

    def test_the_derivation_matches_the_measured_pair(self):
        self.assertEqual(_load("janitor_sid", SCRIPT).short_session_id(MEASURED[0]), MEASURED[1])

    def test_an_ended_sessions_folder_goes(self):
        d = self.scratch(SHORT)
        r = self.e.run(RULE)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))

    def test_a_registered_live_sessions_folder_stays(self):
        self.register(SID, os.getpid())
        d, other = self.scratch(SHORT), self.scratch("000000000001")
        self.e.run(RULE)
        self.assertTrue(os.path.exists(d))
        self.assertFalse(os.path.exists(other), "control: the run does delete")

    def test_a_session_named_only_in_a_live_path_stays(self):
        # A headless run is not always in the registry; an open transcript names it.
        d = self.scratch(SHORT)
        self.e.run(RULE, live=["/x/.claude/projects/p/%s.jsonl" % SID])
        self.assertTrue(os.path.exists(d))

    def test_a_folder_written_in_the_last_six_hours_stays(self):
        d = self.scratch(SHORT, hours=2)
        self.e.run(RULE)
        self.assertTrue(os.path.exists(d))

    def test_a_folder_a_process_is_in_stays(self):
        d = self.scratch("000000000002")
        self.e.run(RULE, live=[d])
        self.assertTrue(os.path.exists(d))

    def test_unknown_liveness_keeps_every_folder(self):
        with open(os.path.join(self.reg, "%d.json" % os.getpid()), "w") as fh:
            fh.write("{not json")
        d = self.scratch(SHORT)
        self.e.run(RULE)
        self.assertTrue(os.path.exists(d))

    def test_another_name_under_s_is_not_a_session(self):
        for name in ("notes", "12345", "1234567890123"):
            d = self.scratch(name)
            self.e.run(RULE)
            self.assertTrue(os.path.exists(d), name)


class GitWorkInScratch(unittest.TestCase):
    """2026-12-22: of 2,204 session folders, one held a live worktree of the fleet's repo
    and one a clone with a commit no remote had. 3,654 other repos in them were test
    fixtures, so "holds a .git" cannot be the question."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        with open(os.path.join(self.e.home, ".config", "kipi", "disk-janitor.json"), "w") as fh:
            json.dump({"session_scratch_apply": True}, fh)
        self.pad = os.path.join(self.e.claude, "s", SHORT, "scratchpad")
        os.makedirs(self.pad)
        # No registry means "cannot tell which sessions run", and that keeps everything.
        os.makedirs(os.path.join(self.e.home, ".claude", "sessions"))

    def git(self, *args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd,
                       check=True, capture_output=True)

    def repo(self, name, url=None, pushed=False):
        d = os.path.join(self.pad, "deep", name)
        os.makedirs(d)
        self.git("init", "-q", cwd=d)
        with open(os.path.join(d, "a"), "w") as fh:
            fh.write("x")
        self.git("add", ".", cwd=d)
        self.git("commit", "-qm", "c", cwd=d)
        if url:
            self.git("remote", "add", "origin", url, cwd=d)
        if pushed:
            self.git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=d)
        return d

    def kept(self):
        # The clock moves, not the files: age() does not reach files this deep, and a
        # folder kept for being new would pass every "keeps it" test here for nothing.
        os.environ["JANITOR_NOW"] = str(time.time() + 12 * 3600)
        self.addCleanup(os.environ.pop, "JANITOR_NOW", None)
        r = self.e.run(RULE)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return os.path.exists(self.pad)

    def test_a_worktree_of_a_repo_outside_keeps_it(self):
        self.git("worktree", "add", "-q", "--detach", os.path.join(self.pad, "wt"), cwd=self.e.repo)
        self.assertTrue(self.kept())

    def test_a_clone_with_a_commit_no_remote_has_keeps_it(self):
        self.repo("clone", url="https://github.com/o/r.git")
        self.assertTrue(self.kept())

    def test_a_clone_with_uncommitted_work_keeps_it(self):
        d = self.repo("clone", url="git@github.com:o/r.git", pushed=True)
        with open(os.path.join(d, "new"), "w") as fh:
            fh.write("x")
        self.assertTrue(self.kept())

    def test_a_clone_whose_work_is_all_pushed_does_not(self):
        self.repo("clone", url="https://github.com/o/r.git", pushed=True)
        self.assertFalse(self.kept())

    def test_a_test_fixture_repo_does_not(self):
        self.repo("no-remote")
        self.repo("local-remote", url=os.path.join(self.pad, "origin.git"))
        self.assertFalse(self.kept())

    def test_a_repo_whose_config_git_cannot_read_keeps_it(self):
        d = self.repo("clone", url="https://github.com/o/r.git", pushed=True)
        with open(os.path.join(d, ".git", "config"), "a") as fh:
            fh.write("[broken\n")
        self.assertTrue(self.kept())

    def test_the_released_rule_asks_the_same_question(self):
        d = os.path.dirname(self.repo("clone", url="https://github.com/o/r.git"))
        with open(os.path.join(d, ".scratch-released"), "w") as fh:
            fh.write("x")
        self.e.run("scratch-released")
        self.assertTrue(os.path.exists(d))


class OrphansByRecord(unittest.TestCase):
    """The reaper says "disk_janitor.py deletes it" for any archived orphan, so the
    janitor must look where the record points, not in five parents of its own."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def orphan(self, parent, name, recorded=True):
        d = os.path.join(parent, name)
        os.makedirs(d)
        with open(os.path.join(d, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % os.path.join(self.e.repo, ".git", "worktrees", name))
        tar = os.path.join(self.e.home, name + ".tgz")
        with open(tar, "w") as fh:
            fh.write("x")
        if recorded:
            with open(os.path.join(self.e.home, ".config", "kipi", "worktree-orphans.jsonl"), "a") as fh:
                fh.write(json.dumps({"tree": os.path.realpath(d), "tar": tar, "verified": True,
                                     "fingerprint": fingerprint(d)}) + "\n")
        return d

    def test_an_archived_orphan_goes_wherever_it_is(self):
        projects = os.path.join(self.e.home, "projects")
        gone = self.orphan(projects, "kipi-road99")
        kept = self.orphan(projects, "kipi-road98", recorded=False)
        r = self.e.run("reaper-orphans")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(gone))
        self.assertTrue(os.path.exists(kept))

    def test_a_record_outside_home_and_temp_is_refused(self):
        d = self.orphan(os.path.join(os.path.dirname(self.e.home), "other-volume"), "t")
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(d))


class SharedTemp(unittest.TestCase):
    """/private/tmp as one place. 2026-12-22: 5.8 GB of idle ticket scratch and 0.8 GB of
    pytest folders sat there while the disk fell to 6.7 GB, and no rule looked. People keep
    files there too (reports, homework), so a folder goes only when its name says a fleet
    lane made it and no document in it is the only copy."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.projects = os.path.join(self.e.home, "projects", "somerepo")
        os.makedirs(self.projects)
        with open(os.path.join(self.projects, "tracked.pdf"), "w") as fh:
            fh.write("in git")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"]):
            subprocess.run(["git", *args], cwd=self.projects, check=True)

    def folder(self, *parts, hours=30, name="f.txt", text="x"):
        d = os.path.join(self.e.systmp, *parts)
        os.makedirs(d)
        with open(os.path.join(d, name), "w") as fh:
            fh.write(text)
        age(d, hours)
        return d

    def gone(self, d, rule="systmp-ticket-scratch", live=()):
        # ctime cannot be set, so the clock moves forward instead of the files back.
        os.environ["JANITOR_NOW"] = str(time.time() + 30 * 3600)
        self.addCleanup(os.environ.pop, "JANITOR_NOW", None)
        r = self.e.run(rule, live=live)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return not os.path.exists(d)

    def test_idle_ticket_scratch_goes(self):
        self.assertTrue(self.gone(self.folder("ask7392-home4-nAPWtR")))

    def test_idle_ticket_scratch_under_the_shared_opencode_folder_goes(self):
        self.assertTrue(self.gone(self.folder("opencode", "red-ask7587-full.2Jjo1L")))
        self.assertTrue(os.path.isdir(os.path.join(self.e.systmp, "opencode")))

    def test_a_folder_with_no_ticket_in_its_name_stays(self):
        d = self.folder("ai-threat-reports")
        flask = self.folder("task-2026-notes")     # "ask-2026" is inside a word
        self.folder("ask7392-x")
        self.assertFalse(self.gone(d))
        self.assertTrue(os.path.exists(flask))

    def test_a_document_git_does_not_hold_keeps_its_folder(self):
        d = self.folder("ask7311-clients", "docs", name="pricing.docx", text="only copy")
        self.assertFalse(self.gone(d))

    def test_a_document_git_holds_is_a_copy_and_does_not(self):
        d = self.folder("ask7311-base", name="copied-name.PDF", text="in git")
        self.assertTrue(self.gone(d))

    def test_an_unread_document_check_keeps_the_folder(self):
        os.rename(os.path.join(self.projects, ".git"), os.path.join(self.projects, "nogit"))
        d = self.folder("ask7311-base", name="copied.pdf", text="in git")
        self.assertFalse(self.gone(d))

    def test_ticket_scratch_with_unpushed_commits_stays(self):
        d = self.folder("ask7001-clone")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"]):
            subprocess.run(["git", *args], cwd=d, check=True)
        self.assertFalse(self.gone(d))

    def test_ticket_scratch_a_process_is_in_stays(self):
        d = self.folder("ask7001-live")
        self.assertFalse(self.gone(d, live=[os.path.join(d, "f.txt")]))

    def test_an_idle_pytest_run_goes_and_its_parent_stays(self):
        d = self.folder("pytest-of-me", "pytest-41")
        self.assertTrue(self.gone(d, rule="systmp-pytest"))
        self.assertTrue(os.path.isdir(os.path.dirname(d)))


class ReleasedScratch(unittest.TestCase):
    """A finished lane's folder inside a session that still runs. The session rule keeps the
    whole scratchpad, so the lane that owns a folder says it is done with a marker file."""

    def folder(self, name, marker):
        d = os.path.join(self.e.claude, "s", SHORT, "scratchpad", name)
        os.makedirs(d)
        with open(os.path.join(d, ".scratch-released" if marker else "f.txt"), "w") as fh:
            fh.write("x")
        return d

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def test_only_a_released_folder_goes(self):
        done, busy = self.folder("done", True), self.folder("busy", False)
        self.e.run("scratch-released")
        self.assertFalse(os.path.exists(done))
        self.assertTrue(os.path.exists(busy))

    def test_a_released_folder_a_process_is_in_stays(self):
        done = self.folder("done", True)
        self.e.run("scratch-released", live=[done])
        self.assertTrue(os.path.exists(done))

    def test_a_released_folder_holding_a_tree_of_a_repo_outside_it_stays(self):
        done = self.folder("done", True)
        subprocess.run(["git", "worktree", "add", "-q", "--detach", os.path.join(done, "wt")],
                       cwd=self.e.repo, check=True)
        self.e.run("scratch-released")
        self.assertTrue(os.path.exists(done))


if __name__ == "__main__":
    unittest.main()

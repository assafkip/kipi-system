#!/usr/bin/env python3
"""Session scratch named by 12 digits, and the proof that scratch is recoverable.

SCAR, 2026-12-22: the claude-session-scratch rule took only a parent named with a
session UUID. Claude Code had moved to /private/tmp/claude-<uid>/s/<12 digits>, so
2,204 folders (5.5 GB) were never considered, with the switch on. The digits are the
first 8 bytes of sha256(session UUID), big endian, mod 10^12: measured, 1,852 of the
2,204 matched a session known on this Mac.

The four scratch rules delete only what is recoverable: a blob reachable from a
fleet remote ref, or a copy in the salvage store that was read back.

Everything runs on a throwaway HOME and temp base. No live folder is read.
"""
import contextlib
import glob
import io
import json
import os
import subprocess
import sys
import tarfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, Env, _load, age, fingerprint  # noqa: E402

# A real pair, read off this Mac on 2026-12-22 (the session that wrote this test).
MEASURED = ("81cc1c23-159c-4f3c-8e50-a6e382653705", "356927675798")
# Nobody's session. The janitor reads the real process table even under test, so a
# fixture named after a session that is running reads as live, and rightly stays.
SID, SHORT = "0badc0de-0000-4000-8000-000000007790", "501479420040"
RULE = "claude-session-scratch"


def git_cmd(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   cwd=cwd, check=True, capture_output=True)


def make_fleet(home, files):
    """A repo at <home>/projects/fleet with files committed on main, and
    refs/remotes/origin/main pointing at that commit."""
    repo = os.path.join(home, "projects", "fleet")
    os.makedirs(repo)
    git_cmd("init", "-q", "-b", "main", cwd=repo)
    for rel, data in files.items():
        full = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(data)
    git_cmd("add", "-A", cwd=repo)
    git_cmd("commit", "-qm", "c", cwd=repo)
    git_cmd("update-ref", "refs/remotes/origin/main", "HEAD", cwd=repo)
    return repo


def read_salvage(home):
    """{member name: bytes} for every file and symlink in the salvage store."""
    out = {}
    pattern = os.path.join(home, ".local", "state", "kipi", "worktree-salvage", "*.tar.gz")
    for tar in sorted(glob.glob(pattern)):
        with tarfile.open(tar, "r:gz") as tf:
            for member in tf.getmembers():
                if member.isfile():
                    fh = tf.extractfile(member)
                    out[member.name] = fh.read() if fh is not None else b""
                elif member.issym():
                    out[member.name] = os.fsencode(member.linkname)
                elif member.isfifo():
                    out[member.name] = b""
    return out


def loose_objects(repo):
    """{path relative to repo: bytes} of every loose object in repo's .git."""
    base = os.path.join(repo, ".git", "objects")
    out = {}
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in ("pack", "info")]
        for name in files:
            full = os.path.join(root, name)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, repo)] = fh.read()
    return out


def log_text(home):
    try:
        with open(os.path.join(home, ".config", "kipi", "disk-janitor.log")) as fh:
            return fh.read()
    except OSError:
        return ""


def fake_ctx(home):
    return SimpleNamespace(home=home, fleet_repos=None, held_ids=None,
                           salvage_store=None, kept_git=[])


def janitor_env(e, ahead_h=30):
    return dict(os.environ, JANITOR_HOME=e.home, JANITOR_TMPBASE=e.tmpbase,
                JANITOR_SYSTMP=e.systmp, JANITOR_CLAUDETMP=e.claude,
                JANITOR_LIVE="[]", JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100",
                JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1",
                JANITOR_NOW=str(time.time() + ahead_h * 3600),
                JANITOR_LOG=os.path.join(e.home, ".config", "kipi", "disk-janitor.log"))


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
    """The old url/git checks are gone. What a remote ref does not hold is saved,
    whatever the remote is named."""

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

    def run_now(self):
        # The clock moves, not the files: age() does not reach files this deep, and a
        # folder kept for being new would pass every "keeps it" test here for nothing.
        os.environ["JANITOR_NOW"] = str(time.time() + 12 * 3600)
        self.addCleanup(os.environ.pop, "JANITOR_NOW", None)
        r = self.e.run(RULE)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return os.path.exists(self.pad)

    def kept(self):
        return self.run_now()

    def test_a_worktree_of_a_repo_outside_keeps_it(self):
        self.git("worktree", "add", "-q", "--detach", os.path.join(self.pad, "wt"), cwd=self.e.repo)
        self.assertTrue(self.kept())

    def test_a_dirty_linked_worktree_of_a_clone_inside_the_folder_goes(self):
        clone = os.path.join(self.pad, "repo")
        git_cmd("clone", "-q", self.e.repo, clone, cwd=self.pad)
        wt = os.path.join(self.pad, "wt")
        subprocess.run(["git", "worktree", "add", "-q", "--detach", wt, "HEAD"],
                       cwd=clone, check=True, capture_output=True)
        with open(os.path.join(wt, "dirty.txt"), "wb") as fh:
            fh.write(b"dirty work")
        self.assertFalse(self.kept())
        self.assertEqual(read_salvage(self.e.home)["wt/dirty.txt"], b"dirty work")

    def test_a_linked_worktree_of_a_bare_repo_outside_the_folder_stays(self):
        bare = os.path.join(self.e.td.name, "bare.git")
        git_cmd("clone", "-q", "--bare", self.e.repo, bare, cwd=self.e.td.name)
        wt = os.path.join(self.pad, "wt")
        subprocess.run(["git", "--git-dir", bare, "worktree", "add", "-q", "--detach", wt, "HEAD"],
                       check=True, capture_output=True)
        self.assertTrue(self.kept())

    def test_a_clone_with_a_commit_no_remote_has_goes_and_is_saved(self):
        d = self.repo("clone", url="https://github.com/o/r.git")
        loose = loose_objects(d)
        base = os.path.relpath(d, self.pad)
        self.assertFalse(self.kept())
        store = read_salvage(self.e.home)
        for rel, data in loose.items():
            self.assertEqual(store[os.path.join(base, rel)], data)

    def test_a_clone_with_uncommitted_work_goes_and_is_saved(self):
        d = self.repo("clone", url="git@github.com:o/r.git", pushed=True)
        with open(os.path.join(d, "new"), "wb") as fh:
            fh.write(b"uncommitted")
        self.assertFalse(self.kept())
        rel = os.path.join(os.path.relpath(d, self.pad), "new")
        self.assertEqual(read_salvage(self.e.home)[rel], b"uncommitted")

    def test_a_clone_whose_work_is_all_pushed_does_not(self):
        self.repo("clone", url="https://github.com/o/r.git", pushed=True)
        self.assertFalse(self.kept())

    def test_a_test_fixture_repo_does_not(self):
        self.repo("no-remote")
        self.repo("local-remote", url=os.path.join(self.pad, "origin.git"))
        self.assertFalse(self.kept())

    def test_a_repo_whose_config_git_cannot_read_goes_and_is_saved(self):
        d = self.repo("clone", url="https://github.com/o/r.git", pushed=True)
        config = os.path.join(d, ".git", "config")
        with open(config, "a") as fh:
            fh.write("[broken\n")
        with open(config, "rb") as fh:
            broken = fh.read()
        self.assertFalse(self.kept())
        rel = os.path.join(os.path.relpath(d, self.pad), ".git", "config")
        self.assertEqual(read_salvage(self.e.home)[rel], broken)

    def test_the_released_rule_saves_a_clone_with_no_remote_copy(self):
        d = os.path.dirname(self.repo("clone", url="https://github.com/o/r.git"))
        clone = os.path.join(d, "clone")
        with open(os.path.join(clone, "unpushed.txt"), "wb") as fh:
            fh.write(b"unpushed")
        with open(os.path.join(d, ".scratch-released"), "w") as fh:
            fh.write("x")
        r = self.e.run("scratch-released")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(read_salvage(self.e.home)["clone/unpushed.txt"], b"unpushed")

    def test_remote_urls_do_not_decide_what_is_saved(self):
        remotes = [
            "https://github.com/o/r.git",
            "git@github.com:o/r.git",
            "myalias:o/r.git",
            os.path.join(self.e.td.name, "outside-origin.git"),
            "gh:o/r.git",
            None,
        ]
        expected = {}
        for i, url in enumerate(remotes):
            d = self.repo("clone%d" % i, url=url)
            if url == "gh:o/r.git":
                self.git("config", "url.https://github.com/.insteadOf", "gh:", cwd=d)
            base = os.path.relpath(d, self.pad)
            for rel, data in loose_objects(d).items():
                expected[os.path.join(base, rel)] = data
            with open(os.path.join(d, "uncommitted.txt"), "wb") as fh:
                fh.write(("uncommitted %d" % i).encode())
            expected[os.path.join(base, "uncommitted.txt")] = ("uncommitted %d" % i).encode()
        self.assertFalse(self.kept())
        store = read_salvage(self.e.home)
        for rel, data in expected.items():
            self.assertEqual(store[rel], data, rel)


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
    pytest folders sat there while the disk fell to 6.7 GB, and no rule looked. A folder
    goes only when everything in it is a remote's or is saved and read back."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.projects = os.path.join(self.e.home, "projects", "somerepo")
        os.makedirs(self.projects)
        with open(os.path.join(self.projects, "tracked.pdf"), "w") as fh:
            fh.write("in git")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"],
                     ["update-ref", "refs/remotes/origin/main", "HEAD"]):
            subprocess.run(["git", *args], cwd=self.projects, check=True)

    def folder(self, *parts, hours=30, name="f.txt", text="x"):
        d = os.path.join(self.e.systmp, *parts)
        os.makedirs(d)
        with open(os.path.join(d, name), "w") as fh:
            fh.write(text)
        age(d, hours)
        return d

    def run_now(self, rule="systmp-ticket-scratch", live=()):
        # ctime cannot be set, so the clock moves forward instead of the files back.
        os.environ["JANITOR_NOW"] = str(time.time() + 30 * 3600)
        self.addCleanup(os.environ.pop, "JANITOR_NOW", None)
        return self.e.run(rule, live=live)

    def gone(self, d, rule="systmp-ticket-scratch", live=()):
        r = self.run_now(rule, live=live)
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

    def test_a_document_git_does_not_hold_goes_and_is_saved(self):
        d = self.folder("ask7311-clients", "docs", name="pricing.docx", text="only copy")
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["docs/pricing.docx"], b"only copy")

    def test_a_document_git_holds_is_a_copy_and_does_not(self):
        d = self.folder("ask7311-base", name="copied-name.PDF", text="in git")
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home), {})

    def test_an_unread_repo_does_not_make_a_document_a_copy(self):
        os.rename(os.path.join(self.projects, ".git"), os.path.join(self.projects, "nogit"))
        d = self.folder("ask7311-base", name="copied.pdf", text="in git")
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["copied.pdf"], b"in git")

    def test_ticket_scratch_with_unpushed_commits_goes_and_is_saved(self):
        d = self.folder("ask7001-clone")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"]):
            subprocess.run(["git", *args], cwd=d, check=True)
        loose = loose_objects(d)
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        for rel, data in loose.items():
            self.assertEqual(store[rel], data, rel)

    def test_ticket_scratch_a_process_is_in_stays(self):
        d = self.folder("ask7001-live")
        self.assertFalse(self.gone(d, live=[os.path.join(d, "f.txt")]))

    def test_an_idle_pytest_run_goes_and_its_parent_stays(self):
        d = self.folder("pytest-of-me", "pytest-41")
        self.assertTrue(self.gone(d, rule="systmp-pytest"))
        self.assertTrue(os.path.isdir(os.path.dirname(d)))

    def test_every_document_suffix_and_an_invoice_folder_are_saved(self):
        d = os.path.join(self.e.systmp, "ASK-2026-invoices")
        os.makedirs(d)
        payloads = {
            "a.md": b"# markdown\n",
            "b.txt": b"plain\n",
            "c.csv": b"a,b\n1,2\n",
            "d.zip": b"PK\x03\x04zip bytes",
            "e.eml": b"From: a@example.com\n\nbody\n",
        }
        for name, data in payloads.items():
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(data)
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        for name, data in payloads.items():
            self.assertEqual(store[name], data, name)
        tar = glob.glob(os.path.join(self.e.home, ".local", "state", "kipi",
                                     "worktree-salvage", "*.tar.gz"))[0]
        restore = os.path.join(self.e.td.name, "restore")
        os.makedirs(restore)
        subprocess.run(["tar", "-xzf", tar, "c.csv"], cwd=restore, check=True)
        with open(os.path.join(restore, "c.csv"), "rb") as fh:
            self.assertEqual(fh.read(), payloads["c.csv"])

    def test_content_a_remote_ref_holds_needs_no_tar(self):
        make_fleet(self.e.home, {"held.txt": b"held by a remote"})
        d = os.path.join(self.e.systmp, "ask7790-held")
        os.makedirs(d)
        with open(os.path.join(d, "held.txt"), "wb") as fh:
            fh.write(b"held by a remote")
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home), {})

    def test_objects_only_a_local_branch_or_no_ref_holds_are_saved(self):
        fleet = make_fleet(self.e.home, {"base.txt": b"base"})
        subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=fleet,
                       input=b"unreachable bytes", check=True, capture_output=True)
        git_cmd("checkout", "-q", "-b", "local", cwd=fleet)
        with open(os.path.join(fleet, "local.txt"), "wb") as fh:
            fh.write(b"local branch bytes")
        git_cmd("add", "-A", cwd=fleet)
        git_cmd("commit", "-qm", "local", cwd=fleet)
        git_cmd("checkout", "-q", "main", cwd=fleet)
        d = os.path.join(self.e.systmp, "ask7790-unheld")
        os.makedirs(d)
        for name, data in (("u.bin", b"unreachable bytes"), ("l.bin", b"local branch bytes")):
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(data)
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        self.assertEqual(store["u.bin"], b"unreachable bytes")
        self.assertEqual(store["l.bin"], b"local branch bytes")

    def test_two_names_for_one_inode_are_each_saved(self):
        d = os.path.join(self.e.systmp, "ask7790-links")
        os.makedirs(d)
        with open(os.path.join(d, "a"), "wb") as fh:
            fh.write(b"same bytes")
        os.link(os.path.join(d, "a"), os.path.join(d, "b"))
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        self.assertEqual(store["a"], b"same bytes")
        self.assertEqual(store["b"], b"same bytes")
        tar = glob.glob(os.path.join(self.e.home, ".local", "state", "kipi",
                                     "worktree-salvage", "*.tar.gz"))[0]
        with tarfile.open(tar, "r:gz") as tf:
            self.assertFalse(tf.getmember("a").islnk())
            self.assertFalse(tf.getmember("b").islnk())

    def test_a_pyc_with_its_source_is_rebuilt_and_one_without_is_saved(self):
        d = os.path.join(self.e.systmp, "ask7790-pyc")
        cache = os.path.join(d, "pkg", "__pycache__")
        os.makedirs(cache)
        with open(os.path.join(d, "pkg", "mod.py"), "wb") as fh:
            fh.write(b"source")
        with open(os.path.join(cache, "mod.cpython-39.pyc"), "wb") as fh:
            fh.write(b"bytecode")
        with open(os.path.join(cache, "orphan.cpython-39.pyc"), "wb") as fh:
            fh.write(b"orphan bytecode")
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        self.assertEqual(store["pkg/mod.py"], b"source")
        self.assertNotIn("pkg/__pycache__/mod.cpython-39.pyc", store)
        self.assertEqual(store["pkg/__pycache__/orphan.cpython-39.pyc"], b"orphan bytecode")

    def test_an_unreadable_folder_inside_stays_with_its_mode(self):
        d = self.folder("ask7790-locked")
        inner = os.path.join(d, "vault")
        os.makedirs(inner)
        with open(os.path.join(inner, "f"), "w") as fh:
            fh.write("x")
        os.chmod(inner, 0)
        self.addCleanup(os.chmod, inner, 0o700)
        r = self.run_now()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(d))
        self.assertEqual(os.stat(inner).st_mode & 0o777, 0)
        self.assertIn("skip-unreadable", log_text(self.e.home))

    def test_the_saved_tar_is_private(self):
        d = self.folder("ask7790-mode", name="token.txt", text="secret")
        self.assertTrue(self.gone(d))
        tar = glob.glob(os.path.join(self.e.home, ".local", "state", "kipi",
                                     "worktree-salvage", "*.tar.gz"))[0]
        self.assertEqual(os.stat(tar).st_mode & 0o777, 0o600)

    def test_a_symlink_saves_its_own_target_text(self):
        outside = os.path.join(self.e.td.name, "outside-target.txt")
        with open(outside, "wb") as fh:
            fh.write(b"outside")
        d = self.folder("ask7790-link")
        os.symlink(outside, os.path.join(d, "link"))
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["link"], os.fsencode(outside))
        with open(outside, "rb") as fh:
            self.assertEqual(fh.read(), b"outside")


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

    def test_a_file_written_after_its_marker_keeps_the_folder(self):
        done = self.folder("done", True)
        time.sleep(0.02)
        with open(os.path.join(done, "late.txt"), "w") as fh:
            fh.write("written after the release")
        r = self.e.run("scratch-released")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(os.path.join(done, "late.txt")))

    def test_a_released_folder_with_nothing_newer_goes(self):
        done = os.path.join(self.e.claude, "s", SHORT, "scratchpad", "done")
        os.makedirs(done)
        with open(os.path.join(done, "f.txt"), "w") as fh:
            fh.write("x")
        time.sleep(0.02)
        with open(os.path.join(done, ".scratch-released"), "w") as fh:
            fh.write("x")
        r = self.e.run("scratch-released")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(done))


class SalvageStore(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def test_reaper_and_config_load_once_per_ctx(self):
        module = _load("janitor_save_dir_once", SCRIPT)
        target = os.path.join(self.e.td.name, "salvage")

        class Reaper(object):
            def __init__(self):
                self.configs = []
                self.targets = []

            def load_config(self):
                self.configs.append({"loaded": len(self.configs) + 1})
                return self.configs[-1]

            def _salvage_target(self, cfg, top):
                self.targets.append((cfg, top))
                return target, None

        reaper = Reaper()
        ctx = fake_ctx(self.e.home)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JANITOR_HOME", None)
            with mock.patch.object(module, "_fleet_floor", lambda: (None, reaper)):
                self.assertEqual(module.save_dir(ctx, "/first"), target)
                self.assertEqual(module.save_dir(ctx, "/second"), target)
        self.assertEqual(len(reaper.configs), 1)
        self.assertEqual(len(reaper.targets), 2)
        self.assertIs(reaper.targets[0][0], reaper.targets[1][0])

    def test_a_full_reaper_store_is_an_unsaved_keep_with_its_reason(self):
        module = _load("janitor_save_dir_full", SCRIPT)
        ctx = fake_ctx(self.e.home)

        class Reaper(object):
            def load_config(self):
                return {}

            def _salvage_target(self, cfg, top):
                return None, "store is full"

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JANITOR_HOME", None)
            with mock.patch.object(module, "_fleet_floor", lambda: (None, Reaper())):
                with self.assertRaises(module.Kept) as caught:
                    module.save_dir(ctx, "/scratch")
        self.assertEqual(caught.exception.tag, "skip-unsaved")
        self.assertEqual(caught.exception.reason, "store is full")


class ProofRuns(unittest.TestCase):
    """The save-side checks: cap, unwritable store, readback, and a change after
    the proof. These run the module in process."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def folder(self, name, files):
        d = os.path.join(self.e.systmp, name)
        os.makedirs(d)
        for rel, data in files.items():
            full = os.path.join(d, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data)
        return d

    def main(self, module, rules="systmp-ticket-scratch"):
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = module.main(["--apply", "--rules", rules, "--json", "--floor-gb", "5"])
        return rc, out.getvalue()

    def start_env(self):
        patcher = mock.patch.dict(os.environ, janitor_env(self.e))
        patcher.start()
        self.addCleanup(patcher.stop)

    def start_unlink_patch(self, module, wrapper):
        patcher = mock.patch.object(module.os, "unlink", wrapper)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_content_id_streams_the_blob_and_rejects_a_size_change(self):
        d = self.folder("ask7790-content", {"f.txt": b"abc"})
        module = _load("janitor_content_id", SCRIPT)
        full = os.path.join(d, "f.txt")
        st = os.lstat(full)
        expected = subprocess.check_output(
            ["git", "hash-object", "--no-filters", full]).strip().decode("ascii")
        self.assertEqual(module.content_id(full, st).hex(), expected)
        with open(full, "ab") as fh:
            fh.write(b"d")
        with self.assertRaises(module.Kept) as caught:
            module.content_id(full, st)
        self.assertEqual(caught.exception.tag, "skip-changed")

    def test_entries_refuses_a_file_as_the_top(self):
        d = self.folder("ask7790-file-top", {"f.txt": b"x"})
        module = _load("janitor_entries_file", SCRIPT)
        with self.assertRaises(module.Kept) as caught:
            module.entries(os.path.join(d, "f.txt"), fake_ctx(self.e.home))
        self.assertEqual(caught.exception.tag, "skip-unreadable")

    def test_entries_refuses_a_root_that_fails_the_access_check(self):
        d = self.folder("ask7790-access", {"f.txt": b"x"})
        module = _load("janitor_entries_access", SCRIPT)
        with mock.patch.object(module.os, "access", return_value=False):
            with self.assertRaises(module.Kept) as caught:
                module.entries(d, fake_ctx(self.e.home))
        self.assertEqual(caught.exception.tag, "skip-unreadable")

    def test_a_stale_salvage_part_is_never_reused(self):
        d = self.folder("ask7790-part", {"f.txt": b"secret"})
        module = _load("janitor_part_excl", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.run_id = "fixed"
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        seen, save = module.prove(ctx, d)
        dest = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, "fixed.tar.gz.part"), "wb") as fh:
            fh.write(b"stale")
        rule = SimpleNamespace(name="test", gate=None)
        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            with mock.patch.object(module, "_tar_name", lambda ctx, top: "fixed.tar.gz"):
                with self.assertRaises(module.Kept) as caught:
                    module.save_and_delete(ctx, rule, d, seen, save)
        self.assertEqual(caught.exception.tag, "skip-unsaved")
        self.assertTrue(os.path.exists(d))

    def test_a_save_over_the_cap_stays_and_is_named(self):
        d = self.folder("ask7790-cap", {"big.bin": b"x" * (2 * 1024 * 1024 + 1)})
        module = _load("janitor_cap", SCRIPT)
        with mock.patch.object(module, "SAVE_MAX_BYTES", 2 * 1024 * 1024):
            rc, out = self.main(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(d))
        self.assertIn("skip-too-large-to-save", log_text(self.e.home))
        self.assertIn("over the 2 MB a save may take", log_text(self.e.home))

    def test_an_unwritable_store_keeps_the_folder_and_exits_zero(self):
        d = self.folder("ask7790-store", {"f.txt": b"x"})
        parent = os.path.join(self.e.home, ".local", "state", "kipi")
        os.makedirs(parent)
        with open(os.path.join(parent, "worktree-salvage"), "w") as fh:
            fh.write("not a folder")
        env = janitor_env(self.e)
        r = subprocess.run([sys.executable, SCRIPT, "--apply", "--rules",
                            "systmp-ticket-scratch", "--json"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(d))
        self.assertIn("skip-unsaved", log_text(self.e.home))

    def test_a_readback_that_differs_keeps_the_folder_and_leaves_no_part(self):
        d = self.folder("ask7790-readback", {"f.txt": b"x"})
        module = _load("janitor_readback", SCRIPT)
        with mock.patch.object(module, "_tar_readback", lambda path: {}):
            rc, out = self.main(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(d))
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        self.assertEqual(glob.glob(os.path.join(store, "*.part")), [])
        self.assertIn("skip-unsaved", log_text(self.e.home))

    def test_a_change_between_proof_and_delete_is_kept(self):
        for kind in ("overwritten", "mtime-restored", "new-file"):
            with self.subTest(kind=kind):
                e = Env()
                self.addCleanup(e.td.cleanup)
                make_fleet(e.home, {"victim.txt": b"base"})
                d = os.path.join(e.systmp, "ask7790-change")
                os.makedirs(d)
                with open(os.path.join(d, "victim.txt"), "wb") as fh:
                    fh.write(b"base")
                with open(os.path.join(d, "anchor.txt"), "wb") as fh:
                    fh.write(("anchor %s" % kind).encode())
                module = _load("janitor_change_%s" % kind, SCRIPT)
                rule = [r for r in module.RULES if r.name == "systmp-ticket-scratch"][0]
                with mock.patch.dict(os.environ, janitor_env(e)):
                    ctx = module.Ctx("apply", [rule])
                    seen, save = module.prove(ctx, d)
                    victim = os.path.join(d, "victim.txt")
                    if kind == "overwritten":
                        with open(victim, "wb") as fh:
                            fh.write(b"changed")
                    elif kind == "mtime-restored":
                        st = os.lstat(victim)
                        with open(victim, "wb") as fh:
                            fh.write(b"changed")
                        os.utime(victim, ns=(st.st_atime_ns, st.st_mtime_ns))
                    else:
                        with open(os.path.join(d, "new.txt"), "wb") as fh:
                            fh.write(b"new")
                    with self.assertRaises(module.Kept) as caught:
                        module.save_and_delete(ctx, rule, d, seen, save)
                    self.assertEqual(caught.exception.tag, "skip-changed")
                    self.assertTrue(os.path.exists(d))
                    if kind == "new-file":
                        self.assertTrue(os.path.exists(os.path.join(d, "new.txt")))
                    else:
                        with open(victim, "rb") as fh:
                            self.assertEqual(fh.read(), b"changed")

    def test_second_look_keeps_every_file_when_one_changes(self):
        files = {"a.txt": b"a", "z.txt": b"z"}
        d = self.folder("ask7790-second-look", files)
        make_fleet(self.e.home, files)
        module = _load("janitor_second_look", SCRIPT)
        rule = [r for r in module.RULES if r.name == "systmp-ticket-scratch"][0]
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save = module.prove(ctx, d)
        self.assertEqual(save, {})
        z = os.path.join(d, "z.txt")
        with open(z, "wb") as fh:
            fh.write(b"changed")
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save)
        self.assertEqual(caught.exception.tag, "skip-changed")
        self.assertTrue(os.path.exists(os.path.join(d, "a.txt")))
        with open(z, "rb") as fh:
            self.assertEqual(fh.read(), b"changed")

    def test_per_file_look_sees_a_change_during_unlink(self):
        files = {"a.txt": b"a", "z.txt": b"z"}
        d = self.folder("ask7790-per-file-look", files)
        make_fleet(self.e.home, files)
        module = _load("janitor_per_file_look", SCRIPT)
        rule = [r for r in module.RULES if r.name == "systmp-ticket-scratch"][0]
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save = module.prove(ctx, d)
        self.assertEqual(save, {})
        z = os.path.join(d, "z.txt")
        real_unlink = os.unlink
        calls = []

        def unlink_and_change_z(path):
            calls.append(path)
            if len(calls) == 1:
                with open(z, "wb") as fh:
                    fh.write(b"new text")
            return real_unlink(path)

        self.start_unlink_patch(module, unlink_and_change_z)
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save)
        self.assertEqual(caught.exception.tag, "skip-changed")
        with open(z, "rb") as fh:
            self.assertEqual(fh.read(), b"new text")

    def test_ctime_change_with_same_size_and_restored_mtime_is_kept(self):
        files = {"victim.txt": b"base"}
        d = self.folder("ask7790-ctime", files)
        make_fleet(self.e.home, files)
        module = _load("janitor_ctime", SCRIPT)
        rule = [r for r in module.RULES if r.name == "systmp-ticket-scratch"][0]
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save = module.prove(ctx, d)
        self.assertEqual(save, {})
        victim = os.path.join(d, "victim.txt")
        st = os.lstat(victim)
        time.sleep(0.02)
        with open(victim, "r+") as fh:
            fh.write("evil")
        os.utime(victim, ns=(st.st_atime_ns, st.st_mtime_ns))
        after = os.lstat(victim)
        self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns),
                         (st.st_ino, st.st_size, st.st_mtime_ns))
        self.assertNotEqual(after.st_ctime_ns, st.st_ctime_ns)
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save)
        self.assertEqual(caught.exception.tag, "skip-changed")
        with open(victim, "rb") as fh:
            self.assertEqual(fh.read(), b"evil")

    def test_gate_runs_again_before_delete(self):
        files = {"a.txt": b"a"}
        d = self.folder("ask7790-gate-again", files)
        make_fleet(self.e.home, files)
        module = _load("janitor_gate_again", SCRIPT)
        gate = mock.Mock(return_value=("skip-written-after-release", "x"))
        rule = SimpleNamespace(name="gate-again", gate=gate)
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save = module.prove(ctx, d)
        self.assertEqual(save, {})
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save)
        self.assertEqual(caught.exception.tag, "skip-written-after-release")
        gate.assert_called_once_with(ctx, d)
        self.assertTrue(os.path.exists(d))
        self.assertTrue(os.path.exists(os.path.join(d, "a.txt")))

    def test_file_created_during_unlink_is_kept(self):
        files = {"a.txt": b"a", "z.txt": b"z"}
        d = self.folder("ask7790-created-during-unlink", files)
        make_fleet(self.e.home, files)
        module = _load("janitor_created_during_unlink", SCRIPT)
        rule = [r for r in module.RULES if r.name == "systmp-ticket-scratch"][0]
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save = module.prove(ctx, d)
        self.assertEqual(save, {})
        new = os.path.join(d, "new.txt")
        real_unlink = os.unlink
        calls = []

        def unlink_and_create_new(path):
            calls.append(path)
            if len(calls) == 1:
                with open(new, "wb") as fh:
                    fh.write(b"new")
            return real_unlink(path)

        self.start_unlink_patch(module, unlink_and_create_new)
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save)
        self.assertEqual(caught.exception.tag, "skip-changed")
        with open(new, "rb") as fh:
            self.assertEqual(fh.read(), b"new")


if __name__ == "__main__":
    unittest.main()
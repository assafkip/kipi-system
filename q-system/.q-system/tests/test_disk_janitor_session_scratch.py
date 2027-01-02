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
import errno
import glob
import hashlib
import io
import json
import os
import py_compile
import re
import socket
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import unittest

import pytest
from types import SimpleNamespace
from unittest import mock

# CI went red once: test_ticket_scratch_with_unpushed_commits_goes_and_is_saved
# listed files while git's background maintenance held .git/objects/maintenance.lock.
os.environ["GIT_CONFIG_COUNT"] = "3"
os.environ["GIT_CONFIG_KEY_0"] = "gc.auto"
os.environ["GIT_CONFIG_VALUE_0"] = "0"
os.environ["GIT_CONFIG_KEY_1"] = "maintenance.auto"
os.environ["GIT_CONFIG_VALUE_1"] = "false"
os.environ["GIT_CONFIG_KEY_2"] = "gc.autoDetach"
os.environ["GIT_CONFIG_VALUE_2"] = "false"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, Env, _load, age, fingerprint  # noqa: E402

# A real pair, read off this Mac on 2026-12-22 (the session that wrote this test).
MEASURED = ("81cc1c23-159c-4f3c-8e50-a6e382653705", "356927675798")
# Nobody's session. The janitor reads the real process table even under test, so a
# fixture named after a session that is running reads as live, and rightly stays.
# One number per process: parallel workers are in that table too, and a git command of one
# worker on .../s/<number>/ made the session of another look live (commit refused, 2026-12-23).
SID = "0badc0de-0000-4000-8000-%012d" % os.getpid()
SHORT = "%012d" % (int.from_bytes(hashlib.sha256(SID.encode()).digest()[:8], "big") % 10 ** 12)
RULE = "claude-session-scratch"


def git_cmd(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=dev@acme-corp.com", *args],
                   cwd=cwd, check=True, capture_output=True)


ON_GITHUB = "https://github.com/o/r.git"      # never contacted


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
    git_cmd("remote", "add", "origin", ON_GITHUB, cwd=repo)
    git_cmd("update-ref", "refs/remotes/origin/main", "HEAD", cwd=repo)
    return repo


def is_listing_member(name):
    return name.startswith(".kipi-names") and name.endswith(".tsv")


def read_salvage(home):
    """{member name: bytes} for every file and symlink in the salvage store.

    The first listing member is metadata, not a saved file.
    """
    out = {}
    pattern = os.path.join(home, ".local", "state", "kipi", "worktree-salvage", "*.tar.gz")
    for tar in sorted(glob.glob(pattern)):
        with tarfile.open(tar, "r:gz") as tf:
            for index, member in enumerate(tf.getmembers()):
                if index == 0 and is_listing_member(member.name):
                    continue
                if member.isfile() or member.islnk():     # a twin, read as tar restores it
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


def assert_saved_readback(test, module, path, save):
    """The readback is save plus exactly one listing member."""
    readback = module._tar_readback(path)
    test.assertEqual({rel: cid for rel, cid in readback.items() if rel in save}, save)
    extra = set(readback) - set(save)
    test.assertEqual(len(extra), 1)
    name = extra.pop()
    test.assertTrue(is_listing_member(name), name)
    test.assertIsNotNone(readback[name])


def read_saved_listing(home):
    """(member name, mode, bytes) of the one salvage tar's listing member."""
    tars = sorted(glob.glob(os.path.join(
        home, ".local", "state", "kipi", "worktree-salvage", "*.tar.gz")))
    if len(tars) != 1:
        raise AssertionError("expected one salvage tar, got %r" % tars)
    with tarfile.open(tars[0], "r:gz") as tf:
        members = tf.getmembers()
        if not members or not is_listing_member(members[0].name):
            raise AssertionError("no listing member first in %r" % tars[0])
        fh = tf.extractfile(members[0])
        return members[0].name, members[0].mode, fh.read() if fh is not None else b""


def log_text(home):
    try:
        with open(os.path.join(home, ".config", "kipi", "disk-janitor.log")) as fh:
            return fh.read()
    except OSError:
        return ""


def looked_text(home, mode="apply"):
    try:
        with open(os.path.join(home, ".config", "kipi",
                               "disk-janitor-last-%s.log" % mode)) as fh:
            return fh.read()
    except OSError:
        return ""


def fake_ctx(home):
    return SimpleNamespace(home=home, fleet_repos=None, held_ids=None,
                           salvage_store=None, kept_git=[], unsaved=[],
                           _short_live_ids=None)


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
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=dev@acme-corp.com", *args], cwd=cwd,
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

    def test_git_config_turns_off_background_maintenance(self):
        d = os.path.join(self.pad, "fresh")
        os.makedirs(d)
        git_cmd("init", "-q", cwd=d)
        out = subprocess.check_output(
            ["git", "config", "--get", "maintenance.auto"], cwd=d, text=True)
        self.assertEqual(out.strip(), "false")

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
        with open(os.path.join(d, "work.txt"), "w") as fh:
            fh.write("work")
        tar = os.path.join(self.e.home, name + ".tgz")
        with tarfile.open(tar, "w:gz") as tf:
            tf.add(d, arcname=name)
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

    def test_an_archived_orphan_holding_a_live_linked_tree_stays(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road97")
        nested = os.path.join(d, "nested")
        git_cmd("worktree", "add", "-q", "--detach", nested, "HEAD", cwd=self.e.repo)
        manifest = os.path.join(self.e.home, ".config", "kipi", "worktree-orphans.jsonl")
        with open(manifest) as fh:
            records = [json.loads(line) for line in fh if line.strip()]
        for rec in records:
            if rec.get("tree") == os.path.realpath(d):
                rec["fingerprint"] = fingerprint(d)
        with open(manifest, "w") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
        r = self.e.run("reaper-orphans")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.isdir(d))
        self.assertIn("holds a worktree whose git dir is outside", looked_text(self.e.home))

    def test_a_record_outside_home_and_temp_is_refused(self):
        d = self.orphan(os.path.join(os.path.dirname(self.e.home), "other-volume"), "t")
        self.e.run("reaper-orphans")
        self.assertTrue(os.path.exists(d))

    def test_an_unreadable_recorded_tar_is_saved_again_not_trusted(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road96")
        with open(os.path.join(d, ".git"), "rb") as fh:
            dotgit = fh.read()
        manifest = os.path.join(self.e.home, ".config", "kipi", "worktree-orphans.jsonl")
        with open(manifest) as fh:
            rec = json.loads(fh.readline())
        with open(rec["tar"], "r+b") as fh:
            fh.truncate(10)
        r = self.e.run("reaper-orphans")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        store = read_salvage(self.e.home)
        self.assertEqual(store[".git"], dotgit)
        self.assertEqual(store["work.txt"], b"work")
        notes = [json.loads(line) for line in log_text(self.e.home).splitlines() if line.strip()]
        notes = [rec for rec in notes if rec.get("action") == "note"]
        self.assertEqual(len(notes), 1)

    def test_a_normal_archived_orphan_writes_no_second_tar(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road95")
        r = self.e.run("reaper-orphans")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        self.assertEqual(glob.glob(os.path.join(store, "scratch__*.tar.gz")), [])

    def test_a_file_written_after_prove_is_caught_by_the_gate_again(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road94")
        module = _load("janitor_orphan_after_prove", SCRIPT)
        rule = [r for r in module.RULES if r.name == "reaper-orphans"][0]
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            ctx = module.Ctx("apply", [rule])
            archived = rule.archived(ctx, d)
            seen, save, names = module.prove_named(ctx, d, archived=archived)
            self.assertEqual(save, {})
            with open(os.path.join(d, "late.txt"), "w") as fh:
                fh.write("written after the proof")
            # The ordinary check sees the same entries; the gate is the second
            # reader of the tree, so prove that it is what keeps the files.
            with mock.patch.object(module, "check_unchanged", lambda *a, **k: None):
                with self.assertRaises(module.Kept) as caught:
                    module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-changed")
        self.assertTrue(os.path.exists(os.path.join(d, "late.txt")))
        self.assertTrue(os.path.exists(os.path.join(d, "work.txt")))

    def test_a_tree_pinned_after_the_first_gate_stays_whole(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road90")
        module = _load("janitor_pin_second_gate", SCRIPT)
        rule = [r for r in module.RULES if r.name == "reaper-orphans"][0]

        class FakeReaper(object):
            def __init__(self):
                self.calls = 0

            def load_config(self):
                return {}

            def read_plists(self, cfg):
                return "", []

            def pinned_why(self, real, cfg, text):
                self.calls += 1
                return None if self.calls == 1 else "listed in pinned"

        reaper = FakeReaper()
        ctx = fake_ctx(self.e.home)
        ctx.log = lambda *args, **kwargs: None
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            with mock.patch.object(module, "_fleet_floor", lambda: (None, reaper)):
                self.assertIsNone(module.orphan_archived_gate(ctx, d))
                archived = rule.archived(ctx, d)
                seen, save, names = module.prove_named(ctx, d, archived=archived)
                with self.assertRaises(module.Kept) as caught:
                    module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-pinned")
        self.assertEqual(caught.exception.reason, "listed in pinned")
        self.assertEqual(reaper.calls, 2)
        self.assertTrue(os.path.isdir(d))
        self.assertTrue(os.path.exists(os.path.join(d, "work.txt")))

    def test_an_unreadable_pin_source_keeps_the_tree(self):
        module = _load("janitor_pin_errors", SCRIPT)

        class BadReaper(object):
            def load_config(self):
                return {}

            def read_plists(self, cfg):
                return "", ["broken.plist"]

            def pinned_why(self, real, cfg, text):
                return None

        class BrokenReaper(BadReaper):
            def read_plists(self, cfg):
                raise OSError("launch agents unreadable")

        for label, reaper, expected in (
                ("bad", BadReaper(), "launchd plists could not be read:"),
                ("error", BrokenReaper(), "pins could not be read:")):
            with self.subTest(label=label):
                projects = os.path.join(self.e.home, "projects")
                d = self.orphan(projects, "kipi-pin-" + label)
                ctx = fake_ctx(self.e.home)
                ctx.log = lambda *args, **kwargs: None
                with mock.patch.object(module, "_fleet_floor", lambda: (None, reaper)):
                    verdict = module.orphan_archived_gate(ctx, d)
                self.assertEqual(verdict[0], "skip-pinned")
                self.assertTrue(verdict[1].startswith(expected), verdict)

    def check_pin_read_failure_keeps_whole(self, module_name, reaper, expected):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-pin-read-failure")
        module = _load(module_name, SCRIPT)
        rule = [r for r in module.RULES if r.name == "reaper-orphans"][0]
        ctx = fake_ctx(self.e.home)
        ctx.log = lambda *args, **kwargs: None
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            archived = rule.archived(ctx, d)
            seen, save, names = module.prove_named(ctx, d, archived=archived)
            with mock.patch.object(module, "_fleet_floor", lambda: (None, reaper)):
                with self.assertRaises(module.Kept) as caught:
                    module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-pinned")
        self.assertIn(expected, caught.exception.reason)
        self.assertTrue(os.path.isdir(d))
        self.assertTrue(os.path.exists(os.path.join(d, "work.txt")))

    def test_a_bad_plist_keeps_the_archived_orphan_whole(self):
        class FakeReaper(object):
            def load_config(self):
                return {}

            def read_plists(self, cfg):
                return "", ["/x/bad.plist"]

            def pinned_why(self, real, cfg, text):
                return None

        self.check_pin_read_failure_keeps_whole(
            "janitor_pin_bad_plist_whole", FakeReaper(), "/x/bad.plist")

    def test_a_plist_read_error_keeps_the_archived_orphan_whole(self):
        class FakeReaper(object):
            def load_config(self):
                return {}

            def read_plists(self, cfg):
                raise OSError("launch agents unreadable")

            def pinned_why(self, real, cfg, text):
                return None

        self.check_pin_read_failure_keeps_whole(
            "janitor_pin_read_error_whole", FakeReaper(), "launch agents unreadable")

    def test_a_git_dir_that_comes_back_before_delete_keeps_the_tree(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road89")
        module = _load("janitor_gitdir_back", SCRIPT)
        rule = [r for r in module.RULES if r.name == "reaper-orphans"][0]
        ctx = fake_ctx(self.e.home)
        ctx.log = lambda *args, **kwargs: None
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            seen, save, names = module.prove_named(ctx, d)
            gd = os.path.join(self.e.repo, ".git", "worktrees", "kipi-road89")
            os.makedirs(gd)
            with open(os.path.join(gd, "locked"), "w") as fh:
                fh.write("locked")
            with self.assertRaises(module.Kept) as caught:
                module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-not-orphan")
        self.assertTrue(os.path.isdir(d))
        self.assertTrue(os.path.exists(os.path.join(d, "work.txt")))
        self.assertTrue(os.path.exists(os.path.join(gd, "locked")))

    def test_a_changed_archive_is_read_again_before_delete(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road88")
        module = _load("janitor_archive_reread", SCRIPT)
        rule = [r for r in module.RULES if r.name == "reaper-orphans"][0]
        manifest = os.path.join(self.e.home, ".config", "kipi", "worktree-orphans.jsonl")
        with open(manifest) as fh:
            tar = json.loads(fh.readline())["tar"]
        real_save_and_delete = module.save_and_delete
        corrupted = {"done": False}

        def corrupt_then_save(ctx, rule, top, seen, save, names=None, **kw):
            if not corrupted["done"]:
                corrupted["done"] = True
                self.assertEqual(save, {})
                st = os.stat(tar)
                with open(tar, "r+b") as fh:
                    data = fh.read()
                    fh.seek(0)
                    fh.write(b"x" * len(data))
                    fh.truncate()
                os.utime(tar, ns=(st.st_atime_ns, st.st_mtime_ns))
            return real_save_and_delete(ctx, rule, top, seen, save, names, **kw)

        with mock.patch.dict(os.environ, janitor_env(self.e)):
            ctx = module.Ctx("apply", [rule])
            with mock.patch.object(module, "save_and_delete", corrupt_then_save):
                action = module.consider(ctx, rule, projects, d)
        self.assertEqual(action, "skip")
        self.assertTrue(os.path.isdir(d))
        self.assertTrue(os.path.exists(os.path.join(d, "work.txt")))
        self.assertIn("the reaper's archive no longer reads back: .git",
                      looked_text(self.e.home))

    def test_a_recorded_tar_is_read_once_per_run(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road93")
        module = _load("janitor_archive_cache", SCRIPT)
        rule = [r for r in module.RULES if r.name == "reaper-orphans"][0]
        ctx = fake_ctx(self.e.home)
        ctx.log = lambda *args, **kwargs: None
        real = module._tar_readback
        calls = []

        def counting(path):
            calls.append(path)
            return real(path)

        with mock.patch.object(module, "_tar_readback", counting):
            first = rule.archived(ctx, d)
            second = rule.archived(ctx, d)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)

    def test_the_gate_reads_entries_before_the_fingerprint(self):
        projects = os.path.join(self.e.home, "projects")
        d = self.orphan(projects, "kipi-road91")
        module = _load("janitor_gate_order", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.log = lambda *args, **kwargs: None
        order = []
        real_entries = module.entries
        real_fingerprint = module.tree_fingerprint

        def entries_spy(*args, **kwargs):
            order.append("entries")
            return real_entries(*args, **kwargs)

        def fingerprint_spy(*args, **kwargs):
            order.append("fingerprint")
            return real_fingerprint(*args, **kwargs)

        with mock.patch.object(module, "entries", entries_spy):
            with mock.patch.object(module, "tree_fingerprint", fingerprint_spy):
                verdict = module.orphan_archived_gate(ctx, d)
        self.assertIsNone(verdict)
        self.assertEqual(order[:2], ["entries", "fingerprint"])

    def test_manifest_rows_with_a_non_string_tree_are_ignored(self):
        projects = os.path.join(self.e.home, "projects")
        good = self.orphan(projects, "kipi-road92")
        manifest = os.path.join(self.e.home, ".config", "kipi", "worktree-orphans.jsonl")
        with open(manifest, "a") as fh:
            fh.write(json.dumps({"tree": 7, "tar": "x", "verified": True}) + "\n")
            fh.write(json.dumps({"tree": ["not", "a", "path"], "tar": "y",
                                 "verified": True}) + "\n")
        r = self.e.run("reaper-orphans")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(good))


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
                     ["-c", "user.name=t", "-c", "user.email=dev@acme-corp.com", "commit", "-qm", "c"],
                     ["remote", "add", "origin", ON_GITHUB],
                     ["update-ref", "refs/remotes/origin/main", "HEAD"]):
            subprocess.run(["git", *args], cwd=self.projects, check=True)

    def folder(self, *parts, hours=30, name="f.txt", text="x"):
        d = os.path.join(self.e.systmp, *parts)
        os.makedirs(d)
        with open(os.path.join(d, name), "w") as fh:
            fh.write(text)
        age(d, hours)
        return d

    def run_now(self, rule="systmp-ticket-scratch", live=(), ahead_h=30):
        # ctime cannot be set, so the clock moves forward instead of the files back.
        os.environ["JANITOR_NOW"] = str(time.time() + ahead_h * 3600)
        self.addCleanup(os.environ.pop, "JANITOR_NOW", None)
        return self.e.run(rule, live=live)

    def gone(self, d, rule="systmp-ticket-scratch", live=(), ahead_h=30):
        r = self.run_now(rule, live=live, ahead_h=ahead_h)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return not os.path.exists(d)

    def check_locked_entry(self, label, locked_folder=False):
        def unlock(path):
            try:
                os.chflags(path, 0)
            except OSError:
                pass

        d = self.folder("ask7790-locked-entry-" + label,
                        name="unlocked.txt", text="unlocked")
        if locked_folder:
            target = os.path.join(d, "locked-folder")
            os.makedirs(target)
            locked_file = os.path.join(target, "inside.txt")
        else:
            target = os.path.join(d, "locked.txt")
            locked_file = target
        with open(locked_file, "w") as fh:
            fh.write("locked")
        os.chflags(target, stat.UF_IMMUTABLE)
        self.addCleanup(unlock, target)
        r = self.run_now()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(os.path.join(d, "unlocked.txt")))
        self.assertTrue(os.path.exists(locked_file))
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        self.assertEqual(glob.glob(os.path.join(store, "scratch__*.tar.gz")), [])
        self.assertIn("skip-unreadable", looked_text(self.e.home))
        self.assertIn("is locked against deletion", looked_text(self.e.home))

    @pytest.mark.mac_only  # skips on a GitHub runner, so the commit runs it (ASK-7719)
    @unittest.skipUnless(hasattr(os, "chflags") and getattr(stat, "UF_IMMUTABLE", 0),
                         "file flags are not available")
    def test_an_unlocked_top_with_a_locked_file_keeps_both_files(self):
        self.check_locked_entry("file")

    @pytest.mark.mac_only  # skips on a GitHub runner, so the commit runs it (ASK-7719)
    @unittest.skipUnless(hasattr(os, "chflags") and getattr(stat, "UF_IMMUTABLE", 0),
                         "file flags are not available")
    def test_an_unlocked_top_with_a_locked_subfolder_keeps_both_files(self):
        self.check_locked_entry("folder", locked_folder=True)

    def test_idle_ticket_scratch_goes(self):
        self.assertTrue(self.gone(self.folder("ask7392-home4-nAPWtR")))

    def test_idle_ticket_scratch_under_the_shared_opencode_folder_goes(self):
        d = self.folder("opencode", "red-ask7587-full.2Jjo1L")
        self.assertTrue(self.gone(d, rule="systmp-opencode"))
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
                     ["-c", "user.name=t", "-c", "user.email=dev@acme-corp.com", "commit", "-qm", "c"]):
            subprocess.run(["git", *args], cwd=d, check=True)
        loose = loose_objects(d)
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        for rel, data in loose.items():
            self.assertEqual(store[rel], data, rel)

    def test_ticket_scratch_a_process_is_in_stays(self):
        d = self.folder("ask7001-live")
        self.assertFalse(self.gone(d, live=[os.path.join(d, "f.txt")]))

    def user_temp(self, name, hours=30):
        """The shape of 2026-12-27 in the per-user temp folder: copies of two repos with
        no .git, and one document. Ten of them, 5 GB, and the rule looked elsewhere."""
        d = os.path.join(self.e.tmpbase, "T", name)
        for rel, text in (("site/tracked.pdf", "in git"), ("app/src/notes.md", "only copy"),
                          ("out/draft.pdf", "a document")):
            os.makedirs(os.path.dirname(os.path.join(d, rel)))
            with open(os.path.join(d, rel), "w") as fh:
                fh.write(text)
        age(d, hours)
        return d

    def test_ticket_folders_in_the_user_temp_folder_go_and_are_saved(self):
        draft, live = self.user_temp("ask-7261-draft.1Tkufy"), self.user_temp("ask-7261-live.3fz7")
        other = self.user_temp("draft")
        self.assertTrue(self.gone(draft))
        self.assertFalse(os.path.exists(live))
        self.assertTrue(os.path.exists(other))
        self.assertEqual(read_salvage(self.e.home),
                         {"app/src/notes.md": b"only copy", "out/draft.pdf": b"a document"})

    def test_a_user_temp_ticket_folder_in_use_or_just_put_there_stays(self):
        d = self.user_temp("ask-7261-draft.1Tkufy")
        self.assertFalse(self.gone(d, live=[os.path.join(d, "app", "src", "notes.md")]))
        self.assertFalse(self.gone(d, ahead_h=2))       # old mtimes, put there 2 hours ago
        self.assertEqual(read_salvage(self.e.home), {})
        self.assertTrue(self.gone(d))                   # the control: the same folder, idle

    def test_a_secret_in_a_user_temp_ticket_folder_stays_and_is_not_archived(self):
        d = self.user_temp("ask-7261-draft.1Tkufy")
        secret = os.path.join(d, "app", ".env")
        with open(secret, "w") as fh:
            fh.write("made up")
        age(d, 30)
        self.assertFalse(self.gone(d))
        self.assertTrue(os.path.exists(secret))
        self.assertFalse(os.path.exists(os.path.join(d, "site")))   # its other parts are proven
        self.assertNotIn("app/.env", read_salvage(self.e.home))

    def review_folder(self, name, *root):
        """The shape of a review folder of 2026-12-25: a clone whose commit no remote
        holds, a folder a test left shut, and a link to nothing."""
        d = os.path.join(*(root or (self.e.systmp,)), name)
        os.makedirs(os.path.join(d, "pt4", "shut"))
        clone = os.path.join(d, "clone")
        git_cmd("clone", "-q", self.projects, clone, cwd=self.e.td.name)
        with open(os.path.join(clone, "fix.txt"), "w") as fh:
            fh.write("unpushed")
        git_cmd("add", ".", cwd=clone)
        git_cmd("-c", "user.name=t", "-c", "user.email=dev@acme-corp.com", "commit", "-qm", "mine", cwd=clone)
        os.remove(os.path.join(clone, "fix.txt"))        # only the commit has it now
        with open(os.path.join(d, "pt4", "shut", "note.md"), "w") as fh:
            fh.write("only copy")
        os.symlink("/nowhere/at/all", os.path.join(d, "pt4", "broken"))
        age(d, 30)
        shut = os.path.join(d, "pt4", "shut")
        os.chmod(shut, 0)
        self.addCleanup(lambda: os.path.isdir(shut) and os.chmod(shut, 0o700))
        return d

    def test_an_old_review_folder_goes_and_its_unpushed_commit_is_saved(self):
        user = os.path.join(self.e.tmpbase, "T")
        folders = [self.review_folder("rev977.3x1ru9"), self.review_folder("chiefrev1013"),
                   self.review_folder("tmp.1Tkufy9QwE", user), self.review_folder("replay-0rx_bfoq", user)]
        self.assertTrue(self.gone(folders[0]), looked_text(self.e.home))
        self.assertEqual([d for d in folders if os.path.exists(d)], [])
        saved = read_salvage(self.e.home)
        self.assertEqual(saved["pt4/shut/note.md"], b"only copy")
        self.assertTrue([n for n in saved if n.startswith("clone/.git/objects/")], sorted(saved))

    def test_an_old_review_folder_in_use_or_just_put_there_stays(self):
        d = self.review_folder("rev977.3x1ru9")
        self.assertFalse(self.gone(d, live=[os.path.join(d, "clone")]))
        self.assertFalse(self.gone(d, ahead_h=2))
        self.assertEqual(read_salvage(self.e.home), {})
        self.assertTrue(self.gone(d))                   # the control: the same folder, idle

    def test_a_secret_in_an_old_review_folder_stays_and_is_not_archived(self):
        d = self.review_folder("pr977rev")
        secret = os.path.join(d, "app", ".env")
        os.makedirs(os.path.dirname(secret))
        with open(secret, "w") as fh:
            fh.write("made up")
        age(os.path.dirname(secret), 30)
        self.assertFalse(self.gone(d))
        self.assertTrue(os.path.exists(secret))
        self.assertFalse(os.path.exists(os.path.join(d, "clone")))
        self.assertNotIn("app/.env", read_salvage(self.e.home))

    def test_a_folder_that_is_not_a_run_of_ours_stays(self):
        user = os.path.join(self.e.tmpbase, "T")
        for name in ("com.apple.trial.a1b2c3d4", "com.google.Chrome.1Tkufy", "tmux-%d" % os.getuid(),
                     "kipi-env-%d" % os.getuid(), "chief-pw-sockets-10061", "studentd", "notes_research",
                     "revenue", "claude-1a2b3c4d"):
            for root in (self.e.systmp, user):
                os.makedirs(os.path.join(root, name))
        plain = os.path.join(user, "tmp.1Tkufy9QwE")     # no git: the rules for tmp.X decide
        os.makedirs(plain)
        with open(os.path.join(plain, "draft.pdf"), "w") as fh:
            fh.write("a document")
        self.assertTrue(self.gone(self.folder("rev977")))
        self.assertEqual([len(os.listdir(r)) for r in (self.e.systmp, user)], [9, 10])

    def test_an_idle_pytest_run_goes_and_its_parent_stays(self):
        d = self.folder("pytest-of-me", "pytest-41")
        self.assertTrue(self.gone(d, rule="systmp-pytest"))
        self.assertTrue(os.path.isdir(os.path.dirname(d)))

    def pytest_run(self, name, hours, pid=None):
        """A run folder, last changed hours ago, with the lock pytest writes for pid."""
        d = self.folder("pytest-of-me", name)
        if pid is not None:
            with open(os.path.join(d, ".lock"), "w") as fh:
                fh.write(str(pid))
        return d, {"ahead_h": hours, "rule": "systmp-pytest"}      # ctime: the clock moves

    def test_a_killed_pytest_run_goes_after_an_hour(self):
        dead = subprocess.Popen(["true"])
        dead.wait()
        d, at = self.pytest_run("pytest-41", 0.9, dead.pid)
        self.assertFalse(self.gone(d, **at))
        self.assertTrue(self.gone(d, **dict(at, ahead_h=1.1)))

    def test_a_pytest_run_whose_process_lives_stays(self):
        d, at = self.pytest_run("pytest-41", 50, os.getpid())
        self.assertFalse(self.gone(d, **at))

    def test_a_dead_child_nobody_collected_does_not_keep_a_pytest_run(self):
        child = subprocess.Popen(["true"])
        self.addCleanup(child.wait)
        for _ in range(100):
            state = subprocess.run(["ps", "-p", str(child.pid), "-o", "stat="],
                                   capture_output=True, text=True).stdout.strip()
            if state.startswith("Z"):
                break
            time.sleep(0.1)
        self.assertTrue(state.startswith("Z"), state)
        d, at = self.pytest_run("pytest-41", 1.1, child.pid)
        self.assertTrue(self.gone(d, **at))

    def test_a_process_younger_than_the_lock_does_not_keep_a_pytest_run(self):
        later = subprocess.Popen(["sleep", "300"])
        self.addCleanup(later.wait)
        self.addCleanup(later.kill)
        d, at = self.pytest_run("pytest-41", 1.1, later.pid)
        self.assertFalse(self.gone(d, **at))
        written = time.time() - 60
        os.utime(os.path.join(d, ".lock"), (written, written))
        self.assertTrue(self.gone(d, **at))

    def test_a_pytest_lock_that_names_no_process_keeps_the_run(self):
        d, at = self.pytest_run("pytest-41", 50, "")
        self.assertFalse(self.gone(d, **at))

    def test_a_file_dated_ahead_does_not_keep_a_pytest_run(self):
        d, at = self.pytest_run("pytest-41", 1.1)
        future = time.time() + 86400 * 365 * 100
        os.utime(os.path.join(d, "f.txt"), (future, future))
        self.assertTrue(self.gone(d, **at))

    def test_an_older_entry_does_not_hide_a_fresh_one_in_a_pytest_run(self):
        # The walk may stop at the first entry that is young, and only at the rule's own bound.
        d, at = self.pytest_run("pytest-41", 0)
        os.makedirs(os.path.join(d, "a"))
        time.sleep(2)
        fresh = os.path.join(d, "f.txt")
        with open(fresh, "a") as fh:
            fh.write("y")
        at["ahead_h"] = (os.stat(fresh).st_ctime + 3599 - time.time()) / 3600
        self.assertFalse(self.gone(d, **at))
        self.assertTrue(self.gone(d, **dict(at, ahead_h=at["ahead_h"] + 0.1)))

    def test_a_killed_gate_run_leaves_nothing_for_good(self):
        # capability-gate.py removes its folder itself, unless it is killed (PR 1685). A test's
        # repo in it made the rule for the empty folder keep the whole of it.
        gate = os.path.join(self.e.tmpbase, "T", "pytest-of-gate-ab12")
        run = os.path.join(gate, "pytest-of-me", "pytest-0")
        repo = os.path.join(run, "test_x0")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        age(gate, 30)
        self.gone(run, rule="tmp-test-prefixes")
        self.assertTrue(os.path.isdir(run))
        self.assertTrue(self.gone(run, rule="systmp-pytest"))
        age(gate, 30)
        self.assertTrue(self.gone(gate, rule="tmp-test-prefixes"))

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

    def test_a_remote_that_is_the_repo_itself_is_not_another_place(self):
        fleet = make_fleet(self.e.home, {"base.txt": b"base"})
        with open(os.path.join(fleet, "self-only.txt"), "wb") as fh:
            fh.write(b"only in this repo")
        git_cmd("add", "-A", cwd=fleet)
        git_cmd("commit", "-qm", "self only", cwd=fleet)
        git_cmd("remote", "add", "self", fleet, cwd=fleet)
        git_cmd("fetch", "-q", "self", cwd=fleet)
        d = os.path.join(self.e.systmp, "ask7790-self-remote")
        os.makedirs(d)
        with open(os.path.join(d, "self-only.txt"), "wb") as fh:
            fh.write(b"only in this repo")
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["self-only.txt"], b"only in this repo")

    def test_the_listing_names_a_held_git_head_for_restore(self):
        fleet = make_fleet(self.e.home, {"head-content.txt": b"ref: refs/heads/main\n"})
        d = os.path.join(self.e.systmp, "ask7790-clone-head")
        git_cmd("clone", "-q", fleet, d, cwd=self.e.td.name)
        with open(os.path.join(d, ".git", "HEAD"), "rb") as fh:
            head = fh.read()
        self.assertEqual(head, b"ref: refs/heads/main\n")
        with open(os.path.join(d, "unique-unheld.txt"), "wb") as fh:
            fh.write(b"unique")
        self.assertTrue(self.gone(d))
        name, mode, data = read_saved_listing(self.e.home)
        self.assertEqual(name, ".kipi-names.tsv")
        self.assertEqual(mode & 0o777, 0o600)
        names = {}
        for line in data.decode("utf-8").splitlines():
            cid, rel_json = line.split("\t", 1)
            names[json.loads(rel_json)] = cid
        expected = subprocess.check_output(
            ["git", "-C", fleet, "hash-object", "--stdin"],
            input=head).strip().decode("ascii")
        self.assertEqual(names[".git/HEAD"], expected)
        out = subprocess.check_output(["git", "-C", fleet, "cat-file", "-p", expected])
        self.assertEqual(out, b"ref: refs/heads/main\n")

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

    def test_two_names_for_one_inode_both_come_back(self):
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
            # One copy since part five: 8 equal packs made a save of 9.89 GB.
            self.assertEqual([tf.getmember(n).islnk() for n in "ab"], [False, True])
        back = os.path.join(self.e.home, "back")
        os.makedirs(back)
        subprocess.run(["tar", "-xzf", tar, "-C", back], check=True)
        for name in "ab":
            with open(os.path.join(back, name), "rb") as fh:
                self.assertEqual(fh.read(), b"same bytes")

    def test_a_pyc_with_its_source_is_rebuilt_and_one_without_is_saved(self):
        d = os.path.join(self.e.systmp, "ask7790-pyc")
        cache = os.path.join(d, "pkg", "__pycache__")
        os.makedirs(cache)
        with open(os.path.join(d, "pkg", "mod.py"), "wb") as fh:
            fh.write(b"source")
        st = os.lstat(os.path.join(d, "pkg", "mod.py"))
        header = (b"\x00" * 4 + (0).to_bytes(4, "little")
                  + (int(st.st_mtime) & 0xffffffff).to_bytes(4, "little")
                  + (st.st_size & 0xffffffff).to_bytes(4, "little"))
        with open(os.path.join(cache, "mod.cpython-39.pyc"), "wb") as fh:
            fh.write(header + b"bytecode")
        with open(os.path.join(cache, "orphan.cpython-39.pyc"), "wb") as fh:
            fh.write(b"orphan bytecode")
        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        self.assertEqual(store["pkg/mod.py"], b"source")
        self.assertNotIn("pkg/__pycache__/mod.cpython-39.pyc", store)
        self.assertEqual(store["pkg/__pycache__/orphan.cpython-39.pyc"], b"orphan bytecode")

    def test_a_real_timestamp_pyc_needs_the_same_source_size_and_mtime(self):
        d = os.path.join(self.e.systmp, "ask7790-pyc-real")
        os.makedirs(d)
        cases = {}
        for label in ("size", "mtime", "unchanged"):
            pkg = os.path.join(d, label, "pkg")
            cache = os.path.join(pkg, "__pycache__")
            os.makedirs(cache)
            source = os.path.join(pkg, "mod.py")
            with open(source, "wb") as fh:
                fh.write(b"print('original')\n")
            pyc = os.path.join(cache, "mod.cpython-39.pyc")
            py_compile.compile(source, cfile=pyc, doraise=True,
                               invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
            cases[label] = (source, pyc)

        source, _pyc = cases["size"]
        st = os.lstat(source)
        with open(source, "wb") as fh:
            fh.write(b"print('a different size')\n")
        os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertNotEqual(os.lstat(source).st_size, st.st_size)
        self.assertEqual(int(os.lstat(source).st_mtime), int(st.st_mtime))

        source, _pyc = cases["mtime"]
        st = os.lstat(source)
        with open(source, "wb") as fh:
            fh.write(b"print('changed!')\n")
        os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))
        self.assertEqual(os.lstat(source).st_size, st.st_size)
        self.assertNotEqual(int(os.lstat(source).st_mtime), int(st.st_mtime))

        self.assertTrue(self.gone(d))
        store = read_salvage(self.e.home)
        for label in ("size", "mtime"):
            self.assertIn(os.path.relpath(cases[label][1], d), store, label)
            self.assertIn(os.path.relpath(cases[label][0], d), store)
        self.assertNotIn(os.path.relpath(cases["unchanged"][1], d), store)
        self.assertIn(os.path.relpath(cases["unchanged"][0], d), store)

    def test_a_hash_based_pyc_is_saved(self):
        # Its header names a hash of the source, and nothing here checks that hash.
        d = os.path.join(self.e.systmp, "ask7790-pyc-hash")
        cache = os.path.join(d, "pkg", "__pycache__")
        os.makedirs(cache)
        with open(os.path.join(d, "pkg", "mod.py"), "wb") as fh:
            fh.write(b"source")
        header = b"\x00" * 4 + (1).to_bytes(4, "little") + b"\x00" * 8
        with open(os.path.join(cache, "mod.cpython-39.pyc"), "wb") as fh:
            fh.write(header + b"bytecode")
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["pkg/__pycache__/mod.cpython-39.pyc"],
                         header + b"bytecode")

    def test_a_large_file_in_a_save_is_read_back_in_pieces(self):
        # 400 MB in one save took 1136 MB of memory (review of PR 1505).
        import tracemalloc
        module = _load("janitor_readback_pieces", SCRIPT)
        big = os.path.join(self.e.home, "big")
        with open(big, "wb") as fh:
            fh.truncate(40 << 20)
        tar = os.path.join(self.e.home, "s.tar.gz")
        with tarfile.open(tar, "w:gz") as tf:
            tf.add(big, arcname="big")
        want = module.content_id(big, os.lstat(big))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(module._tar_readback(tar), {"big": want})
        self.assertLess(tracemalloc.get_traced_memory()[1], 10 << 20)

    def test_a_fifo_named_like_a_pyc_does_not_hang_the_run(self):
        d = os.path.join(self.e.systmp, "ask7790-pyc-fifo")
        os.makedirs(os.path.join(d, "__pycache__"))
        with open(os.path.join(d, "m.py"), "w") as fh:
            fh.write("x")
        os.mkfifo(os.path.join(d, "__pycache__", "m.cpython-312.pyc"))
        self.assertTrue(self.gone(d))

    def test_a_text_file_named_like_a_pyc_is_saved(self):
        d = os.path.join(self.e.systmp, "ask7790-pyc-notes")
        cache = os.path.join(d, "pkg", "__pycache__")
        os.makedirs(cache)
        with open(os.path.join(d, "pkg", "gen.py"), "wb") as fh:
            fh.write(b"print('generated')\n")
        notes = b"not bytecode, just notes\n"
        with open(os.path.join(cache, "gen.notes.pyc"), "wb") as fh:
            fh.write(notes)
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["pkg/__pycache__/gen.notes.pyc"], notes)

    def test_a_shut_folder_inside_is_opened_and_saved_before_it_goes(self):
        """It stayed until 2026-12-29: 45 folders, 621 MB, most of one PR's reviews, stood
        for a test's folder at mode 000. The proof reads all of it now, as in a scratchpad."""
        d = self.folder("ask7790-locked")
        inner = os.path.join(d, "vault")
        os.makedirs(inner)
        with open(os.path.join(inner, "f"), "w") as fh:
            fh.write("x")
        os.chmod(inner, 0)
        self.addCleanup(lambda: os.path.isdir(inner) and os.chmod(inner, 0o700))
        self.assertFalse(self.gone(d, live=[os.path.join(d, "f.txt")]))
        self.assertEqual(os.stat(inner).st_mode & 0o777, 0)     # in use: not even opened
        self.assertTrue(self.gone(d))
        self.assertEqual(read_salvage(self.e.home)["vault/f"], b"x")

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
        self.assertEqual(caught.exception.tag, "skip-store-down")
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

    def test_a_part_with_another_writers_name_is_never_reused(self):
        d = self.folder("ask7790-part", {"f.txt": b"secret"})
        module = _load("janitor_part_excl", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        seen, save, names = module.prove_named(ctx, d)
        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            dest = module.save_dir(ctx, d)
            final = os.path.join(dest, module._tar_name(d, save))
            part = "%s.999999-deadbeef.part" % final
            with open(part, "wb") as fh:
                fh.write(b"stale")
            returned = module.save_proven(ctx, d, seen, save, names=names)
        self.assertEqual(returned, final)
        self.assertTrue(os.path.exists(part))
        with open(part, "rb") as fh:
            self.assertEqual(fh.read(), b"stale")
        assert_saved_readback(self, module, final, save)

    def test_a_salvage_part_is_exclusive_no_follow_and_0600(self):
        d = self.folder("ask7790-part-flags", {"f.txt": b"x"})
        module = _load("janitor_part_flags", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        seen, save, names = module.prove_named(ctx, d)
        captured = []
        real_open = module.os.open

        def spy(path, flags, mode=0o777):
            if path.endswith(".part"):
                captured.append((path, flags, mode))
            return real_open(path, flags, mode)

        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            with mock.patch.object(module.os, "open", spy):
                final = module.save_proven(ctx, d, seen, save, names=names)
        self.assertEqual(len(captured), 1)
        part, flags, mode = captured[0]
        self.assertTrue(flags & os.O_EXCL)
        self.assertTrue(flags & getattr(os, "O_NOFOLLOW", 0))
        self.assertEqual(mode, 0o600)
        stem = os.path.basename(final)
        self.assertRegex(os.path.basename(part),
                         r"^%s\.[0-9]+-[0-9a-f]{8}\.part$" % re.escape(stem))

    def test_an_old_scratch_part_is_removed_but_a_fresh_one_is_not(self):
        d = self.folder("ask7790-old-part", {"f.txt": b"x"})
        module = _load("janitor_part_age", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        seen, save, names = module.prove_named(ctx, d)
        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            dest = module.save_dir(ctx, d)
            old = os.path.join(dest, "scratch__old.tar.gz.1-aaaaaaaa.part")
            fresh = os.path.join(dest, "scratch__fresh.tar.gz.2-bbbbbbbb.part")
            for path in (old, fresh):
                with open(path, "wb") as fh:
                    fh.write(b"partial")
            now = time.time()
            os.utime(old, (now - 2 * 86400, now - 2 * 86400))
            os.utime(fresh, (now, now))
            module.save_proven(ctx, d, seen, save, names=names)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))

    def test_prove_delegates_to_prove_named_and_drops_names(self):
        module = _load("janitor_prove_wrapper", SCRIPT)
        ctx = fake_ctx(self.e.home)
        with mock.patch.object(module, "prove_named",
                               return_value=({"seen": 1}, {"save": 2}, {"f": "x"})) as p:
            self.assertEqual(module.prove(ctx, "top"), ({"seen": 1}, {"save": 2}))
        p.assert_called_once_with(ctx, "top", own_tree=False)

    def test_the_stable_proof_api_lists_prove_named(self):
        module = _load("janitor_stable_names", SCRIPT)
        with open(module.__file__, encoding="utf-8") as fh:
            self.assertIn("#   prove_named\n", fh.read())

    def test_prove_and_save_proven_keep_the_47355e15b_shape(self):
        d = self.folder("ask7790-old-api", {"f.txt": b"x"})
        module = _load("janitor_old_api", SCRIPT)
        proof = SimpleNamespace(home=self.e.home, fleet_repos=[], held_ids=set(),
                                salvage_store=None, kept_git=[], unsaved=[],
                                log=lambda *args, **kwargs: None)
        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            result = module.prove(proof, d)
            self.assertEqual(len(result), 2)
            seen, save = result
            self.assertTrue(save)
            final = module.save_proven(proof, d, seen, save, "scratch")
            self.assertEqual(set(module._tar_readback(final)), set(save))
            listed_ok = module.save_proven(proof, d, seen, save, "scratch", names={})
            self.assertEqual(listed_ok, final)
            self.assertEqual(set(module._tar_readback(final)), set(save))
            other = self.folder("ask7790-old-api-listed", {"g.txt": b"y"})
            seen2, save2 = module.prove(proof, other)
            listed = module.save_proven(proof, other, seen2, save2, names={})
            readback = module._tar_readback(listed)
            self.assertEqual(set(readback) - set(save2), {".kipi-names.tsv"})
            self.assertEqual(module.save_proven(proof, other, seen2, save2), listed)

    def test_two_writers_of_the_same_save_share_the_final_tar(self):
        d = self.folder("ask7790-two-writers", {"f.txt": b"x"})
        module = _load("janitor_two_writers", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        seen, save, names = module.prove_named(ctx, d)
        real = module._tar_readback
        nested = []
        active = {"second": False}

        def run_second(path):
            if not active["second"]:
                active["second"] = True
                other = fake_ctx(self.e.home)
                other.held_ids = set()
                other.log = lambda *args, **kwargs: None
                with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
                    nested.append(module.save_proven(other, d, seen, save, names=names))
            return real(path)

        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            with mock.patch.object(module, "_tar_readback", run_second):
                first = module.save_proven(ctx, d, seen, save, names=names)
        self.assertEqual(len(nested), 1)
        self.assertEqual(first, nested[0])
        self.assertTrue(os.path.isfile(first))
        assert_saved_readback(self, module, first, save)
        store = os.path.dirname(first)
        self.assertEqual(glob.glob(os.path.join(store, "*.part")), [])

    def test_a_save_that_would_take_over_half_of_the_folder_stays_and_is_named(self):
        d = self.folder("ask7790-cap", {"big.bin": os.urandom(2 * 1024 * 1024)})
        module = _load("janitor_cap", SCRIPT)
        rc, out = self.main(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(d))
        summary = json.loads(out)
        self.assertEqual(summary["rules"]["systmp-ticket-scratch"], {"skip-save-too-big": 1})
        self.assertIn("big.bin", looked_text(self.e.home))
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        self.assertEqual(glob.glob(os.path.join(store, "*.tar.gz")), [])

    def test_a_store_that_cannot_be_written_is_one_state_with_an_end(self):
        folders = [self.folder("ask7790-store-%d" % i, {"f.txt": b"x"}) for i in range(3)]
        module = _load("janitor_store_down", SCRIPT)
        parent = os.path.join(self.e.home, ".local", "state", "kipi")
        store = os.path.join(parent, "worktree-salvage")
        os.makedirs(parent)

        def no_room(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")

        for case in ("not a folder", "no room", "no permission"):
            with self.subTest(case=case):
                if case == "not a folder":
                    with open(store, "w") as fh:
                        fh.write("x")
                    ctx_mgr = contextlib.nullcontext()
                elif case == "no room":
                    os.unlink(store)
                    ctx_mgr = mock.patch.object(module.tarfile, "open", no_room)
                else:
                    os.chmod(store, 0o500)
                    self.addCleanup(os.chmod, store, 0o700)
                    ctx_mgr = contextlib.nullcontext()
                before = log_text(self.e.home).count('"save-store"')
                with ctx_mgr:
                    rc, out = self.main(module)
                # No alert can go out here. A broken store needs one; a full disk does not.
                self.assertEqual(rc, 0 if case == "no room" else 1, out)
                for d in folders:
                    self.assertTrue(os.path.exists(os.path.join(d, "f.txt")))
                s = json.loads(out)
                self.assertEqual(s["save_store_waiting"], 3)
                self.assertTrue(s["save_store_down"])
                self.assertEqual(s["unsaved"], [])
                self.assertEqual(log_text(self.e.home).count('"save-store"'), before + 1)
        os.chmod(store, 0o700)
        rc, out = self.main(module)             # the end: the store is there again
        self.assertEqual(rc, 0, out)
        self.assertIsNone(json.loads(out)["save_store_down"])
        for d in folders:
            self.assertFalse(os.path.exists(d))

    def test_a_readback_that_differs_keeps_the_folder_and_leaves_no_part(self):
        d = self.folder("ask7790-readback", {"f.txt": b"x"})
        module = _load("janitor_readback", SCRIPT)
        with mock.patch.object(module, "_tar_readback", lambda path: {}):
            rc, out = self.main(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(d))
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        self.assertEqual(glob.glob(os.path.join(store, "*.part")), [])
        self.assertIn("skip-unsaved", looked_text(self.e.home))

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
                    seen, save, names = module.prove_named(ctx, d)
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
                        module.save_and_delete(ctx, rule, d, seen, save, names)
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
        seen, save, names = module.prove_named(ctx, d)
        self.assertEqual(save, {})
        z = os.path.join(d, "z.txt")
        with open(z, "wb") as fh:
            fh.write(b"changed")
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save, names)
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
        seen, save, names = module.prove_named(ctx, d)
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
            module.save_and_delete(ctx, rule, d, seen, save, names)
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
        seen, save, names = module.prove_named(ctx, d)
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
            module.save_and_delete(ctx, rule, d, seen, save, names)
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
        seen, save, names = module.prove_named(ctx, d)
        self.assertEqual(save, {})
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save, names)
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
        seen, save, names = module.prove_named(ctx, d)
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
            module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-changed")
        with open(new, "rb") as fh:
            self.assertEqual(fh.read(), b"new")

    def test_only_a_remote_on_github_holds_anything(self):
        # The refs are the same in each case. Only the address differs.
        module = _load("janitor_on_github", SCRIPT)
        fleet = make_fleet(self.e.home, {"base.txt": b"base"})
        blob = hashlib.sha1(b"blob 4\0base").digest()
        short = socket.gethostname().split(".")[0]
        for url, held in (
                (ON_GITHUB, True), ("git@github.com:o/r.git", True), ("github.com:o/r.git", True),
                ("https://u:p@GitHub.com/o/r.git", True),
                ("ssh://git@github.com:22/o/r.git", True), ("work:o/r.git", False),
                (fleet, False), ("../fleet", False), ("github.com/r", False),
                ("/srv/github.com:o/r", False), ("file://" + fleet, False),
                ("file://github.com/r", False), ("https://github.com.example/o/r.git", False),
                ("https://box/github.com/r.git", False), ("https://box@evil/github.com:o/r", False),
                ("http://github.com/o/r.git", False), ("https://github.com/moved/r.git", False),
                ("http://localhost:3000/r.git", False), ("ssh://git@[::1]/r.git", False),
                ("http://0/r.git", False), ("ext::cat github.com:r", False),
                (short + ":r.git", False), ("ssh://git@%s/r.git" % short.lower(), False)):
            with self.subTest(url=url):
                git_cmd("remote", "set-url", "origin", url, cwd=fleet)
                git_cmd("config", "url.%s/.insteadOf" % self.e.home, "work:", cwd=fleet)
                git_cmd("config", "url.%s/m/.insteadOf" % self.e.home,
                        "https://github.com/moved/", cwd=fleet)
                self.assertEqual(blob in module.held_objects(fake_ctx(self.e.home)), held)

    def test_refs_with_no_remote_and_a_nested_remote_name_hold_nothing(self):
        module = _load("janitor_nested_remote", SCRIPT)
        fleet = make_fleet(self.e.home, {"base.txt": b"base"})
        blob = hashlib.sha1(b"blob 4\0base").digest()
        # git refuses to add this name itself; a config file can still hold it.
        git_cmd("config", "remote.origin/near.url", fleet, cwd=fleet)
        self.assertNotIn(blob, module.held_objects(fake_ctx(self.e.home)))
        git_cmd("config", "--remove-section", "remote.origin/near", cwd=fleet)
        self.assertIn(blob, module.held_objects(fake_ctx(self.e.home)))
        git_cmd("config", "--remove-section", "remote.origin", cwd=fleet)
        self.assertNotIn(blob, module.held_objects(fake_ctx(self.e.home)))

    def test_a_folder_that_is_all_held_logs_its_contents_and_a_saved_one_does_not(self):
        make_fleet(self.e.home, {"held.txt": b"held words"})
        held = self.folder("ask7790-all-held", {"mine/copy.txt": b"held words"})
        saved = self.folder("ask7790-one-new", {"new.txt": b"new words"})
        rc, out = self.main(_load("janitor_held_contents", SCRIPT))
        self.assertEqual(rc, 0, out)
        recs = [json.loads(line) for line in log_text(self.e.home).splitlines()]
        got = {d: [r["action"] for r in recs if r.get("path") == d and r["action"] in
                   ("contents", "saved", "delete")] for d in (held, saved)}
        self.assertEqual(got, {held: ["contents", "delete"], saved: ["saved", "delete"]})
        rec = [r for r in recs if r.get("path") == held and r["action"] == "contents"][0]
        self.assertEqual((rec["files"], rec["names"]), (1, ["mine/copy.txt"]))

    def test_names_mark_a_rebuilt_pyc(self):
        d = self.folder("ask7790-names-rebuilt", {"pkg/mod.py": b"source"})
        cache = os.path.join(d, "pkg", "__pycache__")
        os.makedirs(cache)
        st = os.lstat(os.path.join(d, "pkg", "mod.py"))
        header = (b"\x00" * 4 + (0).to_bytes(4, "little")
                  + (int(st.st_mtime) & 0xffffffff).to_bytes(4, "little")
                  + (st.st_size & 0xffffffff).to_bytes(4, "little"))
        with open(os.path.join(cache, "mod.cpython-39.pyc"), "wb") as fh:
            fh.write(header + b"bytecode")
        module = _load("janitor_names_rebuilt", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        _seen, save, names = module.prove_named(ctx, d)
        self.assertEqual(set(save), {"pkg/mod.py"})
        self.assertEqual(names["pkg/__pycache__/mod.cpython-39.pyc"], "rebuilt")

    def test_a_linked_trees_git_entry_is_unlinked_last(self):
        d = os.path.join(self.e.systmp, "ask7790-own-tree")
        git_cmd("worktree", "add", "-q", "--detach", d, "HEAD", cwd=self.e.repo)
        z = os.path.join(d, "z.py")
        with open(z, "wb") as fh:
            fh.write(b"original")
        module = _load("janitor_git_last", SCRIPT)
        rule = SimpleNamespace(name="test", gate=None)
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save, names = module.prove_named(ctx, d, own_tree=True)
        self.assertIn(".git", seen)
        real_unlink = module.os.unlink
        calls = []

        def unlink_and_change_z(path):
            calls.append(path)
            if len(calls) == 1:
                with open(z, "wb") as fh:
                    fh.write(b"changed during delete")
            return real_unlink(path)

        with mock.patch.object(module.os, "unlink", unlink_and_change_z):
            with self.assertRaises(module.Kept) as caught:
                module.delete_proven(d, seen)
        self.assertEqual(caught.exception.tag, "skip-changed")
        self.assertTrue(os.path.exists(d))
        status = subprocess.run(["git", "-C", d, "status"],
                                capture_output=True, text=True)
        self.assertEqual(status.returncode, 0, status.stderr)

    def test_tar_name_is_content_addressed_without_a_run_id(self):
        module = _load("janitor_tar_name_content", SCRIPT)
        top = os.path.join(self.e.systmp, "ask7790-name")
        save = {"b.txt": bytes(range(20)), "a.txt": None}
        name = module._tar_name(top, save)
        self.assertEqual(name, module._tar_name(top, dict(save)))
        self.assertRegex(name, r"^scratch__.*-[0-9a-f]{16}\.tar\.gz$")
        other = dict(save)
        other["a.txt"] = b"\x01" * 20
        self.assertNotEqual(name, module._tar_name(top, other))
        self.assertNotEqual(name, module._tar_name(top + "-other", save))

    def test_a_retry_of_the_same_save_writes_one_tar(self):
        d = self.folder("ask7790-retry", {"f.txt": b"x"})
        module = _load("janitor_retry_tar", SCRIPT)
        real_unlink = module.os.unlink
        failures = []

        def fail_first(path):
            if path == os.path.join(d, "f.txt") and not failures:
                failures.append(path)
                raise OSError("injected unlink failure")
            return real_unlink(path)

        with mock.patch.object(module.os, "unlink", fail_first):
            _rc1, out1 = self.main(module)
            self.assertTrue(failures, out1)
            store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
            tars = sorted(glob.glob(os.path.join(store, "scratch__*.tar.gz")))
            self.assertEqual(len(tars), 1, out1)
            before = os.stat(tars[0])
            rc2, out2 = self.main(module)
        self.assertEqual(rc2, 0, out2)
        self.assertFalse(os.path.exists(d))
        tars = sorted(glob.glob(os.path.join(store, "scratch__*.tar.gz")))
        self.assertEqual(len(tars), 1)
        after = os.stat(tars[0])
        self.assertEqual((before.st_ino, before.st_mtime_ns, before.st_size),
                         (after.st_ino, after.st_mtime_ns, after.st_size))

    def test_an_existing_tar_that_cannot_be_read_is_left_untouched(self):
        d = self.folder("ask7790-bad-final", {"f.txt": b"x"})
        module = _load("janitor_bad_final", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        seen, save, names = module.prove_named(ctx, d)
        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            dest = module.save_dir(ctx, d)
            final = os.path.join(dest, module._tar_name(d, save))
            with open(final, "wb") as fh:
                fh.write(b"not a tar")
            rule = SimpleNamespace(name="test", gate=None)
            with self.assertRaises(module.Kept) as caught:
                module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-unsaved")
        self.assertTrue(os.path.exists(d))
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), b"not a tar")

    def test_an_existing_tar_with_different_content_is_left_untouched(self):
        d = self.folder("ask7790-other-final", {"f.txt": b"proven"})
        module = _load("janitor_other_final", SCRIPT)
        rule = SimpleNamespace(name="test", gate=None)
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save, names = module.prove_named(ctx, d)
        self.assertEqual(list(save), ["f.txt"])
        store = module.save_dir(ctx, d)
        final = os.path.join(store, module._tar_name(d, save))
        other = os.path.join(self.e.td.name, "other.txt")
        with open(other, "wb") as fh:
            fh.write(b"other content")
        with tarfile.open(final, "w:gz") as tf:
            tf.add(other, arcname="other.txt")
        with open(final, "rb") as fh:
            before = fh.read()
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-unsaved")
        self.assertTrue(os.path.exists(d))
        self.assertTrue(os.path.exists(os.path.join(d, "f.txt")))
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), before)

    @pytest.mark.mac_only  # skips on a GitHub runner, so the commit runs it (ASK-7719)
    @unittest.skipUnless(hasattr(os, "chflags") and getattr(stat, "UF_IMMUTABLE", 0),
                         "file flags are not available")
    def test_locked_entries_are_kept_without_a_tar(self):
        module = _load("janitor_locked_flags", SCRIPT)

        def unlock(path):
            try:
                os.chflags(path, 0)
            except OSError:
                pass

        for where in ("file", "folder", "top"):
            with self.subTest(where=where):
                d = self.folder("ask7790-flags-" + where, {"f.txt": b"x"})
                target = os.path.join(d, "f.txt") if where == "file" else d
                os.chflags(target, stat.UF_IMMUTABLE)
                self.addCleanup(unlock, target)
                rc, out = self.main(module)
                self.assertEqual(rc, 0, out)
                self.assertTrue(os.path.exists(d))
                self.assertIn("locked against deletion", looked_text(self.e.home))
                store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
                self.assertEqual(glob.glob(os.path.join(store, "scratch__*.tar.gz")), [])

    def test_an_entry_on_another_volume_is_kept(self):
        d = self.folder("ask7790-volume", {"f.txt": b"x"})
        module = _load("janitor_other_volume", SCRIPT)
        target = os.path.join(d, "f.txt")
        real_lstat = os.lstat

        def other_volume(path):
            st = real_lstat(path)
            if path == target:
                return SimpleNamespace(
                    st_mode=st.st_mode, st_ino=st.st_ino, st_dev=st.st_dev + 1,
                    st_nlink=st.st_nlink, st_size=st.st_size,
                    st_mtime_ns=st.st_mtime_ns, st_ctime_ns=st.st_ctime_ns)
            return st

        with mock.patch.object(module.os, "lstat", other_volume):
            with self.assertRaises(module.Kept) as caught:
                module.entries(d, fake_ctx(self.e.home))
        self.assertEqual(caught.exception.tag, "skip-unreadable")
        self.assertEqual(caught.exception.reason, "f.txt is on another volume")

    def test_a_full_store_does_not_stop_a_save(self):
        # It did at 200 MB, and nothing emptied it: every rule on the proof would
        # have stopped for good (ASK-7790 review of ede05bb5b).
        d = self.folder("ask7790-full-store", {"f.txt": b"x"})
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        os.makedirs(store)
        with open(os.path.join(store, "scratch__old.tar.gz"), "wb") as fh:
            fh.truncate(300 * 1024 * 1024)        # sparse: no real 300 MB on the disk
        module = _load("janitor_full_store", SCRIPT)
        rc, js = self.main(module)
        self.assertEqual(rc, 0, js)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(json.loads(js)["save_store_mb"], 300.0)

    def test_unsaved_keeps_are_in_the_printed_and_json_summaries(self):
        folders = [self.folder("ask7790-unsaved-%d" % i,
                               {"f.bin": os.urandom(int(1.2 * 1024 * 1024))})
                   for i in range(4)]
        module = _load("janitor_unsaved_summary", SCRIPT)
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = module.main(["--apply", "--rules", "systmp-ticket-scratch",
                                  "--floor-gb", "5"])
            self.assertEqual(rc, 0, out.getvalue())
            printed = out.getvalue()
            self.assertIn("; not saved, so kept: 4 (", printed)
            self.assertIn("; 1 more in disk-janitor-last-apply.log)", printed)
            for path in sorted(folders)[:3]:
                self.assertIn(path, printed)
            self.assertNotIn(sorted(folders)[3], printed)
            rc, js = self.main(module)
        self.assertEqual(rc, 0, js)
        summary = json.loads(js)
        self.assertEqual(len(summary["unsaved"]), 4)
        for path, entry in zip(sorted(folders), summary["unsaved"]):
            self.assertTrue(entry.startswith(path + ": "), entry)

    def test_a_session_that_returns_after_prove_is_seen_before_delete(self):
        sid, short = SID, SHORT
        d = os.path.join(self.e.claude, "s", short, "scratchpad")
        os.makedirs(d)
        with open(os.path.join(d, "f.txt"), "w") as fh:
            fh.write("x")
        reg = os.path.join(self.e.home, ".claude", "sessions")
        os.makedirs(reg, exist_ok=True)
        module = _load("janitor_session_returns", SCRIPT)
        rule = [r for r in module.RULES if r.name == "claude-session-scratch"][0]
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            ctx = module.Ctx("apply", [rule])
            self.assertIsNone(ctx._short_live_ids)
            seen, save, names = module.prove_named(ctx, d)
            self.assertNotIn(sid, ctx.session_liveness()[0])
            with open(os.path.join(reg, "%d.json" % os.getpid()), "w") as fh:
                json.dump({"pid": os.getpid(), "sessionId": sid}, fh)
            with self.assertRaises(module.Kept) as caught:
                module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-session-live")
        self.assertTrue(os.path.exists(d))

    def test_second_look_compares_ctime_for_hard_links(self):
        d = self.folder("ask7790-hardlink-look", {"a.txt": b"base"})
        a = os.path.join(d, "a.txt")
        b = os.path.join(d, "b.txt")
        os.link(a, b)
        make_fleet(self.e.home, {"a.txt": b"base"})
        module = _load("janitor_hardlink_second_look", SCRIPT)
        rule = SimpleNamespace(name="test", gate=None)
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save, names = module.prove_named(ctx, d)
        self.assertEqual(save, {})
        st = os.lstat(a)
        time.sleep(0.02)
        with open(a, "r+b") as fh:
            fh.write(b"evil")
        os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(os.lstat(a).st_nlink, 2)
        self.assertNotEqual(os.lstat(a).st_ctime_ns, st.st_ctime_ns)
        with self.assertRaises(module.Kept) as caught:
            module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertEqual(caught.exception.tag, "skip-changed")
        for path in (a, b):
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), b"evil")

    def test_per_file_look_ignores_ctime_for_hard_links(self):
        d = self.folder("ask7790-hardlink-unlink", {"a.txt": b"base"})
        a = os.path.join(d, "a.txt")
        os.link(a, os.path.join(d, "b.txt"))
        make_fleet(self.e.home, {"a.txt": b"base"})
        module = _load("janitor_hardlink_per_file", SCRIPT)
        rule = SimpleNamespace(name="test", gate=None)
        self.start_env()
        ctx = module.Ctx("apply", [rule])
        seen, save, names = module.prove_named(ctx, d)
        self.assertEqual(save, {})
        real_entries = module.entries
        touched = []

        def entries_then_touch(top, ctx_arg, **kw):
            now = real_entries(top, ctx_arg, **kw)
            if top == d and not touched:
                touched.append(True)
                st = os.lstat(a)
                with open(a, "r+b") as fh:
                    data = fh.read()
                    fh.seek(0)
                    fh.write(data)
                os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns))
            return now

        with mock.patch.object(module, "entries", entries_then_touch):
            module.save_and_delete(ctx, rule, d, seen, save, names)
        self.assertTrue(touched)
        self.assertFalse(os.path.exists(d))

    def test_a_unix_socket_is_left_out_of_the_save(self):
        module = _load("janitor_socket", SCRIPT)
        tmp = tempfile.TemporaryDirectory(prefix="djs-", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        path = os.path.join(tmp.name, "s")
        self.assertLess(len(path), 104)
        sock.bind(path)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        seen, save, names = module.prove_named(ctx, tmp.name)
        self.assertIn("s", seen)
        self.assertEqual(save, {})
        self.assertEqual(names["s"], "socket")

    def test_a_broken_fleet_repo_gets_a_note(self):
        broken = os.path.join(self.e.home, "projects", "broken")
        os.makedirs(os.path.join(broken, ".git"))
        with open(os.path.join(broken, ".git", "config"), "w") as fh:
            fh.write("[broken\n")
        damaged = make_fleet(self.e.home, {"base.txt": b"base"})      # its commits are gone
        os.rename(os.path.join(damaged, ".git", "objects"), os.path.join(damaged, "gone"))
        os.makedirs(os.path.join(damaged, ".git", "objects"))
        module = _load("janitor_broken_repo_note", SCRIPT)
        real_run = module.subprocess.run
        commands = []

        def recording(*args, **kwargs):
            if args and isinstance(args[0], list):
                commands.append(args[0])
            return real_run(*args, **kwargs)

        with mock.patch.dict(os.environ, janitor_env(self.e)):
            ctx = module.Ctx("apply", [])
            with mock.patch.object(module.subprocess, "run", recording):
                module.held_objects(ctx)
        notes = []
        for line in log_text(self.e.home).splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("action") == "note":
                notes.append(rec)
        for repo, why in ((broken, "cannot list its remotes"), (damaged, "rev-list")):
            self.assertTrue(any(n.get("path") == repo and why in n.get("reason", "")
                                for n in notes), (repo, notes))
        self.assertTrue(any("--no-replace-objects" in cmd for cmd in commands))

    def test_uppercase_git_file_outside_worktree_is_kept(self):
        d = self.folder("ask7790-upper-git", {})
        target = os.path.join(self.e.repo, ".git")
        with open(os.path.join(d, ".GIT"), "w") as fh:
            fh.write("gitdir: %s\n" % target)
        module = _load("janitor_upper_git", SCRIPT)
        ctx = fake_ctx(self.e.home)
        with self.assertRaises(module.Kept) as caught:
            module.entries(d, ctx)
        self.assertEqual(caught.exception.tag, "skip-worktree")
        self.assertTrue(ctx.kept_git)

    def test_module_docstring_states_the_limits(self):
        module = _load("janitor_doc_limits", SCRIPT)
        flat = " ".join(module.__doc__.split())
        self.assertNotIn(
            "A file whose bytes a remote holds leaves no record of its scratch name.", flat)
        self.assertIn("A remote ref is our last fetch of it", flat)
        self.assertIn("A folder with nothing to save leaves no listing.", flat)
        self.assertIn("To restore, `tar -xzf <tar>`", flat)
        self.assertIn("git cat-file -p <id>", flat)
        self.assertIn(
            "Extended attributes and empty folders are not kept; a git folder "
            "restored from a tar may need `mkdir -p .git/refs`.", flat)
        for doc in (module.Proof.__doc__, module.prove.__doc__):
            flat_doc = " ".join(doc.split())
            self.assertIn(
                "With own_tree=True the proof answers for the files on disk only.",
                flat_doc)
            self.assertIn("It does not answer for the index", flat_doc)
            self.assertIn("for a detached HEAD commit", flat_doc)
            self.assertIn("the tree's own git dir holds (reflog, rebase state)",
                          flat_doc)
            self.assertIn("The caller saves those to a ref and a bundle first.",
                          flat_doc)

def restore_one_tar(home, dest):
    tars = sorted(glob.glob(os.path.join(
        home, ".local", "state", "kipi", "worktree-salvage", "*.tar.gz")))
    if len(tars) != 1:
        raise AssertionError("expected one salvage tar, got %r" % tars)
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(tars[0], "r:gz") as tf:
        tf.extractall(dest)
    os.makedirs(os.path.join(dest, ".git", "refs"), exist_ok=True)
    return tars[0]


class ProofInAnotherProcess(unittest.TestCase):
    """worktree-reaper.py loads this file by path and supplies no Ctx."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.repo, self.wt = self.linked_worktree()

    def linked_worktree(self):
        repo = make_fleet(self.e.home, {"tracked.txt": b"tracked"})
        wt = os.path.join(self.e.td.name, "linked")
        git_cmd("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=repo)
        return repo, wt

    def run_child(self, top, store, mode):
        code = textwrap.dedent("""
            import importlib.util
            import os
            import sys
            import tarfile
            import types

            script, home, top, store, mode = sys.argv[1:6]
            os.environ.pop("JANITOR_HOME", None)
            spec = importlib.util.spec_from_file_location("disk_janitor", script)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.Ctx = None

            fake = types.ModuleType("fake_reaper")

            def salvage_target(cfg, top_arg):
                os.makedirs(store, exist_ok=True)
                return store, None

            fake._salvage_target = salvage_target
            proof = module.Proof(home=home, salvage_store=(fake, {}))
            if mode == "nested":
                try:
                    module.prove(proof, top, own_tree=True)
                except module.Kept as kept:
                    if kept.tag != "skip-worktree":
                        raise AssertionError(kept.tag)
                    print(kept.tag)
                else:
                    raise AssertionError("the nested linked worktree was not a stop")
            else:
                seen, save = module.prove(proof, top, own_tree=True)
                tar = module.save_proven(proof, top, seen, save, "reaper")
                module.check_unchanged(proof, top, seen, own_tree=True)
                module.delete_proven(top, seen)
                if tar is None or not os.path.isfile(tar):
                    raise AssertionError("no tar")
                if not os.path.basename(tar).startswith("reaper__"):
                    raise AssertionError(tar)
                if os.path.exists(top):
                    raise AssertionError("the worktree folder remains")
                with tarfile.open(tar, "r:gz") as tf:
                    if set(tf.getnames()) != set(save):
                        raise AssertionError("tar holds more than save")
                    if tf.extractfile("untracked.txt").read() != b"untracked":
                        raise AssertionError("untracked bytes missing")
                print("ok")
        """)
        env = dict(os.environ)
        env.pop("JANITOR_HOME", None)
        return subprocess.run(
            [sys.executable, "-c", code, os.path.abspath(SCRIPT),
             self.e.home, top, store, mode],
            capture_output=True, text=True, env=env, timeout=120)

    def test_the_proof_api_saves_and_deletes_without_a_ctx(self):
        with open(os.path.join(self.wt, "untracked.txt"), "wb") as fh:
            fh.write(b"untracked")
        store = os.path.join(self.e.td.name, "reaper-store")
        r = self.run_child(self.wt, store, "delete")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("ok", r.stdout)

    def test_a_deeper_linked_worktree_is_still_a_stop(self):
        nested = os.path.join(self.wt, "nested")
        git_cmd("worktree", "add", "-q", "--detach", nested, "HEAD", cwd=self.repo)
        store = os.path.join(self.e.td.name, "reaper-store")
        r = self.run_child(self.wt, store, "nested")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("skip-worktree", r.stdout)


class SecretAndCaseProofs(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def folder(self, name):
        d = os.path.join(self.e.systmp, name)
        os.makedirs(d)
        return d

    def run_janitor(self, live=None):
        env = janitor_env(self.e)
        if live is not None:
            env["JANITOR_LIVE"] = json.dumps(live)
        return subprocess.run(
            [sys.executable, SCRIPT, "--apply", "--rules",
             "systmp-ticket-scratch", "--json"],
            capture_output=True, text=True, env=env, timeout=120)

    def test_a_secret_file_keeps_the_whole_folder_and_no_tar(self):
        d = self.folder("ask7790-secret")
        with open(os.path.join(d, "notes.txt"), "w") as fh:
            fh.write("notes")
        with open(os.path.join(d, "server.key"), "w") as fh:
            fh.write("not a real key")
        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.isdir(d))
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        self.assertEqual(glob.glob(os.path.join(store, "*.tar.gz")), [])
        records = [json.loads(line) for line in looked_text(self.e.home).splitlines() if line]
        kept = [rec for rec in records if rec.get("tag") == "skip-secret"]
        self.assertEqual(len(kept), 1)
        self.assertEqual(
            kept[0]["reason"],
            "server.key is a secret file no remote holds; it is never archived")
        summary = json.loads(r.stdout)
        self.assertTrue(any(
            entry.startswith(d + ": server.key is a secret file no remote holds;")
            for entry in summary["unsaved"]))

    def test_prove_alone_refuses_a_secret_file(self):
        d = self.folder("ask7790-secret-prove")
        with open(os.path.join(d, "server.key"), "w") as fh:
            fh.write("not a real key")
        module = _load("janitor_secret_prove", SCRIPT)
        ctx = fake_ctx(self.e.home)
        ctx.held_ids = set()
        ctx.log = lambda *args, **kwargs: None
        with self.assertRaises(module.Kept) as caught:
            module.prove(ctx, d)
        self.assertEqual(caught.exception.tag, "skip-secret")

    def test_save_proven_alone_refuses_a_secret_file_and_writes_no_tar(self):
        d = self.folder("ask7790-secret-save")
        full = os.path.join(d, "server.key")
        with open(full, "w") as fh:
            fh.write("not a real key")
        module = _load("janitor_secret_save", SCRIPT)
        ctx = fake_ctx(self.e.home)
        st = os.lstat(full)
        save = {"server.key": module.content_id(full, st)}
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        os.makedirs(store)
        with mock.patch.dict(os.environ, {"JANITOR_HOME": self.e.home}, clear=False):
            with self.assertRaises(module.Kept) as caught:
                module.save_proven(ctx, d, {"server.key": st}, save)
        self.assertEqual(caught.exception.tag, "skip-secret")
        self.assertEqual(os.listdir(store), [])

    def test_a_sample_env_file_is_saved_like_any_file(self):
        d = self.folder("ask7790-env-sample")
        with open(os.path.join(d, ".env.example"), "w") as fh:
            fh.write("not a real key")
        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(read_salvage(self.e.home)[".env.example"], b"not a real key")

    def test_a_secret_name_a_remote_holds_does_not_stop_the_delete(self):
        make_fleet(self.e.home, {"credentials.json": b"not a real key"})
        d = self.folder("ask7790-held-secret")
        with open(os.path.join(d, "credentials.json"), "wb") as fh:
            fh.write(b"not a real key")
        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(read_salvage(self.e.home), {})

    def test_a_live_path_spelled_in_another_case_keeps_the_folder(self):
        d = self.folder("ask7790-case-live")
        full = os.path.join(d, "f.txt")
        with open(full, "w") as fh:
            fh.write("x")
        r = self.run_janitor(live=[full.upper()])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.isdir(d))


class LayoutsTheProofCovers(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def target(self, name):
        d = os.path.join(self.e.systmp, name)
        os.makedirs(d)
        return d

    def run_janitor(self):
        return subprocess.run(
            [sys.executable, SCRIPT, "--apply", "--rules",
             "systmp-ticket-scratch", "--json"],
            capture_output=True, text=True, env=janitor_env(self.e), timeout=120)

    def test_a_populated_submodule_with_an_uncommitted_edit_is_saved(self):
        origin = os.path.join(self.e.td.name, "suborigin")
        os.makedirs(origin)
        git_cmd("init", "-q", "-b", "main", cwd=origin)
        with open(os.path.join(origin, "tracked.txt"), "wb") as fh:
            fh.write(b"clean")
        git_cmd("add", ".", cwd=origin)
        git_cmd("commit", "-qm", "sub", cwd=origin)

        d = self.target("ask7790-submodule")
        git_cmd("init", "-q", "-b", "main", cwd=d)
        git_cmd("-c", "protocol.file.allow=always", "submodule", "add", origin, "sub", cwd=d)
        git_cmd("commit", "-qm", "add sub", cwd=d)
        with open(os.path.join(d, "sub", "tracked.txt"), "wb") as fh:
            fh.write(b"edited but not committed")

        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(read_salvage(self.e.home)["sub/tracked.txt"],
                         b"edited but not committed")

    def test_a_rebase_autostash_restores_the_uncommitted_edit(self):
        d = self.target("ask7790-autostash")
        git_cmd("init", "-q", "-b", "main", cwd=d)
        conflict = os.path.join(d, "conflict.txt")
        with open(conflict, "w") as fh:
            fh.write("base\n")
        git_cmd("add", ".", cwd=d)
        git_cmd("commit", "-qm", "base", cwd=d)
        git_cmd("checkout", "-q", "-b", "side", cwd=d)
        with open(conflict, "w") as fh:
            fh.write("side\n")
        git_cmd("commit", "-qam", "side", cwd=d)
        git_cmd("checkout", "-q", "main", cwd=d)
        with open(conflict, "w") as fh:
            fh.write("main\n")
        git_cmd("commit", "-qam", "main", cwd=d)
        with open(conflict, "w") as fh:
            fh.write("autostash only")
        rebase = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=dev@acme-corp.com",
             "rebase", "--autostash", "side"],
            cwd=d, capture_output=True, text=True,
            env=dict(os.environ, GIT_EDITOR="true"), timeout=120)
        self.assertNotEqual(rebase.returncode, 0, rebase.stderr + rebase.stdout)
        with open(os.path.join(d, ".git", "rebase-merge", "autostash")) as fh:
            sha = fh.read().strip()
        self.assertTrue(sha)

        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        restored = os.path.join(self.e.td.name, "restored-autostash")
        restore_one_tar(self.e.home, restored)
        out = subprocess.check_output(
            ["git", "-C", restored, "cat-file", "-p", "%s:conflict.txt" % sha],
            timeout=120)
        self.assertEqual(out, b"autostash only")

    def test_a_detached_commit_only_the_reflog_names_is_saved(self):
        d = self.target("ask7790-detached")
        git_cmd("init", "-q", "-b", "main", cwd=d)
        with open(os.path.join(d, "base.txt"), "w") as fh:
            fh.write("base")
        git_cmd("add", ".", cwd=d)
        git_cmd("commit", "-qm", "base", cwd=d)
        git_cmd("checkout", "-q", "--detach", cwd=d)
        with open(os.path.join(d, "detached.txt"), "w") as fh:
            fh.write("only the reflog names this commit")
        git_cmd("add", ".", cwd=d)
        git_cmd("commit", "-qm", "detached", cwd=d)
        sha = subprocess.check_output(["git", "-C", d, "rev-parse", "HEAD"],
                                      text=True).strip()
        git_cmd("checkout", "-q", "main", cwd=d)
        self.assertNotIn(sha, subprocess.check_output(
            ["git", "-C", d, "rev-list", "--all"], text=True))

        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        restored = os.path.join(self.e.td.name, "restored-detached")
        restore_one_tar(self.e.home, restored)
        out = subprocess.check_output(
            ["git", "-C", restored, "cat-file", "-t", sha], text=True, timeout=120)
        self.assertEqual(out.strip(), "commit")

    def test_a_carriage_return_in_a_file_name_is_saved(self):
        d = self.target("ask7790-carriage-return")
        name = "odd\rname.txt"
        with open(os.path.join(d, name), "wb") as fh:
            fh.write(b"carriage return")
        r = self.run_janitor()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(read_salvage(self.e.home)[name], b"carriage return")

    def test_an_unlink_failure_after_the_tar_leaves_it_readable(self):
        d = self.target("ask7790-unlink-failure")
        with open(os.path.join(d, "f.txt"), "wb") as fh:
            fh.write(b"saved before the unlink fails")
        module = _load("janitor_unlink_after_tar", SCRIPT)
        rule = [r for r in module.RULES if r.name == "systmp-ticket-scratch"][0]
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            ctx = module.Ctx("apply", [rule])
            seen, save, names = module.prove_named(ctx, d)
            with mock.patch.object(module.os, "unlink",
                                   side_effect=OSError("injected unlink failure")):
                with self.assertRaises(OSError):
                    module.save_and_delete(ctx, rule, d, seen, save, names)
        tars = sorted(glob.glob(os.path.join(
            self.e.home, ".local", "state", "kipi", "worktree-salvage", "*.tar.gz")))
        self.assertEqual(len(tars), 1)
        assert_saved_readback(self, module, tars[0], save)
        self.assertTrue(os.path.isdir(d))


class LaneCase(unittest.TestCase):
    """A scratchpad of an open session, with the switch on. Holds no test."""

    OTHER_SHORT = "%012d" % os.getpid()

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        os.makedirs(os.path.join(self.e.home, ".claude", "sessions"))
        self.pad = os.path.join(self.e.claude, "s", SHORT, "scratchpad")
        os.makedirs(self.pad)
        self.config = os.path.join(self.e.home, ".config", "kipi", "disk-janitor.json")
        self.switch(True)

    def switch(self, on):
        with open(self.config, "w") as fh:
            json.dump({"session_scratch_apply": True} if on else {}, fh)

    def lane(self, name="lane", pad=None):
        d = os.path.join(pad or self.pad, name)
        os.makedirs(d)
        return d

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)

    def repo(self, parent, name, email="t@t", files=None, commit=True):
        d = os.path.join(parent, name)
        os.makedirs(d)
        git_cmd("init", "-q", cwd=d)
        for rel, data in (files or {}).items():
            self.write(os.path.join(d, rel), data)
        if commit:
            git_cmd("add", "-A", cwd=d)
            subprocess.run(
                ["git", "-c", "user.name=t", "-c", "user.email=" + email,
                 "commit", "-qm", "c"],
                cwd=d, check=True, capture_output=True)
        return d

    def register(self, sid=SID, pid=None):
        pid = os.getpid() if pid is None else pid
        with open(os.path.join(self.e.home, ".claude", "sessions", "%d.json" % pid), "w") as fh:
            json.dump({"pid": pid, "sessionId": sid}, fh)

    def module(self, label):
        return _load("janitor_tests_made_" + label, SCRIPT)

    def run_rule(self, module, rule="scratch-released", ahead_h=4, live=None, now=None):
        env = janitor_env(self.e, ahead_h=ahead_h)
        if live is not None:
            env["JANITOR_LIVE"] = json.dumps(live)
        if now is not None:
            env["JANITOR_NOW"] = str(now)
        out = io.StringIO()
        with mock.patch.dict(os.environ, env):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = module.main(["--apply", "--rules", rule, "--json", "--floor-gb", "5"])
        return rc, out.getvalue()


class IdleLanes(LaneCase):
    """Part three: idle lanes, what is saved from them, and OpenCode output."""

    def test_an_open_sessions_idle_lane_goes_and_a_loose_file_stays(self):
        self.register()
        lane = self.lane("lane")
        payload = b"unheld result"
        self.write(os.path.join(lane, "done.txt"), payload)
        loose = os.path.join(self.pad, "loose.txt")
        self.write(loose, b"keep")
        module = self.module("open")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(lane))
        self.assertTrue(os.path.isfile(loose))
        self.assertEqual(read_salvage(self.e.home)["done.txt"], payload)

    def test_the_same_lane_at_two_hours_stays_young(self):
        lane = self.lane("young")
        self.write(os.path.join(lane, "f.txt"), b"x")
        module = self.module("young")
        rc, out = self.run_rule(module, ahead_h=2)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(lane))
        self.assertEqual(json.loads(out)["rules"]["scratch-released"], {"skip-unreleased": 1})

    def test_a_future_mtime_does_not_keep_a_lane(self):
        lane = self.lane("future")
        full = os.path.join(lane, "f.txt")
        self.write(full, b"x")
        future = time.mktime((2200, 1, 1, 0, 0, 0, 0, 0, -1))
        os.utime(full, (future, future))
        module = self.module("future")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(lane))

    def test_a_future_mtime_does_not_keep_a_released_lane(self):
        lane = self.lane("futurereleased")
        full = os.path.join(lane, "f.txt")
        self.write(full, b"x")
        future = time.mktime((2200, 1, 1, 0, 0, 0, 0, 0, -1))
        os.utime(full, (future, future))
        self.write(os.path.join(lane, ".scratch-released"), b"")
        rc, out = self.run_rule(self.module("futurereleased"), ahead_h=0.01)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(lane))

    def test_a_folder_that_is_too_young_leaves_a_line(self):
        lane = self.lane("marked")
        self.write(os.path.join(lane, ".scratch-released"), b"")
        # The marker is written after the run began, as on 2026-12-23.
        rc, out = self.run_rule(self.module("youngline"), ahead_h=-0.5)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(lane))
        lines = [json.loads(line) for line in looked_text(self.e.home).splitlines()]
        mine = [r for r in lines if r.get("path") == lane]
        self.assertEqual([r["tag"] for r in mine], ["skip-young"])
        self.assertIn("last change -0.5h before this run began", mine[0]["reason"])

    def test_a_file_a_sparse_checkout_leaves_out_does_not_matter(self):
        fleet = make_fleet(self.e.home, {"code.py": b"code", "design/big.png": b"picture"})
        lane = self.lane("sparse")
        tree = os.path.join(lane, "tree")
        git_cmd("clone", "-q", "--no-local", fleet, tree, cwd=lane)
        git_cmd("sparse-checkout", "set", "--no-cone", "/*", "!/design/", cwd=tree)
        self.assertFalse(os.path.exists(os.path.join(tree, "design", "big.png")))
        self.write(os.path.join(tree, "mine.txt"), b"mine")
        rc, out = self.run_rule(self.module("sparse"))
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(lane))
        saved = read_salvage(self.e.home)
        self.assertEqual(saved["tree/mine.txt"], b"mine")
        self.assertNotIn("tree/code.py", saved)
        self.assertNotIn("tree/design/big.png", saved)

    def test_a_lane_named_by_janitor_live_stays(self):
        lane = self.lane("live")
        inside = os.path.join(lane, "inside.txt")
        self.write(inside, b"x")
        module = self.module("live")
        rc, out = self.run_rule(module, live=[inside])
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(lane))

    def test_a_lane_in_a_running_command_line_stays(self):
        lane = self.lane("cmdline")
        self.write(os.path.join(lane, "f.txt"), b"x")
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", lane])

        def stop():
            proc.kill()
            proc.wait()
        self.addCleanup(stop)
        time.sleep(0.1)
        module = self.module("cmdline")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(lane))
        self.assertEqual(json.loads(out)["rules"]["scratch-released"],
                         {"skip-in-use": 1})
        self.assertIn("a running command names it", looked_text(self.e.home))

    # The four cases in which "a test made this repo" threw our work away (2026-12-23).
    def saved_from(self, lane, label, **kw):
        rc, out = self.run_rule(self.module(label), **kw)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(lane), log_text(self.e.home))
        return read_salvage(self.e.home)

    def test_our_repo_as_a_submodule_of_a_tests_repo_keeps_its_edit(self):
        fleet = make_fleet(self.e.home, {"code.py": b"code"})
        lane = self.lane("submodule")
        outer = self.repo(lane, "outer", files={"t.txt": b"t"})
        git_cmd("-c", "protocol.file.allow=always", "submodule", "add", "-q", fleet, "ours", cwd=outer)
        self.write(os.path.join(outer, "ours", "code.py"), b"uncommitted fix")
        saved = self.saved_from(lane, "submodule")
        self.assertEqual(saved["outer/ours/code.py"], b"uncommitted fix")

    def test_files_never_committed_in_a_tests_repo_are_saved(self):
        make_fleet(self.e.home, {"base.txt": b"base"})
        lane = self.lane("report")
        repo = self.repo(lane, "repo", files={"fixture.txt": b"fixture"})
        self.write(os.path.join(repo, "findings.md"), b"what the lane found")
        saved = self.saved_from(lane, "report")
        self.assertEqual(saved["repo/findings.md"], b"what the lane found")
        self.assertEqual(saved["repo/fixture.txt"], b"fixture")

    def test_a_clone_of_a_fleet_repo_git_cannot_read_is_saved(self):
        fleet = make_fleet(self.e.home, {"ours.py": b"ours"})
        lane = self.lane("unread")
        git_cmd("clone", "-q", "--no-local", fleet, os.path.join(lane, "c"), cwd=lane)
        self.write(os.path.join(lane, "c", "ours.py"), b"uncommitted edit")
        real = subprocess.run

        def times_out(cmd, *args, **kwargs):
            if "rev-list" in cmd:
                raise subprocess.TimeoutExpired(cmd, 120)
            return real(cmd, *args, **kwargs)
        with mock.patch.object(subprocess, "run", times_out):
            saved = self.saved_from(lane, "unread")
        self.assertEqual(saved["c/ours.py"], b"uncommitted edit")

    def test_an_agents_repo_is_saved_when_no_git_address_can_be_read(self):
        make_fleet(self.e.home, {"base.txt": b"base"})
        lane = self.lane("noaddress")
        self.repo(lane, "r", email="ci@kipi.invalid", files={"w.txt": b"agent work"})
        with mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.path.join(self.e.home, "none")):
            saved = self.saved_from(lane, "noaddress")
        self.assertEqual(saved["r/w.txt"], b"agent work")

    def test_a_file_written_before_the_proof_keeps_the_folder(self):
        # By its idle hours, then by its marker. The file is part of what is proven, so
        # only a second look at the clock or the marker can see it.
        for marked in (False, True):
            with self.subTest(marked=marked):
                lane = self.lane("again%d" % marked)
                self.write(os.path.join(lane, "old.txt"), b"old")
                if marked:
                    self.write(os.path.join(lane, ".scratch-released"), b"")
                module = self.module("again")
                real = module.prove_named

                def write_then_prove(ctx, top, **kw):
                    self.write(os.path.join(lane, "new.txt"), b"new")
                    return real(ctx, top, **kw)
                with mock.patch.object(module, "prove_named", write_then_prove):
                    rc, out = self.run_rule(module, ahead_h=0.01 if marked else 4)
                self.assertEqual(rc, 0, out)
                self.assertTrue(os.path.exists(os.path.join(lane, "new.txt")))
                self.assertEqual(read_salvage(self.e.home), {})
                self.assertEqual(json.loads(out)["rules"]["scratch-released"]["skip-changed"], 1)
                shutil.rmtree(lane)

    def test_a_file_written_while_the_save_is_made_keeps_the_folder(self):
        lane = self.lane("late")
        self.write(os.path.join(lane, "old.txt"), b"old")
        module = self.module("late")
        real = module.check_unchanged

        def check_then_write(*args, **kw):
            real(*args, **kw)
            self.write(os.path.join(lane, "new.txt"), b"new")
        with mock.patch.object(module, "check_unchanged", check_then_write):
            rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(os.path.join(lane, "old.txt")))
        self.assertTrue(os.path.exists(os.path.join(lane, "new.txt")))

    def test_a_command_that_names_the_lane_from_the_folder_above_keeps_it(self):
        for name, args, where, stays in (
                ("srv", ["srv/w.py"], self.pad, True),
                ("up", ["scratchpad/up/w.py"], os.path.dirname(self.pad), True),
                ("site", ["-d", "site"], self.pad, True),
                ("tree", ["-C", "tree"], self.pad, True),
                ("diropt", ["--directory=diropt"], self.pad, True),
                # The command list is the whole machine's: this name must be in no other command.
                ("zq7790k", ["other/zq7790k/w.py", "zq7790k.py", "zq7790k-old"], self.pad, False)):
            with self.subTest(name=name):
                lane = self.lane(name)
                self.write(os.path.join(lane, "f.txt"), b"x")
                proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"] + args)
                try:
                    time.sleep(0.1)
                    rc, out = self.run_rule(self.module("relative"), live=[where])
                finally:
                    proc.kill()
                    proc.wait()
                self.assertEqual(rc, 0, out)
                self.assertEqual(os.path.isdir(lane), stays, log_text(self.e.home))
                shutil.rmtree(lane, ignore_errors=True)

    def test_pytest_run_files_are_not_saved_but_a_secret_outside_is_kept(self):
        make_fleet(self.e.home, {"base.txt": b"base"})
        pytest_lane = self.lane("pytestlane")
        run = os.path.join(pytest_lane, "pytest-of-x", "pytest-3")
        os.makedirs(run)
        self.write(os.path.join(run, ".env"), b"secret in a test")
        self.write(os.path.join(run, "unheld.txt"), b"test output")
        secret_lane = self.lane("secretlane")
        self.write(os.path.join(secret_lane, ".env"), b"real secret")
        module = self.module("pytest")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(pytest_lane))
        self.assertTrue(os.path.isdir(secret_lane))
        self.assertEqual(read_salvage(self.e.home), {})
        self.assertIn("skip-secret", looked_text(self.e.home))

    def test_what_is_shut_is_opened_saved_and_does_not_void_the_marker(self):
        for ahead_h in (0.01, 4):       # by its marker, then by its idle hours
            with self.subTest(ahead_h=ahead_h):
                lane = self.lane("shut%s" % ahead_h)
                locked = os.path.join(lane, "deep", "locked")
                self.write(os.path.join(locked, "inside.txt"), b"inside")
                self.write(os.path.join(lane, "f.txt"), b"1")
                self.write(os.path.join(lane, ".scratch-released"), b"")
                os.chmod(os.path.join(lane, "f.txt"), 0)
                os.chmod(locked, 0)
                os.utime(os.path.join(lane, ".scratch-released"))       # the owner's last act
                self.addCleanup(lambda p=locked: os.path.exists(p) and os.chmod(p, 0o700))
                rc, out = self.run_rule(self.module("shut"), ahead_h=ahead_h)
                self.assertEqual(rc, 0, out)
                self.assertFalse(os.path.exists(lane), log_text(self.e.home))
                saved = read_salvage(self.e.home)
                self.assertEqual((saved["f.txt"], saved["deep/locked/inside.txt"]), (b"1", b"inside"))

    def test_a_keep_marker_on_the_scratchpad_keeps_the_lanes_in_it(self):
        day = time.strftime("%Y-%m-%d", time.localtime(time.time() + 2 * 86400)).encode()
        idle, done = self.lane("idle"), self.lane("done")
        self.write(os.path.join(idle, "f.txt"), b"x")
        self.write(os.path.join(done, ".scratch-released"), b"")
        marker = os.path.join(self.pad, ".scratch-keep-until")
        self.write(marker, day + b"\n")
        rc, out = self.run_rule(self.module("padkeep"))
        self.assertEqual(rc, 0, out)
        self.assertEqual([os.path.isdir(idle), os.path.isdir(done)], [True, True], log_text(self.e.home))
        self.assertEqual(json.loads(out)["rules"]["scratch-released"], {"skip-kept-until": 2})
        os.unlink(marker)
        self.assertEqual(self.run_rule(self.module("padkeep"))[0], 0)
        self.assertEqual([os.path.isdir(idle), os.path.isdir(done)], [False, False], log_text(self.e.home))

    def test_a_keep_marker_inside_a_shut_lane_or_over_an_orphan_holds(self):
        tomorrow = time.strftime("%Y-%m-%d", time.localtime(time.time() + 2 * 86400)).encode()
        lane = self.lane("held")
        tree = os.path.join(lane, "tree")
        self.write(os.path.join(tree, ".git"), b"gitdir: /nowhere/.git/worktrees/tree\n")
        self.write(os.path.join(lane, ".scratch-keep-until"), tomorrow + b"\n")
        module = self.module("orphankeep")
        with mock.patch.dict(os.environ, janitor_env(self.e)):
            ctx = module.Ctx("apply", module.RULES)
            self.assertEqual(module.orphan_archived_gate(ctx, tree)[0], "skip-kept-until")
            self.assertEqual(module.orphan_archived_gate(ctx, lane)[0], "skip-kept-until")

    def test_a_save_leaves_the_hard_floor(self):
        module = self.module("room")
        ctx = SimpleNamespace()
        seen = {"f": SimpleNamespace(st_size=1024 * 1024, st_mode=stat.S_IFREG | 0o644)}
        save = {"f": b"cid"}
        for free, tag in ((5.0, None), (4.0, None), (2.0, "skip-no-room")):
            with self.subTest(free=free):
                with mock.patch.object(module, "free_gb", return_value=free):
                    if tag is None:
                        module.check_save_pays(ctx, self.e.td.name, seen, save, 1 << 30)
                    else:
                        with self.assertRaises(module.Kept) as caught:
                            module.check_save_pays(ctx, self.e.td.name, seen, save, 1 << 30)
                        self.assertEqual(caught.exception.tag, tag)

    def test_a_save_is_measured_compressed_when_raw_is_over_half(self):
        lane = self.lane("zeros")
        payload = b"\0" * (3 * 1024 * 1024)
        self.write(os.path.join(lane, "zeros.bin"), payload)
        module = self.module("zeros")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(lane))
        self.assertEqual(read_salvage(self.e.home)["zeros.bin"], payload)

    def test_keep_marker_dates_and_the_ended_session_rule(self):
        now = time.time() + 4 * 3600
        tomorrow = time.strftime("%Y-%m-%d", time.localtime(now + 86400))
        yesterday = time.strftime("%Y-%m-%d", time.localtime(now - 86400))
        for name, marker in (("tomorrow", tomorrow), ("yesterday", yesterday), ("soon", "soon")):
            lane = self.lane(name)
            self.write(os.path.join(lane, "f.txt"), b"x")
            self.write(os.path.join(lane, ".scratch-keep-until"), (marker + "\n").encode())
        module = self.module("marker")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(os.path.join(self.pad, "tomorrow")))
        self.assertFalse(os.path.exists(os.path.join(self.pad, "yesterday")))
        self.assertTrue(os.path.isdir(os.path.join(self.pad, "soon")))
        self.assertIn("is not a YYYY-MM-DD date", looked_text(self.e.home))

        other_pad = os.path.join(self.e.claude, "s", self.OTHER_SHORT, "scratchpad")
        marked = self.lane("marked", pad=other_pad)
        self.write(os.path.join(marked, "f.txt"), b"x")
        self.write(os.path.join(marked, ".scratch-keep-until"), (tomorrow + "\n").encode())
        plain = self.lane("plain", pad=other_pad)
        self.write(os.path.join(plain, "f.txt"), b"x")
        rc, out = self.run_rule(module, rule="claude-session-scratch", ahead_h=12)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(marked))
        self.assertEqual(json.loads(out)["rules"]["claude-session-scratch"], {"skip-kept-until": 2})

    def test_without_the_apply_switch_the_lane_is_only_reported(self):
        self.switch(False)
        lane = self.lane("report")
        self.write(os.path.join(lane, "f.txt"), b"x")
        module = self.module("switch")
        rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(lane))
        self.assertEqual(json.loads(out)["rules"]["scratch-released"], {"skip-switch-off": 1})

    def test_the_opencode_events_go_before_the_folder_rules(self):
        module, order = self.module("order"), []
        with mock.patch.object(module, "opencode_trim", lambda ctx, names: order.append("events") or ""), \
                mock.patch.object(module, "run_rule", lambda ctx, rule: order.append("rule")), \
                mock.patch.dict(os.environ, janitor_env(self.e)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(["--dry"]), 0)
        self.assertEqual(order.index("events"), 0)
        self.assertIn("rule", order)

    def test_opencode_tool_output_ages_and_size(self):
        root = os.path.join(self.e.home, ".local", "share", "opencode", "tool-output")
        os.makedirs(root)
        now = time.time() + 4 * 3600

        def tool(name, hours, size=None):
            path = os.path.join(root, name)
            if size is None:
                self.write(path, b"x")
            else:
                self.write(path, b"")
                os.truncate(path, size)
            stamp = now - hours * 3600
            os.utime(path, (stamp, stamp))
            return path

        old = tool("tool_old", 7)
        young = tool("tool_young", 2)
        big = tool("tool_big", 2, size=101 * 1024 * 1024)
        half = tool("tool_half", 0.5, size=101 * 1024 * 1024)
        live = tool("tool_live", 7)
        notes = os.path.join(root, "notes.txt")
        self.write(notes, b"notes")
        module = self.module("tooloutput")
        rc, out = self.run_rule(module, rule="opencode-tool-output", now=now, live=[live])
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(young))
        self.assertFalse(os.path.exists(big))
        self.assertTrue(os.path.exists(half))
        self.assertTrue(os.path.exists(live))
        self.assertTrue(os.path.exists(notes))
        self.assertEqual(json.loads(out)["rules"]["opencode-tool-output"]["delete"], 2)


class PartsBesideASecret(LaneCase):
    """One .env in a test box kept 2.5 GB, eight such folders 4 GB (2026-12-23). The secret
    file and the folders above it stay, the folders beside it go one at a time."""

    STAY = ["box/home/.env", "box/loose.txt", "top.txt"]

    def lane_with_secret(self, top):
        for rel, data in (("top.txt", b"loose"), ("big/f.txt", b"beside it"),
                          ("box/loose.txt", b"loose too"), ("box/out/r.txt", b"deeper"),
                          ("box/home/.env", b"not a real secret")):
            self.write(os.path.join(top, rel), data)
        return top

    def left(self, top):
        return sorted(os.path.relpath(os.path.join(r, n), top)
                      for r, _, names in os.walk(top) for n in names)

    def test_the_folders_beside_a_secret_go_and_are_saved(self):
        lane = self.lane_with_secret(self.lane("withsecret"))
        env = os.path.join(lane, "box", "home", ".env")
        before = os.lstat(env)
        rc, out = self.run_rule(self.module("parts"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(lane), self.STAY, log_text(self.e.home))
        self.assertFalse(os.path.exists(os.path.join(lane, "big")))
        after = os.lstat(env)
        self.assertEqual((before.st_ino, before.st_mtime_ns, before.st_ctime_ns, before.st_mode),
                         (after.st_ino, after.st_mtime_ns, after.st_ctime_ns, after.st_mode))
        saved = read_salvage(self.e.home)
        self.assertEqual((saved["f.txt"], saved["r.txt"]), (b"beside it", b"deeper"))
        self.assertNotIn(b"not a real secret", saved.values())
        # The next run finds only what stays, and takes nothing more.
        rc, out = self.run_rule(self.module("parts"), ahead_h=9)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(lane), self.STAY)

    def test_a_command_that_starts_in_the_folder_above_keeps_the_parts(self):
        lane = self.lane_with_secret(self.lane("busyabove"))
        module = self.module("above")
        looks = []

        def liveness(ctx):
            looks.append(1)
            return set(), "" if len(looks) == 1 else "python3 %s/run.py" % lane
        with mock.patch.object(module.Ctx, "session_liveness", liveness):
            rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertGreater(len(looks), 1)
        self.assertEqual(len(self.left(lane)), 5, log_text(self.e.home))

    def test_work_in_the_folder_above_during_the_run_keeps_what_is_left(self):
        """A review saw 10 of 10 parts go from under a process that wrote beside them."""
        for when in ("before the first part", "after the first part"):
            with self.subTest(when=when):
                lane = self.lane("work" + when.split()[0])
                for rel in (".env", "a/f.txt", "b/f.txt", "c/f.txt"):
                    self.write(os.path.join(lane, rel), b"x")
                module = self.module("during")
                name = "take_parts" if when.startswith("before") else "delete_proven"
                real = getattr(module, name)

                def then_work(*args):
                    if name == "take_parts":
                        self.write(os.path.join(lane, "notes.txt"), b"at work")
                        return real(*args)
                    out = real(*args)
                    self.write(os.path.join(lane, "notes.txt"), b"at work")
                    return out
                with mock.patch.object(module, name, then_work):
                    rc, out = self.run_rule(module)
                self.assertEqual(rc, 0, out)
                left = [n for n in "abc" if os.path.isdir(os.path.join(lane, n))]
                self.assertEqual(left, ["a", "b", "c"] if name == "take_parts" else ["b", "c"],
                                 log_text(self.e.home))
                self.assertIn("notes.txt was written during this run", looked_text(self.e.home))

    def test_our_own_delete_of_a_linked_twin_is_not_work(self):
        lane = self.lane("twins")
        for rel in (".env", "a/f.txt", "b/g.txt"):
            self.write(os.path.join(lane, rel), b"x")
        os.link(os.path.join(lane, "a", "f.txt"), os.path.join(lane, "c.txt"))
        os.makedirs(os.path.join(lane, "z"))
        os.link(os.path.join(lane, "a", "f.txt"), os.path.join(lane, "z", "f.txt"))
        rc, out = self.run_rule(self.module("twins"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(lane), [".env", "c.txt"], log_text(self.e.home))

    def lane_with_a_link_to_a_part(self, slug):
        """A uv cache: wheels-v6 holds absolute links to folders in archive-v0."""
        lane = self.lane(slug)
        for rel in (".env", "a/pkg/f.txt", "b/g.txt", "c/h.txt"):
            self.write(os.path.join(lane, rel), b"x")
        os.symlink(os.path.join(lane, "a", "pkg"), os.path.join(lane, "b", "link"))
        return lane

    def test_a_link_whose_target_this_run_took_is_not_work(self):
        """1.3 GB stayed for it (2026-12-23): a link to a folder counts as a file for os.walk
        from the moment its target is gone, so it looked new."""
        lane = self.lane_with_a_link_to_a_part("links")
        rc, out = self.run_rule(self.module("links"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(lane), [".env"], log_text(self.e.home))
        self.assertEqual([n for n in "abc" if os.path.lexists(os.path.join(lane, n))], [])

    def test_a_link_the_owner_points_elsewhere_during_the_run_is_work(self):
        lane = self.lane_with_a_link_to_a_part("relink")
        module = self.module("relink")
        real, link = module.delete_proven, os.path.join(lane, "b", "link")

        def then_relink(*args, **kwargs):
            done = real(*args, **kwargs)
            if os.path.lexists(link):
                os.unlink(link)
                os.symlink(os.path.join(lane, "c"), link)
            return done
        with mock.patch.object(module, "delete_proven", then_relink):
            rc, out = self.run_rule(module)
        self.assertEqual(rc, 0, out)
        self.assertEqual([n for n in "abc" if os.path.isdir(os.path.join(lane, n))], ["b", "c"],
                         log_text(self.e.home))
        self.assertIn("b/link was written during this run", looked_text(self.e.home))

    def test_every_part_of_a_ticket_folder_goes_in_one_run(self):
        """A delete renews the ctime of the folder above. The clock stands one second past
        the rule's day, so that new ctime reads as "put here just now"."""
        top = self.lane_with_secret(os.path.join(self.e.systmp, "ask7790-parts"))
        self.write(os.path.join(top, "more", "m.txt"), b"third")
        made = time.time()
        time.sleep(2)
        rc, out = self.run_rule(self.module("ticket"), rule="systmp-ticket-scratch",
                                now=made + 86400 + 1)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(top), self.STAY, log_text(self.e.home))

    def test_an_ended_sessions_folder_keeps_only_its_secret(self):
        pad = os.path.join(self.e.claude, "s", self.OTHER_SHORT, "scratchpad")
        self.lane_with_secret(pad)
        rc, out = self.run_rule(self.module("ended"), rule="claude-session-scratch", ahead_h=12)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(pad), self.STAY, log_text(self.e.home))

    def test_a_rule_that_proves_only_git_takes_no_parts(self):
        """Its plain folders go without a proof, so a part would take a secret along."""
        top = self.lane_with_secret(os.path.join(self.e.T, "tmpabcdefgh"))
        self.repo(top, "repo", files={"a.txt": b"a"})
        before = self.left(top)
        rc, out = self.run_rule(self.module("ifgit"), rule="tmp-mkdtemp", ahead_h=72)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.left(top), before)
        self.assertIn("skip-secret", looked_text(self.e.home))


class NamesOutside(LaneCase):
    """Two packs in an idle folder were hard links to a main repo's packs. Git there renewed
    their dates every few minutes and 0.75 GB stayed for days (2026-12-23)."""

    def linked(self, name, other):
        """A lane with a file that has a second name at `other`."""
        lane = self.lane(name)
        self.write(os.path.join(lane, "own.txt"), b"x")
        self.write(os.path.join(lane, "p.pack"), b"pack")
        os.makedirs(os.path.dirname(other), exist_ok=True)
        os.link(os.path.join(lane, "p.pack"), other)
        return lane

    def renew(self, path):
        start = time.time()
        time.sleep(2)
        os.utime(path)
        return start

    def test_work_in_another_folder_does_not_keep_an_idle_lane(self):
        outside = os.path.join(self.e.home, "elsewhere", "p.pack")
        for name, other, goes in (("out", outside, True),
                                  ("in", os.path.join(self.pad, "in", "sub", "q.pack"), False)):
            with self.subTest(name=name):
                lane = self.linked(name, other)
                start = self.renew(other)
                rc, out = self.run_rule(self.module("names"), now=start + 3 * 3600 + 1)
                self.assertEqual(rc, 0, out)
                self.assertEqual(not os.path.exists(lane), goes, log_text(self.e.home))
        with open(outside, "rb") as fh:
            self.assertEqual(fh.read(), b"pack")

    def test_work_in_another_folder_does_not_void_the_marker(self):
        for name, other, goes in (
                ("mout", os.path.join(self.e.home, "elsewhere", "m.pack"), True),
                ("min", os.path.join(self.pad, "min", "sub", "q.pack"), False)):
            with self.subTest(name=name):
                lane = self.linked(name, other)
                self.write(os.path.join(lane, ".scratch-released"), b"")
                self.renew(other)
                rc, out = self.run_rule(self.module("marker"), ahead_h=1)
                self.assertEqual(rc, 0, out)
                self.assertEqual(not os.path.exists(lane), goes, log_text(self.e.home))

    def test_a_file_with_a_name_outside_counts_as_nothing_freed(self):
        module = self.module("freed")
        lane = self.lane("freed")
        self.write(os.path.join(lane, "own"), b"o" * 100000)
        own = module.tree_bytes(lane)
        self.assertGreaterEqual(own, 100000)
        self.write(os.path.join(self.pad, "beside"), b"b" * 300000)
        os.link(os.path.join(self.pad, "beside"), os.path.join(lane, "b"))
        self.assertEqual(module.tree_bytes(lane), own)
        self.write(os.path.join(lane, "twice"), b"t" * 100000)
        once = module.tree_bytes(lane)
        os.link(os.path.join(lane, "twice"), os.path.join(lane, "twice2"))
        self.assertEqual(module.tree_bytes(lane), once)


if __name__ == "__main__":
    unittest.main()

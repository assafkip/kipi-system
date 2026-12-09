#!/usr/bin/env python3
"""auto-commit.py commits nothing and publishes nothing while a merge is paused.

2026-09-29, cole-gtm: a founder-directed `git merge origin/master` stopped on 5
conflicts. The Stop-hook autosave fired at the end of that turn, staged every
file -- conflict markers included -- and committed them as 9e563be "session
autosave (231 files)", which also swept in files the founder had asked to leave
alone. git sees a paused merge as "all changes staged", so nothing in the hook
noticed. With notes-publish (ASK-2190) called from the same hook, a paused merge
would also push conflict-marked notes to origin's kipi/notes.

Pinned here: with MERGE_HEAD present the hook exits 0, prints one STDOUT line
(the channel the fleet wiring keeps), makes no commit, leaves the merge paused,
and skips the notes publish. Throwaway repos only.
"""
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "auto-commit.py")


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)


def run_hook(repo, env_extra=None):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=repo, **(env_extra or {}))
    return subprocess.run([sys.executable, HOOK], cwd=repo, env=env,
                          capture_output=True, text=True, check=False)


class PausedMerge(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="auto-commit-midmerge-")
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@t.t")
        git(self.repo, "config", "user.name", "test")
        git(self.repo, "config", "commit.gpgsign", "false")
        os.makedirs(os.path.join(self.repo, "q-system", "memory"))
        self.handoff = os.path.join(self.repo, "q-system", "memory", "last-handoff.md")
        self._write("base\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        git(self.repo, "checkout", "-q", "-b", "side")
        self._write("side\n")
        git(self.repo, "commit", "-q", "-am", "side")
        git(self.repo, "checkout", "-q", "main")
        self._write("main\n")
        git(self.repo, "commit", "-q", "-am", "main")
        merge = git(self.repo, "merge", "side")
        self.assertNotEqual(merge.returncode, 0, "fixture must stop on a conflict")

    def _write(self, text):
        with open(self.handoff, "w") as fh:
            fh.write(text)

    def _head(self):
        return git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def test_a_paused_merge_is_never_committed(self):
        before = self._head()
        r = run_hook(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._head(), before, "the hook committed during a paused merge")
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".git", "MERGE_HEAD")),
                        "the merge is no longer paused")
        self.assertIn("merge in progress", r.stdout)

    def test_a_paused_merge_publishes_no_notes(self):
        r = run_hook(self.repo)
        self.assertNotIn("notes-publish", r.stdout + r.stderr)
        self.assertIn("notes not published", r.stdout)

    def test_a_paused_merge_still_preserves_the_turn_in_a_recovery_ref(self):
        """ASK-4361: the early return dropped the whole turn when the session died
        mid-merge. The turn is now captured with plumbing on a throwaway index, so
        the merge's HEAD, index, MERGE_HEAD and working tree are untouched."""
        note = os.path.join(self.repo, "q-system", "memory", "turn-note.md")
        with open(note, "w") as fh:
            fh.write("this turn's work\n")
        head = self._head()
        status = git(self.repo, "status", "--porcelain").stdout
        index = git(self.repo, "ls-files", "-s").stdout
        r = run_hook(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        refs = git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)",
                   "refs/kipi/recovery/paused-merge/").stdout.split("\n")
        refs = [x for x in refs if x]
        self.assertEqual(len(refs), 1, "no recovery ref was written")
        snap = refs[0].split()[1]
        self.assertIn("turn-note.md", git(self.repo, "ls-tree", "-r", "--name-only", snap).stdout)
        # No parent: a snapshot parented on HEAD makes `--contains HEAD` name the
        # worktree as referenced and flips disk_janitor's keep-gate (review round 2).
        self.assertNotEqual(git(self.repo, "rev-parse", "--verify", snap + "^").returncode, 0)
        self.assertEqual(git(self.repo, "for-each-ref", "--contains", head,
                             "refs/kipi/").stdout.strip(), "")
        self.assertEqual(self._head(), head, "HEAD moved")
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".git", "MERGE_HEAD")))
        self.assertEqual(git(self.repo, "status", "--porcelain").stdout, status)
        self.assertEqual(git(self.repo, "ls-files", "-s").stdout, index, "the real index changed")
        self.assertIn("saved on refs/kipi/recovery/paused-merge/", r.stdout)
        self.assertNotIn("could not be written", r.stdout)

    def test_snapshots_are_kept_per_turn_and_pruned_to_five(self):
        """Review round 1 major: a later turn must not replace an earlier snapshot."""
        for i in range(7):
            with open(os.path.join(self.repo, "q-system", "memory", "t%d.md" % i), "w") as fh:
                fh.write("turn %d\n" % i)
            run_hook(self.repo, env_extra={"TZ": "UTC"})  # no sleep: same-second turns must not collide
        refs = [x for x in git(self.repo, "for-each-ref", "--format=%(refname)",
                               "refs/kipi/recovery/paused-merge/").stdout.split("\n") if x]
        self.assertEqual(len(refs), 5)
        newest = sorted(refs)[-1]
        self.assertIn("t6.md", git(self.repo, "ls-tree", "-r", "--name-only", newest).stdout)

    def test_no_op_turns_reuse_the_snapshot_and_cannot_evict_the_work(self):
        """Review round 2 major: the ring is keyed to content, not turn ends."""
        note = os.path.join(self.repo, "q-system", "memory", "turn-note.md")
        with open(note, "w") as fh:
            fh.write("the work\n")
        run_hook(self.repo, env_extra={"TZ": "UTC"})
        first = git(self.repo, "for-each-ref", "--format=%(refname)",
                    "refs/kipi/recovery/paused-merge/").stdout.split()
        os.remove(note)
        for _ in range(7):
            run_hook(self.repo, env_extra={"TZ": "UTC"})
        refs = git(self.repo, "for-each-ref", "--format=%(refname)",
                   "refs/kipi/recovery/paused-merge/").stdout.split()
        self.assertIn(first[0], refs, "no-op turns evicted the snapshot holding the work")
        self.assertIn("turn-note.md", git(self.repo, "ls-tree", "-r", "--name-only", first[0]).stdout)

    def test_a_failed_snapshot_names_its_cause(self):
        """Review round 2 minor: git's stderr was discarded."""
        bad = os.path.join(self.repo, "q-system", "memory", "locked.md")
        with open(bad, "w") as fh:
            fh.write("x\n")
        os.chmod(bad, 0)
        try:
            r = run_hook(self.repo)
        finally:
            os.chmod(bad, 0o600)
        self.assertIn("could not be written (git add failed:", r.stdout)
        self.assertIn("locked.md", r.stdout)

    def test_the_commit_tree_argv_has_no_dash_p_literal(self):
        """Review round 2 minor: test-subscription-only.sh reads a literal "-p" in an
        argv as `claude -p`; the snapshot has no parent, so none may come back."""
        src = open(HOOK).read()
        body = src.split("def preserve_paused_turn", 1)[1].split("\ndef main", 1)[0]
        code = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn('"-p"', code)

    def test_snapshots_older_than_30_days_are_pruned_even_from_other_worktrees(self):
        head = self._head()
        old = "refs/kipi/recovery/paused-merge/deadworktree/20200101T000000Z000000000"
        git(self.repo, "update-ref", old, head)
        run_hook(self.repo)
        self.assertNotEqual(git(self.repo, "rev-parse", "--verify", old).returncode, 0,
                            "a 2020 snapshot of a vanished worktree is still there")

    def test_the_printed_recovery_command_leaves_the_merge_index_alone(self):
        r = run_hook(self.repo)
        self.assertIn("git restore --source=refs/kipi/recovery/paused-merge/", r.stdout)
        self.assertIn("--worktree", r.stdout)

    def test_a_cloud_session_writes_no_recovery_ref(self):
        run_hook(self.repo, env_extra={"CLAUDE_CODE_REMOTE": "true"})
        refs = git(self.repo, "for-each-ref", "refs/kipi/recovery/").stdout.strip()
        self.assertEqual(refs, "")

    def test_control_without_a_merge_no_recovery_ref(self):
        git(self.repo, "merge", "--abort")
        self._write("edited\n")
        run_hook(self.repo)
        self.assertEqual(git(self.repo, "for-each-ref", "refs/kipi/recovery/").stdout.strip(), "")

    def test_control_without_a_merge_the_hook_still_commits(self):
        git(self.repo, "merge", "--abort")
        self._write("edited\n")
        before = self._head()
        run_hook(self.repo)
        self.assertNotEqual(self._head(), before, "control: a normal edit must still be committed")


if __name__ == "__main__":
    unittest.main()

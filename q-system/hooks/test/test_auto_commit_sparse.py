#!/usr/bin/env python3
"""A sparse checkout's hidden files are not deletions for the auto-committer.

THE SCAR: a repository's sparse-checkout setting hides a tracked folder from the
working tree. A routine update rebuilds the index with `git read-tree HEAD`,
which drops the skip-worktree bits that made the missing files invisible to git.
The next unattended auto-commit sees every hidden file as deleted and commits the
deletion. One such run removed 1,820 tracked files.

The fixture reproduces that exact shape: sparse-hide a tracked folder, rebuild the
index without the sparse bits, then run the real Stop hook. The hook must keep
the files in HEAD. It must still commit real edits, and a real deletion outside a
sparse checkout keeps the existing behaviour. Throwaway repos only.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "auto-commit.py"
REPO = Path(__file__).resolve().parents[3]
LESSON_ID = "a-sparse-checkout-can-hide-tracked-files-from-an-unattended-commit"
LESSON = REPO / "q-system" / "lessons" / f"{LESSON_ID}.md"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=False)


def run_hook(repo, cache):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo),
               KIPI_CACHE_HOME=str(cache))
    return subprocess.run([sys.executable, str(HOOK)], cwd=repo, env=env,
                          capture_output=True, text=True, check=False, timeout=120)


class SparseCheckout(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="auto-commit-sparse-")
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.cache = base / "cache"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@t.t")
        git(self.repo, "config", "user.name", "test")
        git(self.repo, "config", "commit.gpgsign", "false")

    def _write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def _seed(self):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "seed")

    def _head(self):
        return git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def _tracked(self, pathspec):
        out = git(self.repo, "ls-files", pathspec).stdout.strip()
        return out.splitlines() if out else []

    def test_a_rebuilt_index_does_not_delete_sparse_hidden_files(self):
        for i in range(1820):
            self._write(f".claude/rules/r{i}.md", f"rule {i}\nsecond line\n")
        self._seed()
        result = git(self.repo, "sparse-checkout", "set", "--no-cone",
                     "/*", "!/.claude/rules/")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.repo / ".claude/rules/r0.md").exists())

        # A routine update rebuilding the index this way loses the skip-worktree
        # bits. Without them the hidden folder reads as 1,820 deletions.
        self.assertEqual(git(self.repo, "read-tree", "HEAD").returncode, 0)
        status = git(self.repo, "status", "--porcelain").stdout.splitlines()
        self.assertEqual(len(status), 1820, "the fixture did not lose the sparse bits")

        before = self._head()
        hook = run_hook(self.repo, self.cache)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertIn("sparse checkout", hook.stdout)
        self.assertEqual(self._head(), before, "the hook committed hidden files as deleted")
        self.assertEqual(len(self._tracked(".claude/rules")), 1820)

    def test_a_real_edit_still_commits_beside_a_held_sparse_deletion(self):
        self._write(".claude/rules/hidden.md", "hidden\n")
        self._write("q-system/memory/last-handoff.md", "v1\n")
        self._seed()
        git(self.repo, "sparse-checkout", "set", "--no-cone", "/*", "!/.claude/rules/")
        git(self.repo, "read-tree", "HEAD")
        self._write("q-system/memory/last-handoff.md", "v2\n")

        before = self._head()
        hook = run_hook(self.repo, self.cache)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertNotEqual(self._head(), before, "the visible edit was not committed")
        self.assertEqual(
            git(self.repo, "show", "HEAD:q-system/memory/last-handoff.md").stdout,
            "v2\n",
        )
        self.assertEqual(
            git(self.repo, "show", "HEAD:.claude/rules/hidden.md").stdout,
            "hidden\n",
            "the sparse-hidden file was deleted by the same run",
        )

    def test_a_file_the_sparse_rules_keep_on_disk_is_a_real_deletion(self):
        """PR #1625 review round 1: every absent path was excused, so a guarded file deleted
        for real lost its ASK-1515 refusal and the run said it was not a deletion."""
        self._write(".claude/rules/hidden.md", "hidden\n")
        self._write("q-system/canonical/decisions.md", "line\n" * 60)
        self._seed()
        git(self.repo, "sparse-checkout", "set", "--no-cone", "/*", "!/.claude/rules/")
        self.assertEqual(git(self.repo, "read-tree", "HEAD").returncode, 0)
        (self.repo / "q-system/canonical/decisions.md").unlink()

        before = self._head()
        hook = run_hook(self.repo, self.cache)
        self.assertIn("sparse checkout hides 1 tracked path(s)", hook.stdout)
        self.assertIn("decisions.md: lost 60 of 60 lines", hook.stdout + hook.stderr)
        self.assertEqual(self._head(), before)

    def test_a_real_deletion_outside_a_sparse_checkout_still_commits(self):
        self._write("q-system/memory/last-handoff.md", "v1\n")
        self._seed()
        (self.repo / "q-system/memory/last-handoff.md").unlink()

        before = self._head()
        hook = run_hook(self.repo, self.cache)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertNotEqual(self._head(), before, "the real deletion was not committed")
        self.assertEqual(self._tracked("q-system/memory/last-handoff.md"), [])

    def test_a_stale_sparse_flag_without_a_pattern_file_does_not_hold_deletions(self):
        self._write("q-system/memory/last-handoff.md", "v1\n")
        self._seed()
        git(self.repo, "config", "core.sparseCheckout", "true")
        (self.repo / "q-system/memory/last-handoff.md").unlink()

        before = self._head()
        hook = run_hook(self.repo, self.cache)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertNotEqual(self._head(), before,
                            "a stale flag with no pattern file held a real deletion")
        self.assertEqual(self._tracked("q-system/memory/last-handoff.md"), [])

    def test_a_pattern_file_with_sparse_disabled_does_not_hold_deletions(self):
        self._write("q-system/memory/last-handoff.md", "v1\n")
        self._seed()
        info = self.repo / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "sparse-checkout").write_text("/*\n")
        git(self.repo, "config", "core.sparseCheckout", "false")
        (self.repo / "q-system/memory/last-handoff.md").unlink()

        before = self._head()
        hook = run_hook(self.repo, self.cache)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertNotEqual(self._head(), before,
                            "a leftover pattern file held a deletion while sparse was off")
        self.assertEqual(self._tracked("q-system/memory/last-handoff.md"), [])

    def test_the_lesson_is_held_by_this_check(self):
        text = LESSON.read_text()
        rel = Path(__file__).resolve().relative_to(REPO).as_posix()
        self.assertIn(LESSON_ID, text)
        self.assertIn(f"held_by: {rel}", text)


if __name__ == "__main__":
    unittest.main()

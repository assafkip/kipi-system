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
(on the foreground path; under the production --detach wiring that line lands in
<git-dir>/kipi-auto-commit.log, pinned below), makes no commit, leaves the merge paused,
and skips the notes publish. Throwaway repos only.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "auto-commit.py")


KEEP = 20  # RECOVERY_KEEP in auto-commit.py; a mismatch fails the count test below


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)


def run_hook(repo, env_extra=None):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=repo, **(env_extra or {}))
    return subprocess.run([sys.executable, HOOK], cwd=repo, env=env,
                          capture_output=True, text=True, check=False)


class PausedMerge(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="auto-commit-midmerge-")
        self.addCleanup(shutil.rmtree, self.repo, True)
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

    def _build_sparse_paused_repo(self):
        repo = tempfile.mkdtemp(prefix="auto-commit-midmerge-sparse-")
        self.addCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "t@t.t")
        git(repo, "config", "user.name", "test")
        git(repo, "config", "commit.gpgsign", "false")
        os.makedirs(os.path.join(repo, "q-system", "memory"))
        os.makedirs(os.path.join(repo, "pics"))
        handoff = os.path.join(repo, "q-system", "memory", "last-handoff.md")

        def write(rel, data):
            with open(os.path.join(repo, rel), "wb") as fh:
                fh.write(data)

        write("q-system/memory/last-handoff.md", b"base\n")
        write("pics/old.png", b"old")
        write("pics/other.png", b"other")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        git(repo, "checkout", "-q", "-b", "side")
        write("q-system/memory/last-handoff.md", b"side\n")
        git(repo, "commit", "-q", "-am", "side")
        git(repo, "checkout", "-q", "main")
        write("q-system/memory/last-handoff.md", b"main\n")
        git(repo, "commit", "-q", "-am", "main")
        git(repo, "sparse-checkout", "set", "--no-cone", "/*", "!pics/*.png")
        merge = git(repo, "merge", "side")
        self.assertNotEqual(merge.returncode, 0, "fixture must stop on a conflict")
        self.repo = repo
        self.handoff = handoff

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

    def test_a_sparse_tree_saves_an_edited_hidden_file(self):
        """A hidden edited file keeps its bytes while a hidden file left on disk stays
        in HEAD. Both the real index and status are exactly as before the hook."""
        self._build_sparse_paused_repo()
        hidden = os.path.join(self.repo, "pics", "old.png")
        os.makedirs(os.path.dirname(hidden), exist_ok=True)
        with open(hidden, "wb") as fh:
            fh.write(b"edited hidden\n")
        status = git(self.repo, "status", "--porcelain").stdout
        index = git(self.repo, "ls-files", "-s").stdout
        r = run_hook(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        refs = [x for x in git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)",
                               "refs/kipi/recovery/paused-merge/").stdout.split("\n") if x]
        self.assertEqual(len(refs), 1, "no recovery ref was written")
        snap = refs[0].split()[1]
        names = git(self.repo, "ls-tree", "-r", "--name-only", snap).stdout
        self.assertIn("pics/old.png", names)
        self.assertIn("pics/other.png", names)
        self.assertEqual(git(self.repo, "show", snap + ":pics/old.png").stdout, "edited hidden\n")
        self.assertEqual(git(self.repo, "show", snap + ":pics/other.png").stdout, "other")
        self.assertEqual(git(self.repo, "status", "--porcelain").stdout, status)
        self.assertEqual(git(self.repo, "ls-files", "-s").stdout, index, "the real index changed")

    def test_a_sparse_tree_saves_a_new_hidden_file_and_the_rest_of_the_turn(self):
        """A new file on a hidden path joins the snapshot with the visible turn work."""
        self._build_sparse_paused_repo()
        pics = os.path.join(self.repo, "pics")
        os.makedirs(pics, exist_ok=True)
        with open(os.path.join(pics, "new.png"), "wb") as fh:
            fh.write(b"new hidden\n")
        note = os.path.join(self.repo, "q-system", "memory", "turn-note.md")
        with open(note, "w") as fh:
            fh.write("this turn's work\n")
        r = run_hook(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        refs = [x for x in git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)",
                               "refs/kipi/recovery/paused-merge/").stdout.split("\n") if x]
        self.assertEqual(len(refs), 1, "no recovery ref was written")
        snap = refs[0].split()[1]
        names = git(self.repo, "ls-tree", "-r", "--name-only", snap).stdout
        self.assertIn("pics/new.png", names)
        self.assertIn("q-system/memory/turn-note.md", names)
        self.assertIn("saved on refs/kipi/recovery/paused-merge/", r.stdout)

    def test_snapshots_are_kept_per_turn_and_pruned_to_the_keep_count(self):
        """Review round 1 major: a later turn must not replace an earlier snapshot."""
        for i in range(KEEP + 2):
            with open(os.path.join(self.repo, "q-system", "memory", "t%d.md" % i), "w") as fh:
                fh.write("turn %d\n" % i)
            run_hook(self.repo, env_extra={"TZ": "UTC"})  # no sleep: same-second turns must not collide
        refs = [x for x in git(self.repo, "for-each-ref", "--format=%(refname)",
                               "refs/kipi/recovery/paused-merge/").stdout.split("\n") if x]
        self.assertEqual(len(refs), KEEP)
        newest = sorted(refs)[-1]
        self.assertIn("t%d.md" % (KEEP + 1), git(self.repo, "ls-tree", "-r", "--name-only", newest).stdout)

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

    def test_no_argv_in_the_hook_file_carries_a_dash_p_constant(self):
        """Review round 2 minor: test-subscription-only.sh walks the AST of the WHOLE file
        and reads a "-p"/"--print" constant in an argv as `claude -p` (PR #1066 CI red).
        A text match on one function misses a single-quoted '-p' elsewhere. This walks
        the same way, conservatively: any such constant in any list or tuple fails."""
        import ast
        def offenders(src):
            # The scanner's shape (PR #1066): a -p constant after an argv element it
            # cannot resolve (a variable, a call). All-constant argv such as
            # ["git", "cat-file", "-p", ...] resolve to git and pass.
            bad = []
            for n in ast.walk(ast.parse(src)):
                if not isinstance(n, (ast.List, ast.Tuple)):
                    continue
                for i, e in enumerate(n.elts):
                    if isinstance(e, ast.Constant) and e.value in ("-p", "--print") and (
                            i == 0 or any(not isinstance(x, ast.Constant) for x in n.elts[:i])):
                        bad.append(n.lineno)
            return bad
        self.assertEqual(offenders(open(HOOK).read()), [])
        self.assertTrue(offenders("x = ['git', v, '-p']"), "negative control: must flag a single-quoted -p")

    def test_the_detached_production_shape_logs_the_recovery_line(self):
        """Review round 2 minor: the fleet runs `--detach`; the message goes to the log."""
        r = subprocess.run([sys.executable, HOOK, "--detach"], cwd=self.repo,
                           env=dict(os.environ, CLAUDE_PROJECT_DIR=self.repo),
                           capture_output=True, text=True, check=False)
        self.assertIn("running detached", r.stdout)
        log = os.path.join(self.repo, ".git", "kipi-auto-commit.log")
        deadline = time.time() + 30
        text = ""
        while time.time() < deadline and "saved on" not in text:
            time.sleep(0.2)
            text = open(log).read() if os.path.exists(log) else ""
        self.assertIn("saved on refs/kipi/recovery/paused-merge/", text)
        self.assertEqual(len(git(self.repo, "for-each-ref", "refs/kipi/recovery/").stdout.splitlines()), 1)

    def test_snapshots_older_than_30_days_are_pruned_even_from_other_worktrees(self):
        head = self._head()
        old = "refs/kipi/recovery/paused-merge/deadworktree/20200101T000000Z000000000"
        git(self.repo, "update-ref", old, head)
        run_hook(self.repo)
        self.assertNotEqual(git(self.repo, "rev-parse", "--verify", old).returncode, 0,
                            "a 2020 snapshot of a vanished worktree is still there")

    def test_the_printed_recovery_command_leaves_the_merge_index_alone(self):
        """Review round 2 nit: run the printed command, do not just read its text."""
        r = run_hook(self.repo)
        m = re.search(r"`(git restore --source=\S+ --worktree -- )<path>`", r.stdout)
        self.assertIsNotNone(m, r.stdout)
        index = git(self.repo, "ls-files", "-s").stdout
        with open(self.handoff, "w") as fh:
            fh.write("clobbered after the snapshot\n")
        run_hook(self.repo)  # snapshot the clobbered tree; restore from the first ref
        argv = m.group(1).split() + ["q-system/memory/last-handoff.md"]
        res = subprocess.run(argv, cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("clobbered", open(self.handoff).read())
        self.assertEqual(git(self.repo, "ls-files", "-s").stdout, index, "the merge index changed")
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".git", "MERGE_HEAD")))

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


class LeanTreeCommit(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="auto-commit-lean-tree-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@t.t")
        git(self.repo, "config", "user.name", "test")
        git(self.repo, "config", "commit.gpgsign", "false")
        self.handoff = os.path.join(self.repo, "q-system", "memory", "last-handoff.md")
        self.pics = os.path.join(self.repo, "q-system", "memory", "pics")
        self._write("q-system/memory/last-handoff.md", b"base\n")
        self._write("q-system/memory/pics/old.png", b"old")
        self._write("q-system/memory/pics/other.png", b"other")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        git(self.repo, "sparse-checkout", "set", "--no-cone", "/*",
            "!q-system/memory/pics/*.png")
        self.assertFalse(os.path.exists(os.path.join(self.pics, "old.png")))

    def _write(self, rel, data):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)

    def test_a_new_hidden_file_does_not_stop_the_turn(self):
        self._write("q-system/memory/last-handoff.md", b"new handoff\n")
        self._write("q-system/memory/pics/new.png", b"new picture\n")
        r = run_hook(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("REFUSED", r.stdout + r.stderr)
        self.assertEqual(git(self.repo, "show", "HEAD:q-system/memory/pics/new.png").stdout,
                         "new picture\n")
        self.assertEqual(git(self.repo, "show",
                             "HEAD:q-system/memory/last-handoff.md").stdout,
                         "new handoff\n")
        names = git(self.repo, "ls-tree", "-r", "--name-only", "HEAD").stdout.split()
        self.assertIn("q-system/memory/pics/old.png", names)
        self.assertIn("q-system/memory/pics/other.png", names)

    def test_an_edited_hidden_file_is_committed(self):
        self._write("q-system/memory/pics/old.png", b"edited hidden\n")
        r = run_hook(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("REFUSED", r.stdout + r.stderr)
        self.assertEqual(git(self.repo, "show",
                             "HEAD:q-system/memory/pics/old.png").stdout,
                         "edited hidden\n")
        self.assertEqual(git(self.repo, "show",
                             "HEAD:q-system/memory/pics/other.png").stdout, "other")


if __name__ == "__main__":
    unittest.main()

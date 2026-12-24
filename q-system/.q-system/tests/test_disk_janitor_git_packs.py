#!/usr/bin/env python3
"""disk_janitor.py: a copy of a real project does not need a save of the whole pack (ASK-7562).

The case of 2026-12-23: test copies of real projects held 5.65 GB in three packs on a full disk,
and GitHub had all but 14 of their 16,382 objects. A rule for packs lost the only copy twice
before (rca-janitor-held-elsewhere-2026-12-23), so most cases here are about what must stay.
Every path is in a temp folder. Run: python3 -m pytest <this file>
"""
import glob
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT  # noqa: E402
from test_disk_janitor_session_scratch import LaneCase, janitor_env  # noqa: E402

MB = 1024 * 1024
GITHUB = "https://github.com/someone/work.git"


def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t.co"] + list(args),
                       check=True, capture_output=True, text=True)
    return r.stdout.strip()


class GitPacks(LaneCase):
    def project(self, name="real", url=GITHUB):
        """A real project with 3 MB in one commit that its GitHub tracking ref holds."""
        path = os.path.join(self.e.home, "projects", name)
        os.makedirs(path)
        git(path, "init", "-q", "-b", "main")
        self.write(os.path.join(path, "big.bin"), os.urandom(3 * MB))
        git(path, "add", "-A")
        git(path, "commit", "-qm", "real work")
        git(path, "remote", "add", "origin", url)
        git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
        return path

    def copy(self, project, name="copy", *args):
        """A lane with a clone that has its own pack, as a test makes it."""
        lane = self.lane(name)
        clone = os.path.join(lane, "clone")
        subprocess.run(["git", "clone", "-q", "--no-local"] + list(args) + [project, clone],
                       check=True, capture_output=True)
        return lane, clone

    def commit(self, clone, text, name="mine.txt"):
        self.write(os.path.join(clone, name), text)
        git(clone, "add", "-A")
        git(clone, "commit", "-qm", "only here")
        return git(clone, "rev-parse", "HEAD")

    def run_released(self, lane, minutes=0):
        time.sleep(0.02)
        self.write(os.path.join(lane, ".scratch-released"), b"")
        env = dict(janitor_env(self.e), JANITOR_NOW=str(time.time() + minutes * 60),
                   JANITOR_FREE_GB="100", JANITOR_LIVE="[]")
        r = subprocess.run([sys.executable, SCRIPT, "--floor-check", "--floor-gb", "5"],
                           capture_output=True, text=True, env=env, timeout=170)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.rows = []
        for path in glob.glob(os.path.join(self.e.home, ".config", "kipi", "disk-janitor*.log")):
            with open(path) as fh:
                self.rows += [json.loads(line) for line in fh]

    def saved_files(self):
        """[(member name, bytes)] of every save."""
        out = []
        for path in glob.glob(os.path.join(self.e.home, ".local", "state", "kipi",
                                           "worktree-salvage", "*.tar.gz")):
            with tarfile.open(path) as tf:
                out += [(m.name, tf.extractfile(m).read()) for m in tf.getmembers() if m.isfile()]
        return out

    def saved_objects(self):
        """A repo with every object that the saves' packs and loose files hold."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        subprocess.run(["git", "init", "-q", td.name], check=True)
        for name, data in self.saved_files():
            if name.endswith(".pack"):
                subprocess.run(["git", "-C", td.name, "unpack-objects", "-q"], input=data, check=True)
            parts = name.split("/")
            if len(parts) > 2 and parts[-3] == "objects" and len(parts[-2]) == 2:
                self.write(os.path.join(td.name, ".git", "objects", parts[-2], parts[-1]), data)
        return td.name

    def big_saves(self):
        return [name for name, data in self.saved_files() if len(data) >= MB]

    def test_a_plain_copy_goes_and_its_pack_is_not_saved(self):
        lane, clone = self.copy(self.project())
        # The working copy of big.bin is a blob GitHub holds; the pack is not a file it holds.
        self.run_released(lane)
        self.assertFalse(os.path.exists(lane), self.rows)
        self.assertEqual(self.big_saves(), [])
        self.assertIn("git packs", [r for r in self.rows if r.get("action") == "delete"][0]["reason"])

    def test_work_that_is_only_in_the_copy_is_kept_wherever_git_hides_it(self):
        project = self.project()
        for where in ("a branch", "a stash", "a reflog", "nothing names it", "an annotated tag"):
            with self.subTest(where):
                lane, clone = self.copy(project, where.replace(" ", "-"))
                text = b"real work, " + where.encode()
                if where == "a stash":
                    self.write(os.path.join(clone, "big.bin"), text)
                    git(clone, "stash")
                    commit = git(clone, "rev-parse", "stash@{0}")
                elif where == "an annotated tag":
                    git(clone, "tag", "-a", "v1", "-m", text.decode())
                    commit = git(clone, "rev-parse", "v1")
                else:
                    commit = self.commit(clone, text)
                    if where != "a branch":
                        git(clone, "reset", "-q", "--hard", "HEAD~1")
                # Everything into one pack, so no loose file of it is left to be saved.
                if where == "nothing names it":
                    git(clone, "repack", "-q", "-a", "-d")
                    git(clone, "reflog", "expire", "--expire=now", "--all")
                else:
                    git(clone, "repack", "-q", "-a", "-d")
                self.assertEqual(git(clone, "count-objects"), "0 objects, 0 kilobytes")
                self.run_released(lane)
                self.assertFalse(os.path.exists(lane), self.rows)
                self.assertEqual(self.big_saves(), [])
                back = self.saved_objects()
                if where == "an annotated tag":
                    self.assertIn(text.decode(), git(back, "cat-file", "-p", commit))
                else:
                    name = "big.bin" if where == "a stash" else "mine.txt"
                    self.assertEqual(git(back, "show", "%s:%s" % (commit, name)), text.decode())

    def test_much_work_that_is_only_here_keeps_the_folder(self):
        lane, clone = self.copy(self.project())
        self.commit(clone, os.urandom(4 * MB))
        git(clone, "repack", "-q", "-a", "-d")
        self.run_released(lane)
        self.assertTrue(os.path.exists(os.path.join(clone, "mine.txt")), self.rows)
        self.assertIn("skip-save-too-big", [r.get("tag") for r in self.rows])

    def test_much_text_beside_one_local_commit_is_saved_with_it(self):
        # Raw, the text is over half of what the delete frees. Compressed, it is nothing.
        lane, clone = self.copy(self.project())
        commit = self.commit(clone, b"one line of work")
        git(clone, "repack", "-q", "-a", "-d")
        self.write(os.path.join(lane, "report.txt"), b"a line of a report\n" * (2 * MB))
        self.run_released(lane)
        self.assertFalse(os.path.exists(lane), self.rows)
        self.assertEqual(git(self.saved_objects(), "show", commit + ":mine.txt"), "one line of work")

    def test_a_pack_git_cannot_read_is_an_ordinary_file(self):
        for label in ("one byte changed", "no index", "the index of another pack"):
            with self.subTest(label):
                lane, clone = self.copy(self.project("p" + label.replace(" ", "")),
                                        label.replace(" ", "-"))
                pack = glob.glob(os.path.join(clone, ".git", "objects", "pack", "*.pack"))[0]
                idx = pack[:-5] + ".idx"
                for path in (pack, idx):
                    os.chmod(path, 0o600)
                if label == "one byte changed":
                    with open(pack, "r+b") as fh:
                        fh.seek(2 * MB)
                        byte = fh.read(1)
                        fh.seek(2 * MB)
                        fh.write(bytes([byte[0] ^ 1]))
                elif label == "no index":
                    os.unlink(idx)
                else:
                    other = os.path.join(lane, "other")
                    self.repo(lane, "other", files={"f": b"x"})
                    git(other, "repack", "-q", "-a", "-d")
                    with open(glob.glob(os.path.join(other, ".git/objects/pack/*.idx"))[0], "rb") as fh:
                        self.write(idx, fh.read())
                self.run_released(lane)
                name = os.path.relpath(pack, lane)
                self.assertTrue(os.path.exists(pack) or name in self.big_saves(), self.rows)

    def test_a_project_that_borrows_from_the_folder_does_not_vouch_for_it(self):
        """The finding of the review that ended the first pack rule."""
        lane = self.lane()
        clone = self.repo(lane, "clone", files={"big.bin": os.urandom(3 * MB)})
        git(clone, "repack", "-q", "-a", "-d")
        real = os.path.join(self.e.home, "projects", "borrower")
        os.makedirs(os.path.dirname(real), exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--shared", clone, real], check=True, capture_output=True)
        git(real, "remote", "set-url", "origin", GITHUB)
        self.run_released(lane)
        self.assertTrue(os.path.exists(clone) or self.big_saves(), self.rows)

    def test_a_remote_that_is_not_github_does_not_vouch(self):
        lane, clone = self.copy(self.project(url="/somewhere/else.git"))
        self.run_released(lane)
        self.assertTrue(os.path.exists(clone) or self.big_saves(), self.rows)

    def test_the_copies_own_settings_run_nothing(self):
        lane, clone = self.copy(self.project())
        ran = os.path.join(self.e.home, "ran")
        for key in ("core.fsmonitor", "core.sshCommand", "core.pager", "core.alternateRefsCommand"):
            git(clone, "config", key, "touch %s" % ran)
        self.run_released(lane)
        self.assertFalse(os.path.exists(ran))

    def test_a_push_that_stopped_half_way_goes(self):
        lane = self.lane()
        bare = os.path.join(lane, "bare.git")
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
        half = os.path.join(bare, "objects", "tmp_objdir-incoming-a1B2c3", "pack", "tmp_pack_Zx9Yw8")
        self.write(half, b"PACK" + os.urandom(3 * MB))
        self.run_released(lane)
        self.assertFalse(os.path.exists(lane), self.rows)
        self.assertEqual(self.big_saves(), [])

    def test_a_file_with_such_a_name_outside_a_git_folder_is_kept(self):
        lane = self.lane()
        rel = os.path.join("objects", "tmp_objdir-incoming-a1B2c3", "pack", "tmp_pack_Zx9Yw8")
        self.write(os.path.join(lane, rel), os.urandom(3 * MB))
        self.run_released(lane)
        self.assertTrue(os.path.exists(os.path.join(lane, rel)), self.rows)

#!/usr/bin/env python3
"""disk_janitor.py: the owner's release marker can say that a folder needs no save (ASK-7790,
part six).

The case of 2026-12-23: 2.4 GB of made-up test data was marked and stayed, because a save cost
as much as the delete gave back. Every path is in a temp folder. Run: python3 -m pytest <this file>
"""
import glob
import json
import os
import subprocess
import sys
import tarfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, _load  # noqa: E402
from test_disk_janitor_session_scratch import LaneCase, janitor_env  # noqa: E402

MB = 1024 * 1024
GITHUB = "https://github.com/someone/work.git"


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t.co"] + list(args),
                   check=True, capture_output=True)


class NoSave(LaneCase):
    def big(self, *parts):
        self.write(os.path.join(*parts), os.urandom(2 * MB))

    def mark(self, folder, text=""):
        time.sleep(0.02)
        self.write(os.path.join(folder, ".scratch-released"), text.encode())

    def check(self, live=(), minutes=0):
        env = dict(janitor_env(self.e), JANITOR_NOW=str(time.time() + minutes * 60),
                   JANITOR_FREE_GB="100", JANITOR_LIVE=json.dumps(list(live)))
        r = subprocess.run([sys.executable, SCRIPT, "--floor-check", "--floor-gb", "5"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = []
        for path in glob.glob(os.path.join(self.e.home, ".config", "kipi", "disk-janitor*.log")):
            with open(path) as fh:
                rows += [json.loads(line) for line in fh]
        return rows

    def tars(self):
        """{member: bytes} of every save."""
        out = {}
        for path in glob.glob(os.path.join(self.e.home, ".local", "state", "kipi",
                                           "worktree-salvage", "*.tar.gz")):
            with tarfile.open(path) as tf:
                for m in tf.getmembers():
                    out[m.name] = tf.extractfile(m).read() if m.isfile() else b""
        return out

    def repo(self, path, url=None):
        os.makedirs(path)
        git(path, "init", "-q")
        self.big(path, "big.bin")
        git(path, "add", "-A")
        git(path, "commit", "-qm", "made up")
        if url:
            git(path, "remote", "add", "origin", url)
        return path

    def test_a_reason_lets_the_folder_go_and_keeps_the_names(self):
        d = self.lane("boxes")
        self.big(d, "a", "big.bin")
        self.mark(d, "no-save: made by the attack script\n")
        rows = self.check()
        self.assertFalse(os.path.exists(d))
        gone = [r for r in rows if r.get("action") == "delete"]
        self.assertEqual([r["path"] for r in gone], [os.path.realpath(d)])
        self.assertIn("2 files not saved, on the word of the owner's marker: made by the attack script",
                      gone[0]["reason"])
        self.assertGreaterEqual(gone[0]["bytes"], 2 * MB)
        saved = self.tars()
        self.assertEqual(list(saved), [".kipi-names.tsv"])
        self.assertIn(b'no-save\t"a/big.bin"', saved[".kipi-names.tsv"])

    def test_without_a_reason_the_save_comes_first(self):
        for i, text in enumerate(("", "done\n", "no-save\n", "no-save:  \n", "# no-save: x\n")):
            with self.subTest(text=text):
                d = self.lane("plain%d" % i)
                self.big(d, "big.bin")
                self.mark(d, text)
                self.check()
                self.assertTrue(os.path.exists(os.path.join(d, "big.bin")))

    def test_a_line_for_one_part_saves_the_rest(self):
        d = self.lane("inv")
        self.big(d, "boxes", "case1", "big.bin")
        self.big(d, "boxes2", "big.bin")
        self.write(os.path.join(d, "review.md"), b"findings\n" * 9)
        self.mark(d, "no-save boxes: made by tests\nno-save ../other: no\nno-save boxes2: also\n")
        self.check()
        self.assertFalse(os.path.exists(d))
        saved = self.tars()
        self.assertEqual(saved["review.md"], b"findings\n" * 9)
        self.assertNotIn("boxes/case1/big.bin", saved)

    def test_a_part_whose_name_only_starts_the_same_is_saved_first(self):
        d = self.lane("inv")
        self.big(d, "boxes", "big.bin")
        self.big(d, "boxes-real", "big.bin")
        self.mark(d, "no-save boxes: made by tests\n")
        self.check()
        self.assertIn("boxes-real/big.bin", self.tars())

    def test_a_secret_file_stays_and_the_folder_beside_it_goes(self):
        d = self.lane("inv")
        self.big(d, "boxes", "a", "big.bin")
        self.write(os.path.join(d, "boxes", "b", ".env"), b"KEY=made-up\n")
        self.mark(d, "no-save: made by tests\n")
        self.check()
        self.assertFalse(os.path.exists(os.path.join(d, "boxes", "a")))
        self.assertTrue(os.path.exists(os.path.join(d, "boxes", "b", ".env")))
        self.assertNotIn(b"made-up", b"".join(self.tars().values()))

    def test_the_marker_is_for_the_parts_beside_a_secret_too(self):
        d = self.lane("inv")
        for name in ("done", "keep"):
            self.write(os.path.join(d, "boxes", name, "a.txt"), name.encode())
        self.write(os.path.join(d, "boxes", "keep", ".scratch-keep-until"), b"2999-01-01")
        self.write(os.path.join(d, "boxes", "b", ".env"), b"KEY=made-up\n")
        self.mark(d)
        self.check()
        self.assertFalse(os.path.exists(os.path.join(d, "boxes", "done")))
        self.assertTrue(os.path.exists(os.path.join(d, "boxes", "keep", "a.txt")))
        self.assertEqual(self.tars()["a.txt"], b"done")

    def test_a_made_up_repo_goes(self):
        d = self.lane("inv")
        up = self.repo(os.path.join(d, "up"))
        subprocess.run(["git", "clone", "-q", up, os.path.join(d, "copy")], check=True, capture_output=True)
        self.mark(d, "no-save: made by tests\n")
        self.check()
        self.assertFalse(os.path.exists(d))

    def test_a_repo_from_outside_is_saved_first(self):
        real = self.repo(os.path.join(self.e.home, "projects", "real"))

        def remote(d):
            self.repo(os.path.join(d, "r"), GITHUB)

        def shares_objects(d):
            r = self.repo(os.path.join(d, "r"))
            self.write(os.path.join(r, ".git", "objects", "info", "alternates"),
                       os.path.join(real, ".git", "objects").encode() + b"\n")

        def remote_removed(d):
            subprocess.run(["git", "clone", "-q", "--no-hardlinks", real, os.path.join(d, "r")],
                           check=True, capture_output=True)
            git(os.path.join(d, "r"), "remote", "remove", "origin")

        def fetched(d):
            r = self.repo(os.path.join(d, "r"))
            self.write(os.path.join(r, ".git", "FETCH_HEAD"),
                       b"0" * 40 + b"\t\tbranch 'main' of github.com:someone/work\n")

        def tree_without_its_repo(d):
            self.big(d, "r", "big.bin")
            self.write(os.path.join(d, "r", ".git"), b"gitdir: /nowhere/.git/worktrees/r\n")

        def tree_of_a_local_repo(d):
            self.big(d, "r", "big.bin")
            self.write(os.path.join(d, "r", ".git"),
                       b"gitdir: " + os.path.join(real, ".git").encode() + b"\n")

        def other_settings(d):
            r = self.repo(os.path.join(d, "r"))
            with open(os.path.join(r, ".git", "config"), "a") as fh:
                fh.write("[include]\n\tpath = more\n")

        for case in (remote, shares_objects, remote_removed, fetched, tree_without_its_repo,
                     tree_of_a_local_repo, other_settings):
            for line in ("no-save", "no-save r/big.bin", "no-save r"):
                with self.subTest(case=case.__name__, line=line):
                    d = self.lane("%s%d" % (case.__name__, len(line)))
                    case(d)
                    self.mark(d, line + ": made by tests\n")
                    rows = self.check()
                    self.assertTrue(os.path.exists(os.path.join(d, "r", "big.bin")))
                    self.assertTrue([r for r in rows if r.get("path", "").startswith(os.path.realpath(d))
                                     and "no-save line is not used" in r.get("reason", "")])

    def test_a_folder_above_that_cannot_be_listed_is_not_vouched_for(self):
        m = _load("janitor_no_save", SCRIPT)
        d = self.lane("inv")
        part = os.path.join(d, "mid", "part")
        self.big(part, "big.bin")
        self.assertIsNone(m._repo_points_out(part, d, os.path.dirname(d)))
        os.chmod(os.path.join(d, "mid"), 0o300)
        self.addCleanup(os.chmod, os.path.join(d, "mid"), 0o700)
        self.assertIn("cannot be read", m._repo_points_out(part, d, os.path.dirname(d)))

    def test_a_file_newer_than_the_marker_is_saved_first(self):
        d = self.lane("inv")
        self.write(os.path.join(d, "a"), b"a")
        self.mark(d, "no-save: made by tests\n")
        time.sleep(0.02)
        self.big(d, "new.bin")
        self.check(minutes=200)         # idle for 3 hours, so the folder itself may go
        self.assertTrue(os.path.exists(os.path.join(d, "new.bin")))

    def test_a_marker_deeper_down_or_a_link_says_nothing(self):
        d = self.lane("inv")
        self.big(d, "clone", "big.bin")
        linked = self.lane("linked")
        self.big(linked, "big.bin")
        self.mark(os.path.join(d, "clone"), "no-save: not the owner\n")
        self.mark(d)
        os.symlink(os.path.join(d, "clone", ".scratch-released"), os.path.join(linked, ".scratch-released"))
        self.check(minutes=200)
        self.assertTrue(os.path.exists(os.path.join(d, "clone", "big.bin")))
        self.assertTrue(os.path.exists(os.path.join(linked, "big.bin")))

    def test_a_folder_in_use_stays(self):
        d = self.lane("inv")
        self.big(d, "big.bin")
        self.mark(d, "no-save: made by tests\n")
        self.check(live=[os.path.realpath(os.path.join(d, "big.bin"))])
        self.assertTrue(os.path.exists(os.path.join(d, "big.bin")))

    def test_two_boxes_at_one_path_keep_two_lists(self):
        d = self.lane("box")
        for i, name in enumerate(("one.bin", "two.bin")):
            self.big(d, name)
            self.mark(d, "no-save: made by tests\n")
            self.check(minutes=i * 70)
            self.assertFalse(os.path.exists(d))
        self.assertEqual(len(glob.glob(os.path.join(
            self.e.home, ".local", "state", "kipi", "worktree-salvage", "*.tar.gz"))), 2)


if __name__ == "__main__":
    unittest.main()

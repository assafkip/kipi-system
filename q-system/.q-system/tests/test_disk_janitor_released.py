#!/usr/bin/env python3
"""disk_janitor.py: a released folder goes at the next floor check, and a save never takes
more space than the delete gives back (ASK-7790, part five).

The case of 2026-12-23: 20.4 GB by du, marked at 4:15 PM, 3.7 GB on the disk. The run planned
a save of 9.89 GB for it. Every path is in a temp folder. Run: python3 -m pytest <this file>
"""
import glob
import json
import os
import subprocess
import sys
import tarfile
import time
import unittest
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, _load  # noqa: E402
from test_disk_janitor_session_scratch import LaneCase, janitor_env  # noqa: E402

MB = 1024 * 1024


def clone(src, dst):
    """An APFS clone, or False where the disk has none (CI runs on Linux)."""
    return sys.platform == "darwin" and subprocess.run(
        ["cp", "-c", src, dst], capture_output=True).returncode == 0


def kept_lines(home):
    out = []
    for path in glob.glob(os.path.join(home, ".config", "kipi", "disk-janitor*.log")):
        with open(path) as fh:
            out.append(fh.read())
    return "".join(out)


class Released(LaneCase):
    def setUp(self):
        LaneCase.setUp(self)
        self.m = _load("janitor_released", SCRIPT)

    def release(self, folder):
        time.sleep(0.02)
        self.write(os.path.join(folder, ".scratch-released"), b"")

    def floor_check(self, free="100", live=(), minutes=0, cooling=False):
        """One --floor-check with this much free space; what the janitor printed."""
        state = os.path.join(self.e.home, ".config", "kipi", "disk-janitor-floor.json")
        now = time.time() + minutes * 60
        if cooling:
            with open(state, "w") as fh:
                json.dump({"last_floor_run": now - 60, "last_floor_free_gb": float(free)}, fh)
        env = dict(janitor_env(self.e), JANITOR_NOW=str(now), JANITOR_FREE_GB=free,
                   JANITOR_LIVE=json.dumps(list(live)))
        r = subprocess.run([sys.executable, SCRIPT, "--floor-check", "--floor-gb", "5"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    # --- the next floor check takes it ---------------------------------------------------

    def test_a_released_folder_goes_with_plenty_of_free_space(self):
        done, busy = self.lane("done"), self.lane("busy")
        self.write(os.path.join(done, "f.txt"), b"x")
        self.write(os.path.join(busy, "f.txt"), b"x")
        self.release(done)
        self.assertIn("(released)", self.floor_check())
        self.assertFalse(os.path.exists(done))
        self.assertTrue(os.path.exists(busy))

    def test_a_released_folder_goes_in_the_hour_after_a_low_disk_run(self):
        done = self.lane("done")
        self.release(done)
        self.assertIn("(released)", self.floor_check(free="7", cooling=True))
        self.assertFalse(os.path.exists(done))

    def test_no_marker_means_no_run(self):
        self.write(os.path.join(self.lane("busy"), "f.txt"), b"x")
        self.assertEqual(self.floor_check(), "")

    def test_a_link_to_a_released_folder_starts_no_run(self):
        out = os.path.join(self.e.home, "elsewhere")
        self.write(os.path.join(out, ".scratch-released"), b"")
        os.symlink(out, os.path.join(self.pad, "link"))
        self.assertEqual(self.floor_check(), "")

    def test_only_the_released_folder_is_looked_at(self):
        idle, done = self.lane("idle"), self.lane("done")
        self.write(os.path.join(idle, "f.txt"), b"x")
        self.release(done)
        self.floor_check(minutes=300)       # idle for five hours: the full run's to take
        self.assertTrue(os.path.exists(idle))
        self.assertFalse(os.path.exists(done))

    def test_a_folder_the_proof_kept_waits_an_hour(self):
        done = self.lane("done")
        self.write(os.path.join(done, ".env"), b"")
        self.release(done)
        self.assertIn("(released)", self.floor_check())
        self.assertEqual(self.floor_check(minutes=5), "")
        self.assertIn("(released)", self.floor_check(minutes=61))
        self.release(done)                  # marked again: asked at once
        self.assertIn("(released)", self.floor_check(minutes=62))

    def test_a_folder_in_use_is_asked_again_at_the_next_check(self):
        done = self.lane("done")
        self.release(done)
        self.floor_check(live=[os.path.join(done, "out.log")])
        self.assertIn("held by a live process: " + os.path.realpath(done) + "/out.log",
                      kept_lines(self.e.home))
        self.assertTrue(os.path.exists(done))
        self.floor_check(minutes=5)
        self.assertFalse(os.path.exists(done))

    # --- what counts as in use -----------------------------------------------------------

    def test_a_command_that_only_names_a_released_folder_does_not_keep_it(self):
        done = self.lane("done")
        self.release(done)
        p = subprocess.Popen([sys.executable, "-c", "import time; print(1, flush=True); time.sleep(60)",
                              done], stdout=subprocess.PIPE, cwd="/")
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdout.readline()
        self.floor_check()
        self.assertFalse(os.path.exists(done))

    def test_an_old_list_of_open_files_is_read_again_before_it_keeps_a_folder(self):
        done = self.lane("done")
        self.release(done)
        lists = [([os.path.realpath(done)], True), ([], True)]
        with mock.patch.object(self.m, "_live_census", side_effect=lambda: lists.pop(0)), \
                mock.patch.object(self.m, "CENSUS_FRESH_S", 0):
            self.run_rule(self.m)
        self.assertFalse(os.path.exists(done))

    def test_a_list_that_cannot_be_read_again_keeps_the_folder(self):
        done = self.lane("done")
        self.release(done)
        lists = [([os.path.realpath(done)], True), ([], False)]
        with mock.patch.object(self.m, "_live_census", side_effect=lambda: lists.pop(0)), \
                mock.patch.object(self.m, "CENSUS_FRESH_S", 0):
            self.run_rule(self.m)
        self.assertTrue(os.path.exists(done))

    # --- what a save costs ---------------------------------------------------------------

    def tar(self):
        store = os.path.join(self.e.home, ".local", "state", "kipi", "worktree-salvage")
        tars = [os.path.join(store, n) for n in os.listdir(store) if n.endswith(".tar.gz")]
        self.assertEqual(len(tars), 1, tars)
        return tars[0]

    def test_equal_files_are_saved_once_and_all_come_back(self):
        done, pack = self.lane("done"), os.urandom(3 * MB)
        for i in range(4):
            self.write(os.path.join(done, "r%d" % i, "p.pack"), pack)
        os.chmod(os.path.join(done, "r3", "p.pack"), 0o755)
        self.release(done)
        self.run_rule(self.m)
        self.assertFalse(os.path.exists(done))
        self.assertLess(os.path.getsize(self.tar()), 7 * MB)      # two modes, so two copies
        back = os.path.join(self.e.home, "back")
        os.makedirs(back)
        subprocess.run(["tar", "-xzf", self.tar(), "-C", back], check=True)
        for i in range(4):
            full = os.path.join(back, "r%d" % i, "p.pack")
            with open(full, "rb") as fh:
                self.assertEqual(fh.read(), pack)
            self.assertEqual(os.stat(full).st_mode & 0o777, 0o755 if i == 3 else 0o644)

    def test_a_link_and_a_file_with_the_links_text_are_two_saves(self):
        done = self.lane("done")
        self.write(os.path.join(done, "a"), b"target")
        os.symlink("target", os.path.join(done, "b"))
        os.chmod(os.path.join(done, "a"), os.lstat(os.path.join(done, "b")).st_mode & 0o777)
        self.release(done)
        self.run_rule(self.m)
        with tarfile.open(self.tar()) as tf:
            self.assertTrue(tf.getmember("a").isfile())
            self.assertTrue(tf.getmember("b").issym())

    def test_a_read_back_that_misses_the_first_copy_is_no_save(self):
        path = os.path.join(self.e.home, "bad.tar.gz")
        with tarfile.open(path, "w:gz") as tf:
            info = tarfile.TarInfo("twin")
            info.type, info.linkname = tarfile.LNKTYPE, "gone"
            tf.addfile(info)
        self.assertEqual(self.m._tar_readback(path), {"twin": None})

    def seen(self, folder):
        return self.m.entries(folder, self.m.Proof(home=self.e.home))

    def clones(self, folder, n, data=None):
        first = os.path.join(folder, "c0")
        self.write(first, data or os.urandom(4 * MB))
        for i in range(1, n):
            if not clone(first, os.path.join(folder, "c%d" % i)):
                self.skipTest("no APFS clones on this disk")

    @pytest.mark.mac_only
    def test_clones_count_once(self):
        d = self.lane()
        self.clones(d, 5)
        self.assertAlmostEqual(self.m.freed_bytes(d, self.seen(d)) / MB, 4, delta=0.5)
        self.assertAlmostEqual(self.m.freed_bytes(d) / MB, 4, delta=0.5)

    @pytest.mark.mac_only
    def test_the_run_reports_real_disk(self):
        done = self.lane("done")
        self.clones(done, 5, data=b"abcd" * MB)
        self.release(done)
        self.assertIn("deleted 1 targets, 0.00 GB of real disk", self.floor_check())
        self.assertFalse(os.path.exists(done))
        with open(os.path.join(self.e.home, ".config", "kipi", "disk-janitor.log")) as fh:
            rows = [json.loads(line) for line in fh]
        self.assertEqual([round(r["bytes"] / MB) for r in rows if r.get("action") == "delete"], [4])

    @pytest.mark.mac_only
    def test_a_clone_with_a_twin_outside_frees_nothing(self):
        d, out = self.lane(), self.lane("other")
        self.clones(d, 2)
        self.assertTrue(clone(os.path.join(d, "c0"), os.path.join(out, "c")))
        self.assertLess(self.m.freed_bytes(d, self.seen(d)) / MB, 0.5)

    def test_a_name_outside_frees_nothing(self):
        d, out = self.lane(), self.lane("other")
        self.write(os.path.join(d, "f"), os.urandom(4 * MB))
        os.link(os.path.join(d, "f"), os.path.join(out, "f"))
        self.assertEqual(self.m.freed_bytes(d, self.seen(d)), 0)

    @pytest.mark.mac_only
    def test_a_save_larger_than_what_the_delete_frees_keeps_the_folder(self):
        done, out = self.lane("done"), self.lane("other")
        self.clones(done, 4)
        for i in range(4):
            self.assertTrue(clone(os.path.join(done, "c%d" % i), os.path.join(out, "c%d" % i)))
        self.release(done)
        self.run_rule(self.m, ahead_h=0)
        self.assertTrue(os.path.exists(done))
        self.assertIn("skip-save-too-big", kept_lines(self.e.home))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Hermetic tests for storage-move.py (ASK-6171). Every path is a tempdir: a fake
repo, a fake Storage archive, a fake state dir. No dmg, no Drive, no keychain.

Fixture shapes come from the real producer (git in a client engagement repo with a
sparse checkout, measured 2026-12-01): two cases were wholly untracked (ls-files
--others equals every file on disk), one was 498 tracked + 4 untracked."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("storage_move", os.path.join(HERE, "storage-move.py"))
sm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sm)
REAL_DEV = sm._dev

REL = "inv"
MIXED = "case-053"   # tracked + untracked
LOOSE = "case-052"   # wholly untracked


class StorageMoveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.repo = os.path.join(t, "repo")
        self.dest = os.path.join(t, "storage")
        self.state = os.path.join(t, "state")
        # Every tempdir is on one disk. Report the dest's parent (t) as another
        # volume; the one test of the real check restores REAL_DEV.
        sm._dev = lambda p: 2 if os.path.abspath(p) == os.path.abspath(t) else 1
        self.mixed = os.path.join(self.repo, REL, MIXED)
        self.loose = os.path.join(self.repo, REL, LOOSE)
        os.makedirs(os.path.join(self.mixed, "evidence"))
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.write(os.path.join(self.mixed, "tracked.md"), "tracked\n")
        subprocess.run(["git", "-C", self.repo, "add", "."], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-qm", "init"], check=True)
        self.write(os.path.join(self.mixed, "evidence", "a.jsonl"), "row1\n")
        self.write(os.path.join(self.mixed, "evidence", "b.png"), "png\n")
        os.makedirs(os.path.join(self.loose, "raw", "deep"))
        self.write(os.path.join(self.loose, "notes.md"), "notes\n")
        self.write(os.path.join(self.loose, "raw", "deep", "c.json"), "{}\n")

    def tearDown(self):
        sm._dev = REAL_DEV
        self.tmp.cleanup()

    def write(self, p, s):
        with open(p, "w") as f:
            f.write(s)

    def archive(self, case=MIXED):
        sm.archive_case(case, self.repo, REL, self.dest, None, self.state, apply=True, make_dmg=False)

    def plan(self, case=MIXED):
        return sm.removal_plan(case, self.repo, REL, self.state, require_drive=False)

    def test_dry_run_writes_nothing(self):
        sm.archive_case(MIXED, self.repo, REL, self.dest, None, self.state, apply=False, make_dmg=False)
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.state))

    def test_mixed_case_plan_lists_untracked_only(self):
        self.archive()
        self.assertTrue(os.path.isfile(os.path.join(self.dest, MIXED, "tracked.md")))
        keep, problems = self.plan()
        self.assertEqual(problems, [])
        self.assertEqual(sorted(os.path.basename(p) for p in keep), ["a.jsonl", "b.png"])

    def test_wholly_untracked_case_is_fully_listed_and_removed(self):
        self.archive(LOOSE)
        keep, problems = self.plan(LOOSE)
        self.assertEqual(problems, [])
        self.assertEqual(sorted(os.path.basename(p) for p in keep), ["c.json", "notes.md"])
        sm.remove(keep, True, self.loose)
        # Only the stub remains; the emptied subfolders are gone.
        self.assertEqual(os.listdir(self.loose), [sm.STUB])

    def test_changed_source_file_is_not_removed(self):
        # Negative self-test: a file edited after archiving must be skipped.
        self.archive()
        self.write(os.path.join(self.mixed, "evidence", "a.jsonl"), "row1\nrow2\n")
        keep, problems = self.plan()
        self.assertEqual([os.path.basename(p) for p in keep], ["b.png"])
        self.assertEqual(len(problems), 1)

    def test_corrupted_archive_copy_blocks_removal(self):
        self.archive()
        self.write(os.path.join(self.dest, MIXED, "evidence", "b.png"), "pnG\n")
        keep, problems = self.plan()
        self.assertNotIn("b.png", [os.path.basename(p) for p in keep])
        self.assertEqual(len(problems), 1)

    def test_new_file_after_archive_is_not_removed(self):
        self.archive()
        self.write(os.path.join(self.mixed, "evidence", "new.txt"), "new\n")
        keep, problems = self.plan()
        self.assertNotIn("new.txt", [os.path.basename(p) for p in keep])
        self.assertEqual(len(problems), 1)

    def test_unverified_drive_blocks_plan(self):
        self.archive()
        keep, problems = sm.removal_plan(MIXED, self.repo, REL, self.state, require_drive=True)
        self.assertEqual(keep, [])
        self.assertIn("Drive copy not verified", problems[0])

    def test_mark_drive_refuses_wrong_md5(self):
        self.archive()
        state = sm.load_state(self.state)
        state[MIXED]["dmg_md5"] = "abc"
        sm.save_state(self.state, state)
        with self.assertRaises(SystemExit):
            sm.mark_drive(MIXED, "def", self.state)
        sm.mark_drive(MIXED, "ABC", self.state)
        self.assertTrue(sm.load_state(self.state)[MIXED]["drive_md5_verified"])

    def test_mark_drive_size_path_needs_exact_size_and_uploaded_flag(self):
        # Shape from the real producer 2026-12-01: the Drive API reported fileSize
        # with no md5Checksum, and mdls reported kMDItemIsUploaded = 1.
        self.archive()
        state = sm.load_state(self.state)
        state[MIXED].update({"dmg_md5": "abc", "dmg_size": 16970240})
        sm.save_state(self.state, state)
        with self.assertRaises(SystemExit):
            sm.mark_drive(MIXED, "", self.state, drive_size=16970239, uploaded_flag=1)
        with self.assertRaises(SystemExit):
            sm.mark_drive(MIXED, "", self.state, drive_size=16970240, uploaded_flag=0)
        with self.assertRaises(SystemExit):
            sm.mark_drive(MIXED, "", self.state)
        self.assertFalse(sm.load_state(self.state)[MIXED].get("drive_md5_verified"))
        sm.mark_drive(MIXED, "", self.state, drive_size=16970240, uploaded_flag=1)
        rec = sm.load_state(self.state)[MIXED]
        self.assertTrue(rec["drive_md5_verified"])
        self.assertEqual(rec["drive_verify_method"], "size+uploaded-flag")

    def verified(self, case=MIXED):
        self.archive(case)
        state = sm.load_state(self.state)
        state[case]["drive_md5_verified"] = True
        sm.save_state(self.state, state)

    def run_remove(self, tty, typed):
        sm._isatty = lambda: tty
        import builtins
        real_input = builtins.input
        builtins.input = lambda prompt="": typed
        try:
            return sm.main(["remove", "--apply", "--repo", self.repo, "--cases-rel", REL,
                            "--case", MIXED, "--state-dir", self.state])
        finally:
            builtins.input = real_input
            sm._isatty = lambda: sys.stdin.isatty()

    # Major 3: the gate reads "is a person at a terminal", not an env var an agent
    # can prefix. ALLOW_DESTRUCTIVE=1 in the env must not open it.
    def test_remove_apply_refused_without_a_tty_even_with_env(self):
        self.verified()
        os.environ["ALLOW_DESTRUCTIVE"] = "1"
        try:
            rc = self.run_remove(tty=False, typed=MIXED)
        finally:
            os.environ.pop("ALLOW_DESTRUCTIVE", None)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.exists(os.path.join(self.mixed, "evidence", "a.jsonl")))

    def test_remove_apply_refused_on_wrong_typed_names(self):
        self.verified()
        self.assertEqual(self.run_remove(tty=True, typed="case-999"), 2)
        self.assertTrue(os.path.exists(os.path.join(self.mixed, "evidence", "a.jsonl")))

    def test_remove_apply_with_tty_and_names_removes_untracked_only(self):
        # Positive control for the two refusals above.
        self.verified()
        self.assertEqual(self.run_remove(tty=True, typed=MIXED), 0)
        self.assertFalse(os.path.exists(os.path.join(self.mixed, "evidence", "a.jsonl")))
        self.assertTrue(os.path.exists(os.path.join(self.mixed, "tracked.md")))

    # Major 1: a second archive of the same case refuses instead of rebuilding
    # the manifest from what is left on disk.
    def test_rearchive_after_removal_refuses_and_keeps_manifest(self):
        self.archive(LOOSE)
        keep, _ = self.plan(LOOSE)
        sm.remove(keep, True, self.loose)
        mpath = os.path.join(self.state, LOOSE + ".manifest.json")
        before = open(mpath).read()
        with self.assertRaises(SystemExit):
            self.archive(LOOSE)
        self.assertEqual(open(mpath).read(), before)

    def test_rearchive_refuses_from_state_even_without_the_stub(self):
        # The stub is a plain file anyone can delete; state.json is the record.
        self.archive(LOOSE)
        os.remove(os.path.join(self.loose, sm.STUB))
        with self.assertRaises(SystemExit):
            self.archive(LOOSE)

    def test_stub_in_source_refuses_with_fresh_state(self):
        self.write(os.path.join(self.loose, sm.STUB), "stub\n")
        with self.assertRaises(SystemExit):
            self.archive(LOOSE)
        self.assertFalse(os.path.exists(os.path.join(self.dest, LOOSE)))

    # Major 2: the Drive folder must already exist inside a GoogleDrive- mount.
    def test_drive_dir_that_does_not_exist_refuses_before_any_copy(self):
        missing = os.path.join(self.tmp.name, "CloudStorage", "GoogleDrive-x", "My Drive", "ASK Archive")
        with self.assertRaises(SystemExit):
            sm.archive_case(MIXED, self.repo, REL, self.dest, missing, self.state, apply=True)
        self.assertFalse(os.path.exists(missing))
        self.assertFalse(os.path.exists(self.dest))

    def test_drive_mount_ok_needs_a_googledrive_root(self):
        good = os.path.join(self.tmp.name, "CloudStorage", "GoogleDrive-a@b", "My Drive", "A")
        # Same CloudStorage parent, other provider: only the GoogleDrive- prefix
        # tells these apart.
        bad = os.path.join(self.tmp.name, "CloudStorage", "OneDrive-a@b", "A")
        os.makedirs(good)
        os.makedirs(bad)
        self.assertTrue(sm.drive_mount_ok(good))
        self.assertFalse(sm.drive_mount_ok(bad))

    # Minor: pruning empty folders stops at the case folder.
    def test_remove_prunes_no_higher_than_the_case_folder(self):
        self.archive(LOOSE)
        keep, _ = self.plan(LOOSE)
        os.remove(os.path.join(self.loose, sm.STUB))
        sm.remove(keep, True, self.loose)
        self.assertTrue(os.path.isdir(self.loose))
        self.assertTrue(os.path.isdir(os.path.join(self.repo, REL)))

    # PR #990 review major: --dest on the repo's own disk refuses. Real _dev here.
    def test_dest_on_the_repo_volume_refuses_before_any_copy(self):
        sm._dev = REAL_DEV
        with self.assertRaises(SystemExit):
            self.archive()
        self.assertFalse(os.path.exists(self.dest))

    def test_dest_whose_parent_is_missing_refuses(self):
        far = os.path.join(self.tmp.name, "not-mounted", "storage")
        # setUp's fake reported the missing parent as the repo's device, so the
        # device term refused first and deleting the isdir term stayed green
        # (PR #991 review minor). Report it as another volume: only isdir refuses.
        missing = os.path.dirname(far)
        sm._dev = lambda p: 2 if os.path.abspath(p) == missing else 1
        with self.assertRaises(SystemExit):
            sm.archive_case(MIXED, self.repo, REL, far, None, self.state, apply=True, make_dmg=False)
        self.assertFalse(os.path.exists(os.path.dirname(far)))

    def test_case_with_no_files_refuses(self):
        os.makedirs(os.path.join(self.repo, REL, "case-empty", "sub"))
        with self.assertRaises(SystemExit):
            self.archive("case-empty")
        self.assertNotIn("case-empty", sm.load_state(self.state))

    # The ejected-volume guard: an archive copy that is gone blocks removal.
    def test_missing_archive_copy_blocks_removal(self):
        self.archive()
        os.remove(os.path.join(self.dest, MIXED, "evidence", "b.png"))
        keep, problems = self.plan()
        self.assertNotIn("b.png", [os.path.basename(p) for p in keep])
        self.assertEqual(len(problems), 1)

    # PR #990 review minor: an NFD filename on disk vs git's NFC name.
    def test_nfd_filename_is_planned_not_flagged(self):
        subprocess.run(["git", "-C", self.repo, "config", "core.precomposeunicode", "true"], check=True)
        nfd = unicodedata.normalize("NFD", "café.md")
        self.write(os.path.join(self.mixed, "evidence", nfd), "x\n")
        # State the premise per platform, so a runner where it does not hold fails
        # here and not as a vague plan problem (PR #991 went red on ext4 for that).
        # Darwin git precomposes to NFC; Linux git and ext4 keep the NFD bytes, and
        # removal_plan must then build the archive path from those bytes.
        listed = [p for p in sm.untracked(self.repo, os.path.join(REL, MIXED)) if "caf" in p]
        want = "NFC" if sys.platform == "darwin" else "NFD"
        self.assertEqual(len(listed), 1)
        self.assertEqual([unicodedata.normalize(want, p) for p in listed], listed)
        self.archive()
        keep, problems = self.plan()
        self.assertEqual(problems, [])
        self.assertEqual(len(keep), 3)


if __name__ == "__main__":
    unittest.main()

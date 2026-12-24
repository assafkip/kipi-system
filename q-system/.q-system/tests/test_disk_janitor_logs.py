"""Where the janitor writes what it did and what it only looked at.

The main log keeps actions; skip and would-delete lines go to the last-run file
of their mode. Audit archives are compressed only after the .gz reads back the
same bytes. Every case uses a temp HOME, never a live path.
"""
import contextlib
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, Env, _load, age  # noqa: E402


def put(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def read_jsonl(path):
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def main_log(home):
    return read_jsonl(os.path.join(home, ".config", "kipi", "disk-janitor.log"))


def last_log(home, mode="apply"):
    return read_jsonl(os.path.join(home, ".config", "kipi",
                                   "disk-janitor-last-%s.log" % mode))


class LookedAtLog(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)

    def run_janitor(self, rules, mode="--apply"):
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude,
                   JANITOR_LIVE="[]", JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100",
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1")
        return subprocess.run([sys.executable, SCRIPT, mode, "--rules", rules, "--json"],
                              capture_output=True, text=True, env=env, timeout=120)

    def skip_folder(self, name):
        d = os.path.join(self.e.T, name)
        put(os.path.join(d, ".git", "HEAD"), b"ref: refs/heads/main\n")
        age(d, 24 * 8)
        return d

    def test_a_skip_is_in_last_apply_and_a_delete_and_summary_are_in_main(self):
        old = os.path.join(self.e.T, "mcpsql-old")
        put(os.path.join(old, "f.txt"))
        age(old, 24 * 8)
        young = self.skip_folder("rtflags-git")
        r = self.run_janitor("tmp-test-prefixes")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        main = main_log(self.e.home)
        last = last_log(self.e.home)
        self.assertTrue(any(x.get("action") == "delete" and x.get("path") == old
                            for x in main), main)
        self.assertTrue(any("summary" in x for x in main), main)
        self.assertFalse(any(x.get("action") == "skip" for x in main), main)
        self.assertTrue(any(x.get("action") == "skip" and x.get("path") == young
                            for x in last), last)

    def test_a_second_apply_leaves_only_its_own_run(self):
        first = self.skip_folder("rtflags-first")
        self.assertEqual(self.run_janitor("tmp-test-prefixes").returncode, 0)
        shutil.rmtree(first)
        second = self.skip_folder("mcpsql-second")
        r = self.run_janitor("tmp-test-prefixes")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        last = last_log(self.e.home)
        run = json.loads(r.stdout)["run"]
        self.assertTrue(last)
        self.assertEqual(set(x["run"] for x in last), set([run]))
        self.assertEqual(set(x["path"] for x in last), set([second]))

    def test_a_run_that_skips_nothing_empties_last_apply(self):
        first = self.skip_folder("rtflags-first")
        self.assertEqual(self.run_janitor("tmp-test-prefixes").returncode, 0)
        self.assertTrue(last_log(self.e.home))
        shutil.rmtree(first)
        old = os.path.join(self.e.T, "mcpsql-old")
        put(os.path.join(old, "f.txt"))
        age(old, 24 * 8)
        r = self.run_janitor("tmp-test-prefixes")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(last_log(self.e.home), [])

    def test_a_dry_run_does_not_change_last_apply(self):
        self.skip_folder("rtflags-apply")
        self.assertEqual(self.run_janitor("tmp-test-prefixes").returncode, 0)
        path = os.path.join(self.e.home, ".config", "kipi", "disk-janitor-last-apply.log")
        with open(path, "rb") as fh:
            before = fh.read()
        dry = self.skip_folder("mcpsql-dry")
        r = self.run_janitor("tmp-test-prefixes", "--dry")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertTrue(any(x.get("path") == dry for x in last_log(self.e.home, "dry")))

    def test_last_log_follows_janitor_log(self):
        module = _load("janitor_log_path", SCRIPT)
        ctx = type("C", (), {"log_path": os.path.join(self.e.home, "elsewhere", "x.log"),
                             "mode": "apply", "trigger": "run"})()
        self.assertEqual(module._looked_at_path(ctx),
                         os.path.join(self.e.home, "elsewhere", "x-last-apply.log"))
        custom = os.path.join(self.e.home, "elsewhere", "x.log")
        young = self.skip_folder("rtflags-custom")
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude,
                   JANITOR_LIVE="[]", JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100",
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1", JANITOR_LOG=custom)
        r = subprocess.run([sys.executable, SCRIPT, "--apply", "--rules",
                            "tmp-test-prefixes", "--json"], capture_output=True,
                           text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(custom))
        self.assertTrue(any(x.get("path") == young
                            for x in read_jsonl(custom[:-4] + "-last-apply.log")))


class AuditCompression(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.module = _load("janitor_audit_logs", SCRIPT)
        self.archive = os.path.join(self.e.home, ".claude", "audit", "archive")
        os.makedirs(self.archive)

    def audit_file(self, name, data, days):
        path = os.path.join(self.archive, name)
        put(path, data)
        age(path, days * 24)
        return path

    def run_janitor(self, *argv):
        env = dict(os.environ, JANITOR_HOME=self.e.home, JANITOR_TMPBASE=self.e.tmpbase,
                   JANITOR_SYSTMP=self.e.systmp, JANITOR_CLAUDETMP=self.e.claude,
                   JANITOR_LIVE="[]", JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100",
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1",
                   JANITOR_NOW=str(time.time()),
                   JANITOR_LOG=os.path.join(self.e.home, ".config", "kipi", "disk-janitor.log"))
        out = io.StringIO()
        with mock.patch.dict(os.environ, env):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = self.module.main(list(argv) + ["--floor-gb", "5"])
        return rc, out.getvalue()

    def test_old_logs_are_compressed_and_other_entries_are_untouched(self):
        data = b"a line of audit\n" * 200000
        old = self.audit_file("old.log", data, 3)
        st = os.lstat(old)
        young = self.audit_file("young.log", b"young\n", 1)
        jsonl = self.audit_file("data.jsonl", b"json\n", 3)
        target = self.audit_file("target.dat", b"target\n", 3)
        link = os.path.join(self.archive, "x.log")
        os.symlink(target, link)
        old_time = time.time() - 9 * 86400   # old enough, so only being a link keeps it
        os.utime(link, (old_time, old_time), follow_symlinks=False)
        folder = os.path.join(self.archive, "y.log")
        os.makedirs(folder)
        put(os.path.join(folder, "inside.txt"), b"inside")
        old_t = time.time() - 3 * 86400
        os.utime(folder, (old_t, old_t))

        rc, out = self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        gz = old + ".gz"
        self.assertFalse(os.path.exists(old))
        with gzip.open(gz, "rb") as fh:
            self.assertEqual(fh.read(), data)
        self.assertEqual(os.lstat(gz).st_mtime_ns, st.st_mtime_ns)
        self.assertTrue(os.path.exists(young))
        self.assertFalse(os.path.exists(young + ".gz"))
        with open(jsonl, "rb") as fh:
            self.assertEqual(fh.read(), b"json\n")
        self.assertFalse(os.path.exists(jsonl + ".gz"))
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.readlink(link), target)
        self.assertFalse(os.path.lexists(link + ".gz"))
        self.assertTrue(os.path.exists(target))
        self.assertTrue(os.path.isdir(folder))
        self.assertTrue(os.path.exists(os.path.join(folder, "inside.txt")))
        self.assertFalse(os.path.lexists(folder + ".gz"))
        records = [r for r in main_log(self.e.home) if r.get("action") == "compress"]
        self.assertEqual(len(records), 1, records)
        self.assertEqual(records[0]["rule"], "audit-archive")
        self.assertEqual(records[0]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(records[0]["bytes"], st.st_size - os.path.getsize(gz))
        summary = json.loads(out)
        self.assertEqual(summary["rules"]["audit-archive"]["compress"], 1)

    def test_an_existing_gz_is_never_overwritten(self):
        old = self.audit_file("same.log", b"new log\n", 3)
        gz = old + ".gz"
        put(gz, b"already here\n")
        t = time.time() - 3 * 86400
        os.utime(gz, (t, t))
        before = (os.lstat(old), os.lstat(gz))
        rc, out = self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        with open(old, "rb") as fh:
            self.assertEqual(fh.read(), b"new log\n")
        with open(gz, "rb") as fh:
            self.assertEqual(fh.read(), b"already here\n")
        self.assertEqual(os.lstat(old).st_mtime_ns, before[0].st_mtime_ns)
        self.assertEqual(os.lstat(gz).st_mtime_ns, before[1].st_mtime_ns)
        self.assertEqual([n for n in os.listdir(self.archive) if ".tmp-" in n], [])
        skips = [r for r in last_log(self.e.home)
                 if r.get("action") == "skip" and r.get("rule") == "audit-archive"]
        self.assertEqual(len(skips), 1, skips)

    def test_a_readback_mismatch_keeps_the_original_and_leaves_nothing(self):
        old = self.audit_file("bad.log", b"payload\n" * 100, 3)
        real = self.module._gzip_readback

        def wrong(path):
            _digest, size = real(path)
            return "0" * 64, size

        with mock.patch.object(self.module, "_gzip_readback", wrong):
            rc, out = self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out)["errors"], 0, out)
        with open(old, "rb") as fh:
            self.assertEqual(fh.read(), b"payload\n" * 100)
        self.assertFalse(os.path.lexists(old + ".gz"))
        self.assertEqual([n for n in os.listdir(self.archive) if ".tmp-" in n], [])
        errors = [r for r in main_log(self.e.home)
                  if r.get("action") == "error" and r.get("rule") == "audit-archive"]
        self.assertEqual(len(errors), 1, errors)

    def test_an_original_that_grows_during_compression_is_kept(self):
        old = self.audit_file("grow.log", b"payload\n" * 100, 3)
        before = b"payload\n" * 100
        real = self.module._gzip_copy

        def grow(path, tmp, mode):
            result = real(path, tmp, mode)
            with open(path, "ab") as fh:
                fh.write(b"grew\n")
            return result

        with mock.patch.object(self.module, "_gzip_copy", grow):
            rc, out = self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        with open(old, "rb") as fh:
            self.assertEqual(fh.read(), before + b"grew\n")
        self.assertFalse(os.path.lexists(old + ".gz"))
        self.assertEqual([n for n in os.listdir(self.archive) if ".tmp-" in n], [])
        self.assertTrue([r for r in main_log(self.e.home)
                         if r.get("action") == "error" and r.get("rule") == "audit-archive"])

    def test_a_killed_runs_half_copy_goes_and_nothing_else_does(self):
        left = self.audit_file("half.log.gz.tmp-123", b"half", 0)
        near = self.audit_file("half.log.gz.tmp-notes", b"mine", 9)
        rc, out = self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.lexists(left))
        self.assertTrue(os.path.exists(near))

    def test_a_compressed_log_goes_when_the_rotation_would_delete_a_log(self):
        """rotate.sh deletes *.log at -mtime +90 (91 whole days) and cannot see a .gz."""
        past = self.audit_file("a.2026-01-01.log.gz", b"past", 91.5)
        near = self.audit_file("b.2026-01-02.log.gz", b"near", 90.5)
        other = self.audit_file("notes.gz", b"mine", 400)
        link = os.path.join(self.archive, "c.log.gz")
        os.symlink(other, link)
        fresh = self.audit_file("d.log", b"line\n" * 100, 91.5)
        rc, out = self.run_janitor("--dry", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(past))
        rc, out = self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        self.assertEqual([os.path.lexists(p) for p in (past, near, other, link)],
                         [False, True, True, True])
        rows = [r for r in main_log(self.e.home)
                if r.get("rule") == "audit-archive" and r.get("action") == "delete"]
        self.assertEqual([(r["path"], r["bytes"]) for r in rows], [(past, 4)])
        # The compressed copy keeps the log's age, so it goes at the next run.
        self.assertTrue(os.path.exists(fresh + ".gz"))
        self.run_janitor("--apply", "--rules", "tmp-test-prefixes", "--json")
        self.assertFalse(os.path.lexists(fresh + ".gz"))

    def test_dry_mode_compresses_nothing(self):
        old = self.audit_file("dry.log", b"dry\n", 3)
        rc, out = self.run_janitor("--dry", "--rules", "tmp-test-prefixes", "--json")
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(old))
        self.assertFalse(os.path.lexists(old + ".gz"))
        self.assertEqual([n for n in os.listdir(self.archive) if ".tmp-" in n], [])


if __name__ == "__main__":
    unittest.main()

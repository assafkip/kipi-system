#!/usr/bin/env python3
"""disk_janitor.py: a file of a published Python package is not a secret (ASK-7562).

The case of 2026-12-23: a released 1.3 GB folder, one uv package cache, stayed on a full disk
because certifi's public cacert.pem ends in .pem. Every path is in a temp folder.
Run: python3 -m pytest <this file>
"""
import base64
import glob
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT  # noqa: E402
from test_disk_janitor_session_scratch import LaneCase, janitor_env  # noqa: E402

MB = 1024 * 1024
PEM = b"# public roots\n-----BEGIN CERTIFICATE-----\n"


def record_line(rel, data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return "%s,sha256=%s,%d\n" % (rel, digest, len(data))


class Packages(LaneCase):
    def package(self, site, files, name="certifi", version="2026.1.1", extra=()):
        """An installed package: its files and its RECORD, as pip and uv write them."""
        info = "%s-%s.dist-info" % (name, version)
        text = "".join(record_line(rel, data) for rel, data in files.items())
        for rel, data in files.items():
            self.write(os.path.join(site, rel), data)
        self.write(os.path.join(site, info, "RECORD"), (text + info + "/RECORD,,\n").encode())
        for rel, data in extra:
            self.write(os.path.join(site, info, rel), data)

    def cache(self, parent, bucket="pypi", archive="aaa"):
        """The archive folder of a uv cache, and uv's link to it. The bucket says where the
        package came from: "pypi", or "path" for a wheel of our own."""
        top = os.path.join(parent, "uv")
        site = os.path.join(top, "archive-v0", archive)
        os.makedirs(site)
        links = os.path.join(top, "wheels-v6", bucket, "certifi")
        os.makedirs(links, exist_ok=True)
        os.symlink(site, os.path.join(links, "2026.1.1-py3-none-any"))
        return site

    def run_released(self, lane):
        time.sleep(0.02)
        self.write(os.path.join(lane, ".scratch-released"), b"")
        env = dict(janitor_env(self.e), JANITOR_NOW=str(time.time()), JANITOR_FREE_GB="100",
                   JANITOR_LIVE="[]")
        r = subprocess.run([sys.executable, SCRIPT, "--floor-check", "--floor-gb", "5"],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.rows = []
        for path in glob.glob(os.path.join(self.e.home, ".config", "kipi", "disk-janitor*.log")):
            with open(path) as fh:
                self.rows += [json.loads(line) for line in fh]
        self.saved = {}
        for path in glob.glob(os.path.join(self.e.home, ".local", "state", "kipi",
                                           "worktree-salvage", "*.tar.gz")):
            with tarfile.open(path) as tf:
                for m in tf.getmembers():
                    if m.isfile():
                        self.saved[path, m.name] = tf.extractfile(m).read()

    def test_a_package_cache_from_the_index_goes_and_its_files_are_not_saved(self):
        lane = self.lane()
        big = os.urandom(2 * MB)
        self.package(self.cache(lane), {"certifi/cacert.pem": PEM, "certifi/big.so": big})
        self.run_released(lane)
        self.assertFalse(os.path.exists(lane), self.rows)
        names = [os.path.basename(name) for _, name in self.saved]
        self.assertEqual([n for n in names if n in ("cacert.pem", "big.so", "RECORD")], ["RECORD"])

    def test_a_copy_without_its_own_record_goes_when_the_macs_cache_knows_the_package(self):
        self.package(self.cache(os.path.join(self.e.home, ".cache")), {"certifi/cacert.pem": PEM})
        lane = self.lane()
        self.write(os.path.join(lane, "uv", "archive-v0", "bbb", "certifi", "cacert.pem"), PEM)
        self.run_released(lane)
        self.assertFalse(os.path.exists(lane), self.rows)
        self.assertNotIn(PEM, self.saved.values())

    def test_every_other_pem_stays(self):
        for label, rel, data in (
                ("beside the package's file", "certifi/mine.pem", b"a made-up key"),
                ("in a folder of its own", "keys/cacert.pem", b"a made-up key"),
                ("the package's file, changed", "certifi/cacert.pem", PEM + b"a made-up key")):
            with self.subTest(label):
                lane = self.lane("stay" + str(len(label)))
                site = self.cache(lane)
                self.package(site, {"certifi/cacert.pem": PEM})
                self.write(os.path.join(site, rel), data)
                self.run_released(lane)
                with open(os.path.join(site, rel), "rb") as fh:
                    self.assertEqual(fh.read(), data)
                self.assertIn("skip-secret", [r.get("tag") for r in self.rows], self.rows)
                self.assertNotIn(data, self.saved.values())

    def test_a_package_installed_from_a_folder_of_ours_proves_nothing(self):
        lane = self.lane()
        site = self.cache(lane)
        self.package(site, {"certifi/cacert.pem": PEM},
                     extra=[("direct_url.json", b'{"url": "file:///x"}')])
        self.run_released(lane)
        self.assertTrue(os.path.exists(os.path.join(site, "certifi", "cacert.pem")), self.rows)

    def test_what_nothing_proves_downloadable_is_saved_first(self):
        """A venv names no index, and uv links a wheel of our own from another folder."""
        for label in ("a venv", "a wheel of our own", "an archive nothing links"):
            with self.subTest(label):
                lane = self.lane(label.replace(" ", "-"))
                site = os.path.join(lane, ".venv", "lib", "site-packages")
                if label == "a wheel of our own":
                    site = self.cache(lane, bucket="path")
                elif label == "an archive nothing links":
                    site = os.path.join(os.path.dirname(self.cache(lane)), "bbb")
                code = b"code of " + label.encode()
                self.package(site, {"certifi/cacert.pem": PEM, "certifi/core.py": code})
                self.run_released(lane)
                self.assertFalse(os.path.exists(lane), self.rows)
                self.assertIn(code, self.saved.values())

    def test_a_changed_file_of_a_package_is_saved(self):
        lane = self.lane()
        site = self.cache(lane)
        self.package(site, {"certifi/core.py": b"published"})
        self.write(os.path.join(site, "certifi", "core.py"), b"our edit")
        self.run_released(lane)
        self.assertFalse(os.path.exists(lane), self.rows)
        self.assertIn(b"our edit", self.saved.values())
        self.assertNotIn(b"published", self.saved.values())

    def test_the_cleaner_of_finished_trees_asks_the_same(self):
        """worktree-reaper.py saves a finished review tree by itself and had its own refusal."""
        spec = importlib.util.spec_from_file_location(
            "reaper_for_packages", os.path.join(os.path.dirname(SCRIPT), "worktree-reaper.py"))
        reaper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reaper)
        for data, kept in ((PEM, False), (PEM + b"a made-up key", True)):
            lane = self.lane("tree%d" % kept)
            site = os.path.join(lane, ".venv", "lib", "site-packages")
            self.package(site, {"certifi/cacert.pem": PEM})
            self.write(os.path.join(site, "certifi", "cacert.pem"), data)
            seen = {}
            for root, _dirs, files in os.walk(lane):
                for name in files:
                    full = os.path.join(root, name)
                    seen[os.path.relpath(full, lane)] = os.lstat(full)
            if kept:
                with self.assertRaisesRegex(reaper.Keep, "cacert.pem"):
                    reaper._files_to_save(lane, None, None, seen)
            else:
                self.assertIn(".venv/lib/site-packages/certifi/cacert.pem",
                              reaper._files_to_save(lane, None, None, seen))

"""Exit for the salvage store: saves leave only when origin holds them, or when
they are old temp saves with nothing of git in them.

Every case uses a temp JANITOR_HOME and real git repos with a local bare origin.
The origin is reached as a GitHub remote through a core.sshCommand that points
at the bare repo, so _github_remotes sees GitHub and no network is used.
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disk_janitor_reclaim import SCRIPT, Env, age, git  # noqa: E402

SALVAGE = os.path.join(".local", "state", "kipi", "worktree-salvage")


def git_env(*args, cwd=None, env=None):
    full = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    if env:
        full.update(env)
    return subprocess.run(["git"] + list(args), cwd=cwd, check=True,
                          capture_output=True, text=True, env=full).stdout.strip()


def put(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def read_jsonl(path):
    try:
        with open(path) as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except OSError:
        return []


class SavesExit(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.td.cleanup)
        self.store = os.path.join(self.e.home, SALVAGE)
        os.makedirs(self.store, exist_ok=True)
        self.base = os.path.realpath(self.e.td.name)
        self.origin = None
        self.seed = None
        self.fleet = None

    def make_origin(self, files):
        self.origin = os.path.join(self.base, "origin.git")
        self.seed = os.path.join(self.base, "seed")
        subprocess.run(["git", "init", "-q", "--bare", self.origin], check=True)
        os.makedirs(self.seed)
        git("init", "-q", "-b", "main", cwd=self.seed)
        for rel, data in files.items():
            put(os.path.join(self.seed, rel), data)
        git("add", "-A", cwd=self.seed)
        git("commit", "-qm", "base", cwd=self.seed)
        git("remote", "add", "origin", self.origin, cwd=self.seed)
        git("push", "-q", "origin", "main", cwd=self.seed)
        self.fleet = os.path.join(self.e.home, "projects", "fleet")
        os.makedirs(os.path.dirname(self.fleet), exist_ok=True)
        git("clone", "-q", self.origin, self.fleet)
        git("remote", "set-url", "origin", "git@github.com:o/r.git", cwd=self.fleet)
        ssh = os.path.join(self.base, "ssh.sh")
        with open(ssh, "w") as fh:
            fh.write('#!/bin/sh\nexec "${2%%%% *}" \'%s\'\n' % self.origin)
        os.chmod(ssh, 0o755)
        git("config", "core.sshCommand", ssh, cwd=self.fleet)
        return self.fleet

    def env(self, **more):
        env = dict(os.environ, JANITOR_HOME=self.e.home,
                   JANITOR_TMPBASE=self.e.tmpbase, JANITOR_SYSTMP=self.e.systmp,
                   JANITOR_CLAUDETMP=self.e.claude, JANITOR_LIVE="[]",
                   JANITOR_NO_NOTIFY="1", JANITOR_FREE_GB="100",
                   JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1",
                   JANITOR_NOW=str(time.time()))
        env.update(more)
        return env

    def run_saves(self, apply=False, extra=()):
        argv = [sys.executable, SCRIPT, "--apply" if apply else "--dry",
                "--saves", "--json"] + list(extra)
        return subprocess.run(argv, capture_output=True, text=True,
                              env=self.env(), timeout=180)

    def run_daily(self):
        return subprocess.run([sys.executable, SCRIPT, "--apply", "--json"],
                              capture_output=True, text=True, env=self.env(),
                              timeout=180)

    def tar(self, name, files, dirs=()):
        path = os.path.join(self.store, name)
        with tarfile.open(path, "w:gz") as tf:
            for rel in dirs:
                info = tarfile.TarInfo(rel)
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tf.addfile(info)
            for rel, data in files.items():
                info = tarfile.TarInfo(rel)
                info.size = len(data)
                info.mode = 0o644
                tf.addfile(info, io.BytesIO(data))
        return path

    def row(self, **rec):
        with open(os.path.join(self.store, "salvage.jsonl"), "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    def rows(self):
        return read_jsonl(os.path.join(self.store, "salvage.jsonl"))

    def dropped_rows(self):
        return [r for r in self.rows() if "dropped" in r]

    def last(self, mode="saves"):
        return read_jsonl(os.path.join(self.e.home, ".config", "kipi",
                                       "disk-janitor-last-%s.log" % mode))

    def bundle(self, name, ref, cwd=None):
        path = os.path.join(self.store, name)
        git("bundle", "create", "-q", path, ref, cwd=cwd or self.fleet)
        return path

    def save_commit(self, name, ref, unique=False, email="kipi-salvage@localhost"):
        env = {"GIT_AUTHOR_NAME": "kipi-salvage", "GIT_AUTHOR_EMAIL": email,
               "GIT_COMMITTER_NAME": "kipi-salvage", "GIT_COMMITTER_EMAIL": email}
        if unique:
            index = os.path.join(self.base, "index-" + name)
            if os.path.exists(index):
                os.unlink(index)
            env["GIT_INDEX_FILE"] = index
            git_env("read-tree", "origin/main", cwd=self.fleet, env=env)
            put(os.path.join(self.fleet, "unique-in-commit.txt"), b"unique")
            git_env("add", "unique-in-commit.txt", cwd=self.fleet, env=env)
            tree = git_env("write-tree", cwd=self.fleet, env=env)
            os.unlink(os.path.join(self.fleet, "unique-in-commit.txt"))
        else:
            tree = git("rev-parse", "origin/main^{tree}", cwd=self.fleet)
        commit = git_env("commit-tree", tree, "-p", "origin/main", "-m",
                         "salvage", cwd=self.fleet, env=env)
        git("update-ref", ref, commit, cwd=self.fleet)
        return commit

    def test_archive_on_origin_is_dropped_and_row_written(self):
        self.make_origin({"a.txt": b"hello"})
        path = self.tar("scratch___private_tmp_case1-abc.tar.gz", {"a.txt": b"hello"})
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(path))
        rows = self.dropped_rows()
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["dropped"], [os.path.basename(path)])
        self.assertEqual(rows[0]["case"], "elsewhere")
        self.assertIn("bytes", rows[0])
        summary = json.loads(r.stdout)
        self.assertEqual(summary["saves"]["elsewhere"]["saves"], 1)

    def test_unique_archive_file_stays_and_is_listed_by_name(self):
        self.make_origin({"a.txt": b"hello"})
        path = self.tar("scratch___private_tmp_case2-abc.tar.gz",
                        {"a.txt": b"hello", "unique.txt": b"only here"})
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.dropped_rows(), [])
        kept = [x for x in self.last() if x.get("rule") == "saves"
                and x.get("path") == path and x.get("action") == "kept"]
        self.assertTrue(kept, self.last())
        self.assertIn("unique.txt", kept[0]["reason"])

    def test_deleted_branch_with_stale_remote_ref_stays(self):
        self.make_origin({"a.txt": b"hello"})
        git("checkout", "-qb", "feature", cwd=self.seed)
        put(os.path.join(self.seed, "only-feature.txt"), b"feature only")
        git("add", "-A", cwd=self.seed)
        git("commit", "-qm", "feature", cwd=self.seed)
        git("push", "-q", "origin", "feature", cwd=self.seed)
        git("fetch", "-q", "origin", cwd=self.fleet)
        self.assertTrue(git("rev-parse", "--verify", "refs/remotes/origin/feature",
                            cwd=self.fleet))
        git("branch", "-qD", "feature", cwd=self.origin)
        path = self.tar("scratch___private_tmp_case3-abc.tar.gz",
                        {"only-feature.txt": b"feature only"})
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))
        self.assertTrue(git("rev-parse", "--verify", "refs/remotes/origin/feature",
                            cwd=self.fleet))

    def test_bundle_real_commit_stays_then_drops_and_ref_is_gone(self):
        self.make_origin({"a.txt": b"hello"})
        put(os.path.join(self.fleet, "new.txt"), b"new commit")
        git("add", "-A", cwd=self.fleet)
        git("commit", "-qm", "unpushed", cwd=self.fleet)
        commit = git("rev-parse", "HEAD", cwd=self.fleet)
        ref = "refs/kipi-salvage/case4"
        git("update-ref", ref, commit, cwd=self.fleet)
        path = self.bundle("case4.bundle", ref)
        self.row(tree=self.fleet, commit=commit, ref=ref, bundle=path)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))
        self.assertTrue(git("rev-parse", "--verify", ref, cwd=self.fleet))
        git("push", "-q", "origin", "%s:refs/heads/case4" % commit, cwd=self.fleet)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(path))
        gone = subprocess.run(["git", "-C", self.fleet, "rev-parse", "--verify", ref],
                              capture_output=True, text=True)
        self.assertNotEqual(gone.returncode, 0, gone.stdout)

    def test_salvage_bundle_with_origin_files_drops(self):
        self.make_origin({"same.txt": b"same"})
        ref = "refs/kipi-salvage/salvage-ok"
        commit = self.save_commit("ok", ref)
        path = self.bundle("salvage-ok.bundle", ref)
        self.row(tree=self.fleet, commit=commit, ref=ref, bundle=path)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(path))
        gone = subprocess.run(["git", "-C", self.fleet, "rev-parse", "--verify", ref],
                              capture_output=True, text=True)
        self.assertNotEqual(gone.returncode, 0, gone.stdout)

    def test_salvage_bundle_with_unique_file_stays(self):
        self.make_origin({"same.txt": b"same"})
        ref = "refs/kipi-salvage/salvage-unique"
        commit = self.save_commit("unique", ref, unique=True)
        path = self.bundle("salvage-unique.bundle", ref)
        self.row(tree=self.fleet, commit=commit, ref=ref, bundle=path)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))

    def test_bundle_and_archive_from_one_row_are_kept_together(self):
        self.make_origin({"a.txt": b"hello"})
        ref = "refs/kipi-salvage/case6"
        git("update-ref", ref, "origin/main", cwd=self.fleet)
        bundle = self.bundle("case6.bundle", ref)
        archive = self.tar("case6-files.tar.gz", {"unique.txt": b"unique"})
        self.row(tree=self.fleet, commit=git("rev-parse", "origin/main", cwd=self.fleet),
                 ref=ref, bundle=bundle, files_tar=archive)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(bundle))
        self.assertTrue(os.path.exists(archive))

    def test_temp_archive_age_git_and_unknown_folder(self):
        unique = {"unique.txt": b"not on origin"}
        old = self.tar("scratch___private_tmp_case7-old.tar.gz", unique)
        age(old, 15 * 24)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(old))
        self.assertEqual(self.dropped_rows()[-1]["case"], "temp")

        young = self.tar("scratch___private_tmp_case7-young.tar.gz", unique)
        age(young, 13 * 24)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        self.assertTrue(os.path.exists(young))

        # Git data is an object, a pack or a bundle, wherever it lies. A test's empty repo has none.
        oid = "objects/ab/" + "c" * 38
        for n, name in enumerate((".git/" + oid, "r.git/" + oid, "x/" + oid, ".git/modules/s/" + oid,
                                  ".git/objects/pack/p.pack", ".git/objects/tmp_obj_a1", "a/b.bundle",
                                  ".git/lfs/objects/ab/cd/" + "e" * 64, "x/objects/ab/" + "c" * 62)):
            with self.subTest(name=name):
                with_git = self.tar("scratch___private_tmp_case7-git%d.tar.gz" % n, {name: b"g", "f.txt": b"x"})
                age(with_git, 15 * 24)
                self.assertEqual(self.run_saves(apply=True).returncode, 0)
                self.assertTrue(os.path.exists(with_git))
        no_object = self.tar("scratch___private_tmp_case7-empty.tar.gz",
                             {".git/HEAD": b"ref: refs/heads/main", ".git/config": b"[core]",
                              ".git/objects/info/alternates": b"/elsewhere", "o.git/HEAD": b"x",
                              "o.git/objects/info/packs": b"", "f.txt": b"x"},
                             dirs=(".git", ".git/objects", ".git/objects/info", ".git/objects/pack"))
        age(no_object, 13 * 24)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        self.assertTrue(os.path.exists(no_object))
        age(no_object, 15 * 24)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        self.assertFalse(os.path.exists(no_object))

        wt = os.path.join(self.e.tmpbase, "T", "real-wt")
        os.makedirs(os.path.dirname(wt), exist_ok=True)
        git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=self.e.repo)
        put(os.path.join(wt, "wt.txt"), b"worktree")
        tree_tar = os.path.join(self.store, "tree__real-wt-abc.tar.gz")
        with tarfile.open(tree_tar, "w:gz") as tf:
            tf.add(wt, arcname="wt")
        age(tree_tar, 15 * 24)
        self.row(tree=wt, files_tar=tree_tar)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        self.assertTrue(os.path.exists(tree_tar))

        # A saved work tree has no .git in its archive: only its name and row say what it was.
        tree_only = self.tar("tree___private_tmp_case7.tar.gz", unique)
        age(tree_only, 15 * 24)
        self.row(tree="/private/tmp/case7", files_tar=tree_only)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        self.assertTrue(os.path.exists(tree_only))

        orphan = self.tar("orphan__case7-abc.tar.gz", unique)
        age(orphan, 15 * 24)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        self.assertTrue(os.path.exists(orphan))

    def test_old_archive_from_a_non_temp_folder_stays(self):
        self.make_origin({"a.txt": b"hello"})
        path = self.tar("scratch___private_tmp_case7-home.tar.gz",
                        {"unique.txt": b"unique"})
        age(path, 15 * 24)
        self.row(tree=os.path.join(self.e.home, "projects", "fleet"),
                 files_tar=path)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))

    def test_damaged_archive_and_failed_fetch_stay(self):
        path = os.path.join(self.store, "broken.tar.gz")
        put(path, b"not a gzip")
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))

        self.make_origin({"a.txt": b"hello"})
        good = self.tar("scratch___private_tmp_case8-abc.tar.gz", {"a.txt": b"hello"})
        git("config", "core.sshCommand", os.path.join(self.base, "missing-ssh"),
            cwd=self.fleet)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(good))

    def snapshot(self):
        out = {}
        for name in sorted(os.listdir(self.store)):
            full = os.path.join(self.store, name)
            st = os.lstat(full)
            if os.path.isfile(full) and not os.path.islink(full):
                with open(full, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
            else:
                digest = None
            out[name] = (st.st_mode, st.st_size, st.st_mtime_ns, digest)
        return out

    def test_dry_saves_leaves_the_folder_byte_for_byte(self):
        self.make_origin({"a.txt": b"hello"})
        self.tar("scratch___private_tmp_case9-a.tar.gz", {"a.txt": b"hello"})
        self.tar("scratch___private_tmp_case9-b.tar.gz", {"unique.txt": b"unique"})
        self.row(files_tar=os.path.join(self.store,
                                       "scratch___private_tmp_case9-a.tar.gz"))
        before = self.snapshot()
        r = self.run_saves(apply=False)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_unwritable_salvage_log_deletes_nothing(self):
        self.make_origin({"a.txt": b"hello"})
        path = self.tar("scratch___private_tmp_case10-abc.tar.gz", {"a.txt": b"hello"})
        self.row(note="a valid row, then read-only")
        log = os.path.join(self.store, "salvage.jsonl")
        os.chmod(log, 0o444)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.path.exists(path))

    def test_the_daily_run_is_the_exit(self):
        """It waited for a first run by hand that nobody made, so no save ever went."""
        self.make_origin({"a.txt": b"hello"})
        path = self.tar("scratch___private_tmp_case11-abc.tar.gz", {"a.txt": b"hello"})
        r = self.run_daily()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.dropped_rows()[0]["dropped"], [os.path.basename(path)])

    def test_a_save_that_holds_only_the_names_stays(self):
        self.make_origin({"a.txt": b"hello"})
        source = os.path.join(self.e.tmpbase, "gone-without-a-save")
        paths = []
        for name, files in (("scratch___private_tmp_case15-a.tar.gz",
                             {".kipi-names.tsv": b"a.txt\t5\n"}),
                            ("scratch___private_tmp_case15-b.tar.gz", {})):
            paths.append(self.tar(name, files, dirs=("sub",)))
            self.row(dir=source, files_tar=paths[-1])
            age(paths[-1], 24 * 30)
        r = self.run_saves(apply=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual([os.path.exists(p) for p in paths], [True, True])
        reasons = [x.get("reason", "") for x in self.last() if x.get("action") == "kept"]
        self.assertEqual(len([x for x in reasons if "holds no file" in x]), 2, reasons)

    def test_a_save_that_only_would_go_is_not_counted_as_gone(self):
        self.make_origin({"a.txt": b"hello"})
        self.tar("scratch___private_tmp_case13-abc.tar.gz", {"a.txt": b"hello"})
        r = self.run_saves(apply=False)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        summary = json.JSONDecoder().raw_decode(r.stdout.lstrip())[0]
        self.assertEqual(list(summary["saves"]), ["would-drop elsewhere"])
        r = self.run_saves(apply=True)
        summary = json.JSONDecoder().raw_decode(r.stdout.lstrip())[0]
        self.assertEqual(list(summary["saves"]), ["elsewhere"])

    def test_a_run_of_the_saves_alone_says_nothing_of_junk_rules(self):
        self.make_origin({"a.txt": b"hello"})
        for free in ("1", "9"):         # under the hard floor, and between the two floors
            for argv, says in ((["--apply", "--saves"], False), (["--floor-check"], True)):
                r = subprocess.run([sys.executable, SCRIPT, "--floor-gb", "10"] + argv,
                                   capture_output=True, text=True,
                                   env=self.env(JANITOR_FREE_GB=free), timeout=180)
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                if not says:
                    self.assertNotIn("exhausted", r.stdout)
                elif free == "1":
                    self.assertIn("exhausted; see ~/.config/kipi/disk-janitor-last-floor.log",
                                  r.stdout)

    def test_other_runs_leave_the_daily_list_alone(self):
        self.make_origin({"a.txt": b"hello"})
        self.tar("scratch___private_tmp_case14-abc.tar.gz", {"a.txt": b"unique"})
        self.assertEqual(self.run_daily().returncode, 0)
        folder = os.path.join(self.e.home, ".config", "kipi")
        daily = os.path.join(folder, "disk-janitor-last-apply.log")
        with open(daily) as fh:
            before = fh.read()
        self.assertIn("case14", before)
        self.assertEqual(self.run_saves(apply=True).returncode, 0)
        r = subprocess.run([sys.executable, SCRIPT, "--floor-check", "--json"],
                           capture_output=True, text=True, env=self.env(JANITOR_FREE_GB="1"),
                           timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        with open(daily) as fh:
            self.assertEqual(fh.read(), before)
        for kind in ("saves", "floor"):
            self.assertTrue(os.path.exists(
                os.path.join(folder, "disk-janitor-last-%s.log" % kind)), kind)

    def test_floor_run_does_not_touch_saves(self):
        self.make_origin({"a.txt": b"hello"})
        path = self.tar("scratch___private_tmp_case12-abc.tar.gz", {"a.txt": b"hello"})
        env = self.env(JANITOR_FREE_GB="1")
        r = subprocess.run([sys.executable, SCRIPT, "--floor-check", "--json"],
                           capture_output=True, text=True, env=env, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        summary = json.JSONDecoder().raw_decode(r.stdout.lstrip())[0]
        self.assertEqual(summary["trigger"], "floor")
        self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
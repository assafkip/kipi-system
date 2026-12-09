"""Resolver for the fleet registry (ASK-2860). Fixture trees only, never the live file."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import kipi_registry as kr  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)
        self.root = self.tmp / "root"
        self.root.mkdir()
        self.home = self.tmp / "home"
        (self.home / ".config" / "kipi").mkdir(parents=True)
        self.live = self.home / ".config" / "kipi" / kr.NAME
        self._env = dict(os.environ)
        os.environ["HOME"] = str(self.home)
        os.environ.pop("KIPI_REGISTRY", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)


class T(Base):
    def test_env_wins_over_root_and_live(self):
        (self.root / kr.NAME).write_text("{}")
        self.live.write_text("{}")
        os.environ["KIPI_REGISTRY"] = "/x/override.json"
        self.assertEqual(kr.resolve(self.root), "/x/override.json")

    def test_root_file_beats_live(self):
        (self.root / kr.NAME).write_text("{}")
        self.live.write_text("{}")
        self.assertEqual(kr.resolve(self.root), str(self.root / kr.NAME))

    def test_worktree_without_root_file_reaches_live_copy(self):
        (self.root / kr.EXAMPLE).write_text("{}")
        self.live.write_text("{}")
        self.assertEqual(kr.resolve(self.root), str(self.live))

    def test_dangling_root_symlink_falls_through_to_live(self):
        os.symlink(self.tmp / "gone.json", self.root / kr.NAME)
        (self.root / kr.EXAMPLE).write_text("{}")
        self.live.write_text("{}")
        self.assertEqual(kr.resolve(self.root), str(self.live))

    def test_nothing_anywhere_is_none(self):
        self.assertIsNone(kr.resolve(self.root))

    def test_example_is_marker_not_data(self):
        (self.root / kr.EXAMPLE).write_text("{}")
        self.assertTrue(kr.is_skeleton(self.root))
        self.assertIsNone(kr.resolve(self.root))

    def test_instance_tree_never_reaches_the_fleet_registry(self):
        # An instance, or a fixture built without the example, has no marker.
        # Falling through to the live file would hand it the whole fleet.
        self.live.write_text("{}")
        self.assertIsNone(kr.resolve(self.root))

    def test_empty_tree_is_not_skeleton(self):
        self.assertFalse(kr.is_skeleton(self.root))

    def test_cli_exit_codes(self):
        cmd = [sys.executable, str(SCRIPTS / "kipi_registry.py"), str(self.root)]
        env = dict(os.environ)
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1)
        (self.root / kr.EXAMPLE).write_text("{}")
        self.live.write_text("{}")
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, str(self.live)))


class Wired(Base):
    """The repointed reader and the marker site, against fixtures (ASK-2860)."""

    def test_linear_registry_default_reaches_live_copy_from_a_worktree(self):
        import linear_registry
        os.environ.pop("KIPI_TEST", None)
        self.live.write_text("{}")
        # Fixture tree: marker only, no root file, like any worktree. Never the
        # ambient checkout, which may legitimately hold the shared-checkout symlink.
        fake_scripts = self.root / "q-system" / ".q-system" / "scripts"
        fake_scripts.mkdir(parents=True)
        (self.root / kr.EXAMPLE).write_text("{}")
        for mod in ("linear_registry.py", "kipi_registry.py"):
            shutil.copy(SCRIPTS / mod, fake_scripts / mod)
        spec = importlib.util.spec_from_file_location("lr_fixture", fake_scripts / "linear_registry.py")
        lr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lr)
        self.assertEqual(lr.default_registry_path(), os.path.realpath(self.live))

    def test_capability_gate_reads_example_as_skeleton_marker(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("cg", SCRIPTS / "capability-gate.py")
        cg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cg)
        errors = []
        self.assertEqual(cg.detect_mode(self.root, errors), "instance")
        (self.root / kr.EXAMPLE).write_text("{}")
        self.assertEqual(cg.detect_mode(self.root, errors), "skeleton")
        self.assertEqual(errors, [])

    def _load(self, name):
        import importlib.util
        spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / name)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_fleet_repos_raises_when_the_registry_is_unresolved(self):
        fh = self._load("fleet-health-daily.py")
        fh.REPO_ROOT = self.root  # no marker, no registry: nothing resolves
        with self.assertRaises(RuntimeError):
            fh.fleet_repos()
        # an explicit registry argument keeps the tolerant behaviour
        self.assertEqual(fh.fleet_repos(self.root / "none.json"), [self.root])

    def test_every_resolver_import_is_guarded(self):
        # The mutation fixtures copy scripts ALONE into a scratch dir. An unguarded
        # `import kipi_registry` killed three declared test files at import time.
        # Checked on the AST so the property is the guard itself, not a run that
        # may fail for an unrelated missing sibling.
        import ast
        bad = []
        repo = SCRIPTS.parents[2]
        # Every tracked non-test python file: it can be loaded outside its own tree.
        tracked = subprocess.run(["git", "ls-files", "*.py"], cwd=repo, capture_output=True,
                                 text=True, check=True).stdout.split()
        files = [repo / f for f in tracked
                 if not any(part in ("test", "tests") for part in Path(f).parts)]
        for path in files:
            if path.name == "kipi_registry.py" or path.name.startswith("test") \
                    or not path.is_file():
                continue
            tree = ast.parse(path.read_text())
            guarded = {id(n) for t in ast.walk(tree) if isinstance(t, ast.Try)
                       and any(any(isinstance(x, ast.Name) and x.id in ("ImportError", "ModuleNotFoundError")
                               for x in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]))
                           for h in t.handlers)
                       for n in ast.walk(ast.Module(body=t.body, type_ignores=[]))}
            for node in ast.walk(tree):
                hit = (isinstance(node, ast.Import) and any(a.name == "kipi_registry" for a in node.names)) \
                    or (isinstance(node, ast.ImportFrom) and node.module == "kipi_registry")
                if hit and id(node) not in guarded:
                    bad.append(path.name)
        self.assertEqual(bad, [])



class ShellReaders(Base):
    # Codex P2 x2 on #1071: `kipi list|linear map` and kipi-promote.sh's skeleton
    # lookup opened <root>/instance-registry.json directly, so with the file
    # untracked they died on FileNotFoundError / "cannot resolve the skeleton".
    # Runs the real entry points against a live-only registry in a temp HOME.
    def _env_run(self, *argv):
        repo = SCRIPTS.parents[2]
        env = dict(os.environ, HOME=str(self.home), KIPI_HOME=str(repo))
        env.pop("KIPI_PROMOTE_SKELETON", None)
        return subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True)

    def test_kipi_list_reads_the_live_registry(self):
        repo = SCRIPTS.parents[2]
        self.live.write_text('{"instances":[{"name":"zz-fixture","path":"/p"}]}')
        r = self._env_run("bash", str(repo / "kipi"), "list")
        self.assertIn("zz-fixture", r.stdout, r.stderr)

    def test_promote_finds_the_skeleton_through_the_resolver(self):
        repo = SCRIPTS.parents[2]
        self.live.write_text('{"skeleton":{"path":"%s"},"instances":[]}' % repo)
        r = self._env_run("bash", str(repo / "kipi-promote.sh"), "--candidates")
        self.assertNotIn("cannot resolve the skeleton", r.stderr)


class NoRootCopyTracked(unittest.TestCase):
    # F9 (review r2): `git add -f` could re-publish the live registry and no checker
    # watched for it. The tracked example is the only registry file allowed.
    def test_live_registry_is_not_tracked(self):
        repo = SCRIPTS.parents[2]
        r = subprocess.run(["git", "ls-files", kr.NAME], cwd=repo, capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("not a git checkout")
        self.assertEqual(r.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()

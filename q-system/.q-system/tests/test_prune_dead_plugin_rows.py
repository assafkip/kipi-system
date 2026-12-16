#!/usr/bin/env python3
"""Pins prune-dead-plugin-rows.py (ASK-570).

Reproducer for the ticket: 704 of the 733 stale `@kipi` rows in
installed_plugins.json on 2026-12-15 pointed at a `projectPath` that no longer
existed (reaped worktrees), so no `claude plugin update --scope project` could
reach them and runtime-plugin-freshness.py could never go green.

What is pinned: ONLY a row whose scope-bearing `projectPath` is absent from disk
is removed; a live path, a user-scope row and a foreign marketplace are never
touched; the default run writes nothing; a malformed registry exits 2.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "prune-dead-plugin-rows.py"


def _load():
    spec = importlib.util.spec_from_file_location("prune_dead_plugin_rows", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PruneCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.root = self.home / ".claude" / "plugins"
        (self.root / "marketplaces" / "kipi").mkdir(parents=True)
        self.live = Path(self.tmp.name) / "live-project"
        self.live.mkdir()
        self.dead = Path(self.tmp.name) / "reaped-worktree"  # never created
        self.registry = self.root / "installed_plugins.json"
        self.mod = _load()

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, plugins: dict):
        self.registry.write_text(json.dumps({"version": 2, "plugins": plugins}, indent=2))

    def _rows(self, key: str) -> list[dict]:
        return json.loads(self.registry.read_text())["plugins"].get(key, [])

    def _run(self, *extra: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["KIPI_NEW_SETUP_HOME"] = str(self.home)
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--plugin-root", str(self.root), *extra],
            capture_output=True, text=True, env=env, timeout=60,
        )

    # --- the reproducer -------------------------------------------------

    def test_dead_path_row_is_removed_and_live_row_is_kept(self):
        self._write({"kipi-core@kipi": [
            {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"},
            {"scope": "project", "projectPath": str(self.live), "version": "1.5.15"},
        ]})
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        kept = self._rows("kipi-core@kipi")
        self.assertEqual([row["projectPath"] for row in kept], [str(self.live)],
                         f"stdout={r.stdout} stderr={r.stderr}")

    def test_user_scope_row_without_a_project_path_is_kept(self):
        self._write({"kipi-core@kipi": [{"scope": "user", "version": "1.13.121"}]})
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self._rows("kipi-core@kipi")), 1)

    def test_a_foreign_marketplace_is_not_touched(self):
        self._write({
            "kipi-core@kipi": [
                {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"}],
            "codex@openai-codex": [
                {"scope": "project", "projectPath": str(self.dead), "version": "1.0.3"}],
        })
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._rows("kipi-core@kipi"), [])
        self.assertEqual(len(self._rows("codex@openai-codex")), 1)

    def test_default_run_reports_and_writes_nothing(self):
        plugins = {"kipi-core@kipi": [
            {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"}]}
        self._write(plugins)
        before = self.registry.read_text()
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.registry.read_text(), before)
        self.assertIn("DEAD", r.stdout)
        self.assertIn("--apply", r.stdout)

    def test_apply_leaves_a_backup_of_the_previous_registry(self):
        self._write({"kipi-core@kipi": [
            {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"}]})
        before = self.registry.read_text()
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        backups = sorted(self.root.glob("installed_plugins.json.bak-*"))
        self.assertEqual(len(backups), 1, f"backups={backups} stdout={r.stdout}")
        self.assertEqual(backups[0].read_text(), before)

    def test_nothing_dead_is_a_quiet_pass_that_still_prints(self):
        self._write({"kipi-core@kipi": [{"scope": "user", "version": "1.13.121"}]})
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no dead", r.stdout.lower())

    def test_an_empty_plugin_key_is_dropped_rather_than_left_as_a_husk(self):
        self._write({"kipi-core@kipi": [
            {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"}]})
        self._run("--apply")
        self.assertNotIn("kipi-core@kipi", json.loads(self.registry.read_text())["plugins"])

    # --- refusals -------------------------------------------------------

    def test_malformed_registry_exits_2_and_writes_nothing(self):
        self.registry.write_text("{not json")
        r = self._run("--apply")
        self.assertEqual(r.returncode, 2, f"stdout={r.stdout} stderr={r.stderr}")
        self.assertEqual(self.registry.read_text(), "{not json")

    def test_a_registry_without_a_plugins_object_exits_2(self):
        self.registry.write_text(json.dumps({"version": 2}))
        r = self._run("--apply")
        self.assertEqual(r.returncode, 2, f"stdout={r.stdout} stderr={r.stderr}")

    def test_missing_registry_is_a_printed_skip_not_a_silent_pass(self):
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SKIP", r.stdout)

    def test_a_row_that_is_not_a_dict_is_left_alone(self):
        self._write({"kipi-core@kipi": ["junk", {
            "scope": "project", "projectPath": str(self.dead), "version": "1.5.15"}]})
        r = self._run("--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self._rows("kipi-core@kipi"), ["junk"])

    # --- the chokepoint -------------------------------------------------

    def test_the_writer_takes_the_shared_refresh_lock(self):
        """One writer for installed_plugins.json: new-setup-check.py:204 and
        plugin-follow.py:107 take the same lock, so a prune can never land while
        a `claude plugin` refresh is rewriting the file."""
        import fcntl

        self._write({"kipi-core@kipi": [
            {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"}]})
        lock_path = self.home / ".local" / "state" / "kipi" / "new-setup-refresh.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "w") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            r = self._run("--apply", "--lock-wait", "1")
        self.assertEqual(r.returncode, 1, f"stdout={r.stdout} stderr={r.stderr}")
        self.assertIn("lock", (r.stdout + r.stderr).lower())
        self.assertEqual(len(self._rows("kipi-core@kipi")), 1, "pruned while the lock was held")

    def test_prune_rows_is_pure_and_reports_what_it_would_drop(self):
        plugins = {"kipi-core@kipi": [
            {"scope": "project", "projectPath": str(self.dead), "version": "1.5.15"},
            {"scope": "user", "version": "1.13.121"},
        ]}
        dead = self.mod.dead_rows(plugins, "kipi")
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0][1]["projectPath"], str(self.dead))
        self.assertEqual(len(plugins["kipi-core@kipi"]), 2, "dead_rows mutated its input")


if __name__ == "__main__":
    unittest.main(verbosity=2)

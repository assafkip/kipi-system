#!/usr/bin/env python3
"""Drop installed_plugins.json rows whose project directory is gone (ASK-570).

Scar, measured 2026-12-15: `~/.claude/plugins/installed_plugins.json` held 741
`@kipi` rows, 733 of them behind the marketplace, and 704 of THOSE pointed at a
`projectPath` that no longer exists -- worktrees under `~/.config/kipi/worktrees/`
and review trees that `worktree-reaper` removed. Claude Code writes one row per
project scope and never removes it, so an ephemeral worktree leaves a permanent
row. `claude plugin update --scope project` runs from the project's own directory
(new-setup-check.py:_fix_command, ASK-7011), so a deleted directory is
unreachable: the CLI alone can never move those rows, and
`runtime-plugin-freshness.py` -- which counts rows, not live installs -- stayed
RED from August to December no matter how often the live scopes were refreshed.

This script removes rows, never rewrites them. A row goes only when it names a
`projectPath` and that path is absent from disk. A `scope=user` row, a row on a
live path, a row from another marketplace and a row that is not a dict are all
left exactly as they were.

It takes the same `new-setup-refresh.lock` that `new-setup-check.py:204` and
`plugin-follow.py:107` take, because installed_plugins.json has ONE writer at a
time: a prune landing mid-`claude plugin update` would drop whichever of the two
writes lost the race.

Exit 0 = reported, or applied. Exit 1 = could not take the lock. Exit 2 = the
registry is malformed (nothing is written).

Env (tests): KIPI_NEW_SETUP_HOME overrides the home the lock lives under.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path(os.environ.get("KIPI_NEW_SETUP_HOME") or Path.home())
DEFAULT_PLUGIN_ROOT = Path.home() / ".claude" / "plugins"
LOCK_NAME = "new-setup-refresh.lock"
DEFAULT_LOCK_WAIT_S = 30.0


def dead_rows(plugins: dict, marketplace: str) -> list[tuple[str, dict]]:
    """(registry key, row) for every row of this marketplace on a missing path.

    Pure: it reads `plugins` and never mutates it, so a caller can report first
    and apply second from the same object.
    """
    suffix = "@" + marketplace
    out: list[tuple[str, dict]] = []
    for key, entries in sorted(plugins.items()):
        if not key.endswith(suffix) or not isinstance(entries, list):
            continue
        for row in entries:
            if not isinstance(row, dict):
                continue
            path = row.get("projectPath")
            if not path:
                continue
            if not os.path.isdir(os.path.expanduser(str(path))):
                out.append((key, row))
    return out


def without_dead(plugins: dict, dead: list[tuple[str, dict]]) -> dict:
    """A copy of `plugins` with `dead` removed and emptied keys dropped."""
    drop_by_key: dict[str, list[int]] = {}
    for key, row in dead:
        drop_by_key.setdefault(key, []).append(id(row))
    out: dict = {}
    for key, entries in plugins.items():
        if key not in drop_by_key:
            out[key] = entries
            continue
        kept = [row for row in entries if id(row) not in drop_by_key[key]]
        if kept:
            out[key] = kept
    return out


def _describe(key: str, row: dict) -> str:
    return "  DEAD   {:28} scope={:8} version={:10} path={}".format(
        key, str(row.get("scope", "?")), str(row.get("version", "?")),
        row.get("projectPath"))


def _take_lock(wait_s: float):
    """The shared one-writer lock, or None when another refresh holds it."""
    state = HOME / ".local" / "state" / "kipi"
    state.mkdir(parents=True, exist_ok=True)
    handle = open(state / LOCK_NAME, "w")
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except BlockingIOError:
            if time.monotonic() >= deadline:
                handle.close()
                return None
            time.sleep(0.25)


def _write_registry(registry: Path, data: dict) -> Path:
    """Back the registry up, then replace it atomically."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = registry.with_name(registry.name + ".bak-" + stamp)
    backup.write_text(registry.read_text())
    tmp = registry.with_name(registry.name + ".tmp-" + stamp)
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, registry)
    return backup


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Drop installed_plugins.json rows whose project directory is gone.")
    ap.add_argument("--plugin-root", default=str(DEFAULT_PLUGIN_ROOT),
                    help="Claude Code plugin root (default: ~/.claude/plugins)")
    ap.add_argument("--marketplace-name", default="kipi",
                    help="only rows keyed <plugin>@<name> are considered (default: kipi)")
    ap.add_argument("--apply", action="store_true",
                    help="write the registry; without it the run only reports")
    ap.add_argument("--lock-wait", type=float, default=DEFAULT_LOCK_WAIT_S,
                    help="seconds to wait for the shared refresh lock (default: 30)")
    args = ap.parse_args(argv)

    registry = Path(args.plugin_root).expanduser() / "installed_plugins.json"

    # Printed, never silent: a check that goes quiet because its dependency
    # vanished is indistinguishable from one that passed
    # (runtime-plugin-freshness.py made the same call).
    if not registry.is_file():
        print(f"SKIP: no plugin registry at {registry}")
        return 0

    try:
        data = json.loads(registry.read_text())
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"ERROR: installed_plugins.json unreadable ({registry}): {exc}\n")
        return 2
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        sys.stderr.write(
            f"ERROR: installed_plugins.json has no 'plugins' object ({registry})\n")
        return 2

    dead = dead_rows(plugins, args.marketplace_name)
    if not dead:
        print(f"PASS: no dead '{args.marketplace_name}' rows in {registry}")
        return 0

    for key, row in dead:
        print(_describe(key, row))
    total = sum(len(v) for v in plugins.values() if isinstance(v, list))
    print(f"\n{len(dead)} dead row(s) of {total} across all marketplaces "
          f"(marketplace='{args.marketplace_name}')")

    if not args.apply:
        print("Reported only. Re-run with --apply to remove them.")
        return 0

    lock = _take_lock(args.lock_wait)
    if lock is None:
        sys.stderr.write(
            f"ERROR: another plugin refresh holds the {LOCK_NAME} lock; nothing written\n")
        return 1
    try:
        # Re-read under the lock: a `claude plugin` refresh may have rewritten the
        # file between the report above and this write.
        try:
            data = json.loads(registry.read_text())
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"ERROR: installed_plugins.json unreadable under the lock: {exc}\n")
            return 2
        plugins = data.get("plugins")
        if not isinstance(plugins, dict):
            sys.stderr.write("ERROR: installed_plugins.json has no 'plugins' object\n")
            return 2
        dead = dead_rows(plugins, args.marketplace_name)
        if not dead:
            print("PASS: a concurrent refresh already removed them")
            return 0
        data["plugins"] = without_dead(plugins, dead)
        backup = _write_registry(registry, data)
    finally:
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()

    left = sum(len(v) for v in data["plugins"].values() if isinstance(v, list))
    print(f"\nRemoved {len(dead)} dead row(s); {left} row(s) remain. Backup: {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Reconcile the `@kipi` rows of installed_plugins.json (ASK-570).

Two halves, because dropping dead rows alone left the checker RED:
  1. a row whose `projectPath` is GONE is REMOVED (the original scar below);
  2. a row whose `projectPath` is LIVE but whose version is behind the
     marketplace is REFRESHED to the marketplace version (`--no-refresh-live`
     turns this half off).

Scar for half 2, measured 2026-12-16 right after the first drain: 13 kipi-core
project rows stayed STALE at 1.13.46 / 1.13.65 / 1.13.83 against marketplace
1.13.121, and every one of them named a worktree that still existed, so half 1
never looked at them. Nothing else moves them either: `claude plugin update
<p>@kipi --scope project` exits 0 printing "already at the latest version" and
leaves the row where it is (no --force), `plugin-follow.py` moves user scope
only, and `new-setup-check.py`'s FIX_NOW list covers prd-os and kipi-dsse.
Layer 2 is `cache/<mp>/<plugin>/<version>` and the row's `installPath` is what
Claude loads, so a row left at 1.13.83 means a session opened in that worktree
really does load 1.13.83. Refreshing the row is the install, not cosmetics.

The refresh NEVER invents a target. It copies `version`, `installPath` and
`gitCommitSha` from a REFERENCE row: another row of the same plugin already at
the marketplace version whose `installPath` is a real directory AND whose
manifest there reports that same version. No reference, no refresh, and the run
says which row it skipped and why. Identity fields (`scope`, `projectPath`,
`installedAt`, `entryDeclarations`) are never rewritten.

The filename stays `prune-dead-plugin-rows.py` even though the script now does
both halves: renaming it would churn worktree-reaper.py's PRUNE constant, its
test's basename assertion and the capability manifest for no behaviour. Decided
2026-12-16, Sana (iteration-speed rule 10).

Original scar, the dead-row half:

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
import importlib.util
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


FRESHNESS = Path(__file__).resolve().parent / "runtime-plugin-freshness.py"


def marketplace_versions(marketplace: Path) -> dict[str, str]:
    """plugin name -> merged version, through the CHECKER's own reader.

    Imported rather than reimplemented: runtime-plugin-freshness.py is the
    consumer this refresh exists to turn green, and two readers of the same
    plugin manifests would be two definitions of "the merged version". A reader
    that drifts from the checker would refresh rows to a version the checker
    still calls stale.
    """
    spec = importlib.util.spec_from_file_location("runtime_plugin_freshness", FRESHNESS)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load the freshness reader at {FRESHNESS}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.marketplace_versions(marketplace)


def stale_live_rows(plugins: dict, marketplace: str,
                    want: dict[str, str]) -> list[tuple[str, dict, str]]:
    """(key, row, target version) for rows on a LIVE path behind `want`.

    Pure: reads `plugins` and never mutates it. A row with no `projectPath`
    (scope=user) is out of scope here -- plugin-follow.py owns that one and
    takes the same lock. A plugin absent from `want` is one the marketplace no
    longer ships, which the checker reports as a note and not as staleness.
    """
    suffix = "@" + marketplace
    out: list[tuple[str, dict, str]] = []
    for key, entries in sorted(plugins.items()):
        if not key.endswith(suffix) or not isinstance(entries, list):
            continue
        target = want.get(key[: -len(suffix)])
        if not target:
            continue
        for row in entries:
            if not isinstance(row, dict):
                continue
            path = row.get("projectPath")
            if not path or not os.path.isdir(os.path.expanduser(str(path))):
                continue
            if str(row.get("version")) != target:
                out.append((key, row, target))
    return out


def reference_row(entries: list, target: str) -> dict | None:
    """A row of this plugin already at `target` whose install is really there.

    Verified against a copy with a negative self-test: the candidate's
    `installPath` must exist AND the plugin manifest inside it must report
    `target`. A cache directory that exists but holds other code is not a
    reference -- pointing a live project at it would be a silent downgrade.
    """
    for row in entries:
        if not isinstance(row, dict) or str(row.get("version")) != target:
            continue
        install = row.get("installPath")
        if not install:
            continue
        manifest = Path(os.path.expanduser(str(install))) / ".claude-plugin" / "plugin.json"
        if not manifest.is_file():
            continue
        try:
            if str(json.loads(manifest.read_text()).get("version")) == target:
                return row
        except (OSError, ValueError):
            continue
    return None


def refreshed(row: dict, ref: dict) -> dict:
    """A copy of `row` carrying `ref`'s version-identifying fields."""
    out = dict(row)
    out["version"] = ref["version"]
    out["installPath"] = ref["installPath"]
    if "gitCommitSha" in ref:
        out["gitCommitSha"] = ref["gitCommitSha"]
    out["lastUpdated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return out


def apply_refresh(plugins: dict, stale: list[tuple[str, dict, str]]) -> tuple[dict, int, list[str]]:
    """(new plugins object, rows refreshed, one skip line per row left alone)."""
    out = {key: list(entries) if isinstance(entries, list) else entries
           for key, entries in plugins.items()}
    done = 0
    skipped: list[str] = []
    for key, row, target in stale:
        ref = reference_row(plugins.get(key) or [], target)
        if ref is None:
            skipped.append(
                f"  SKIP   {key:28} {row.get('version')} -> {target}: no reference row "
                f"already on {target} with a real install ({row.get('projectPath')})")
            continue
        entries = out[key]
        for i, candidate in enumerate(entries):
            if candidate is row:
                entries[i] = refreshed(row, ref)
                done += 1
                break
    return out, done, skipped


def _describe_stale(key: str, row: dict, target: str) -> str:
    return "  STALE  {:28} scope={:8} {} -> {}  path={}".format(
        key, str(row.get("scope", "?")), str(row.get("version", "?")), target,
        row.get("projectPath"))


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


def _read_plugins(registry: Path) -> tuple[dict | None, dict | None]:
    """(whole registry, its plugins object), or (None, None) when malformed."""
    try:
        data = json.loads(registry.read_text())
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"ERROR: installed_plugins.json unreadable ({registry}): {exc}\n")
        return None, None
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        sys.stderr.write(
            f"ERROR: installed_plugins.json has no 'plugins' object ({registry})\n")
        return None, None
    return data, plugins


def _wanted_versions(plugin_root: Path, name: str, enabled: bool) -> dict[str, str]:
    """The merged version per plugin, or {} with a printed reason."""
    if not enabled:
        print("Refresh of live rows is off (--no-refresh-live).")
        return {}
    marketplace = plugin_root / "marketplaces" / name
    if not marketplace.is_dir():
        print(f"SKIP refresh: marketplace '{name}' not installed at {marketplace}")
        return {}
    try:
        return marketplace_versions(marketplace)
    except ValueError as exc:
        print(f"SKIP refresh: {exc}")
        return {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Reconcile the @kipi rows of installed_plugins.json: drop rows whose "
                    "project directory is gone, refresh live rows behind the marketplace.")
    ap.add_argument("--plugin-root", default=str(DEFAULT_PLUGIN_ROOT),
                    help="Claude Code plugin root (default: ~/.claude/plugins)")
    ap.add_argument("--marketplace-name", default="kipi",
                    help="only rows keyed <plugin>@<name> are considered (default: kipi)")
    ap.add_argument("--apply", action="store_true",
                    help="write the registry; without it the run only reports")
    ap.add_argument("--no-refresh-live", action="store_true",
                    help="only drop dead rows; leave live rows behind the marketplace alone")
    ap.add_argument("--lock-wait", type=float, default=DEFAULT_LOCK_WAIT_S,
                    help="seconds to wait for the shared refresh lock (default: 30)")
    args = ap.parse_args(argv)

    plugin_root = Path(args.plugin_root).expanduser()
    registry = plugin_root / "installed_plugins.json"

    # Printed, never silent: a check that goes quiet because its dependency
    # vanished is indistinguishable from one that passed
    # (runtime-plugin-freshness.py made the same call).
    if not registry.is_file():
        print(f"SKIP: no plugin registry at {registry}")
        return 0

    data, plugins = _read_plugins(registry)
    if plugins is None:
        return 2

    want = _wanted_versions(plugin_root, args.marketplace_name, not args.no_refresh_live)
    dead = dead_rows(plugins, args.marketplace_name)
    stale = stale_live_rows(plugins, args.marketplace_name, want)

    for key, row in dead:
        print(_describe(key, row))
    for key, row, target in stale:
        print(_describe_stale(key, row, target))
    total = sum(len(v) for v in plugins.values() if isinstance(v, list))
    print(f"\n{len(dead)} dead and {len(stale)} stale-live row(s) of {total} "
          f"across all marketplaces (marketplace='{args.marketplace_name}')")

    if not dead and not stale:
        print(f"reconcile: removed=0 refreshed=0 skipped=0 apply={args.apply} "
              f"PASS: no dead or stale-live '{args.marketplace_name}' rows in {registry}")
        return 0

    if not args.apply:
        print(f"reconcile: removed=0 refreshed=0 skipped=0 apply=False "
              f"(would remove {len(dead)}, refresh up to {len(stale)}; re-run with --apply)")
        return 0

    lock = _take_lock(args.lock_wait)
    if lock is None:
        sys.stderr.write(
            f"ERROR: another plugin refresh holds the {LOCK_NAME} lock; nothing written\n")
        return 1
    try:
        # Re-read under the lock: a `claude plugin` refresh may have rewritten the
        # file between the report above and this write.
        data, plugins = _read_plugins(registry)
        if plugins is None:
            return 2
        dead = dead_rows(plugins, args.marketplace_name)
        stale = stale_live_rows(plugins, args.marketplace_name, want)
        if not dead and not stale:
            print(f"reconcile: removed=0 refreshed=0 skipped=0 apply=True "
                  "PASS: a concurrent refresh already handled them")
            return 0
        pruned = without_dead(plugins, dead)
        # Refresh AFTER the prune so a row that is both dead and stale is removed
        # once, never refreshed into a directory that no longer exists.
        stale = [t for t in stale if any(t[1] is row for row in pruned.get(t[0], []))]
        data["plugins"], done, skipped = apply_refresh(pruned, stale)
        backup = _write_registry(registry, data)
    finally:
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()

    for line in skipped:
        print(line)
    left = sum(len(v) for v in data["plugins"].values() if isinstance(v, list))
    print(f"reconcile: removed={len(dead)} refreshed={done} skipped={len(skipped)} "
          f"apply=True {left} row(s) remain. Backup: {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

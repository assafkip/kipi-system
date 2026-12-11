#!/usr/bin/env python3
"""new-setup-check.py -- is each repo on the new DSSE/PRD setup? PASS or FAIL per piece (ASK-6893).

WHY. Founder 2026-12-11: "we cannot have the old setup running anymore" and
"Putting it in a memory note is a waste of time." Ticket work kept starting in
repos still on the old setup, so the setup is checked by this script, and the
refusals (Agent hook, worker pick, reviewer, verify.sh) call it.

Pieces, per repo (instance-registry.json: skeleton, every instance with a path,
and chief from learning_sources):
  exec-ticket-gate  exec_ticket_gate.py is wired in the user-global settings or
                    the repo's own .claude/settings.json (ASK-6861)
  reviewer          the repo's pr-verdict-lib.sh blocks an in-diff major on every
                    round, last included (ASK-6892)
  selector          the repo's verify.sh grades a main merge on the branch's own
                    diff only (ASK-6892)
  fix-now           the prd-os and kipi-dsse copies Claude LOADS in that repo refuse
                    an in-diff finding (installed_plugins.json: the repo's
                    project-scope row, else the user-scope row -> cache path)
  plugin-versions   loaded prd-os and kipi-dsse are at least the skeleton's version

Each piece is a marker string in the file that carries the behaviour. A marker
proves the bytes are there, not that a hook fires; the refusal tests prove that.

Exit 0 all PASS, 1 any FAIL, 2 bad input.
  --repo PATH  check only the registry repo that contains PATH (longest match);
               a PATH in no registry repo exits 0 with "not a fleet repo".
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HOME = Path(os.environ.get("KIPI_NEW_SETUP_HOME") or Path.home())
_HERE_ROOT = Path(__file__).resolve().parents[3]
# An instance's copy of this script has no registry above it; the skeleton does.
SKEL = Path(os.environ.get("KIPI_SKELETON") or (
    _HERE_ROOT if (_HERE_ROOT / "instance-registry.json").is_file()
    else Path.home() / "projects" / "kipi-system"))

GATE_MARKER = "exec_ticket_gate"
REVIEWER_FILE = "q-system/.q-system/scripts/pr-verdict-lib.sh"
REVIEWER_MARKER = "THE LAST ROUND REROUTES TOO (ASK-6892"
SELECTOR_FILE = "q-system/.q-system/verify.sh"
CHIEF_SELECTOR_FILE = "scripts/precommit-tests.sh"   # chief vendors the selector here
SELECTOR_MARKER = "A MERGE OF THE DEFAULT BRANCH COUNTS ONLY THE BRANCH'S OWN DIFF (ASK-6892)"
FIX_NOW = {"prd-os": ("scripts/prd_runner.py", "def _spillover_in_diff("),
           "kipi-dsse": ("scripts/issue_findings.py", "FIX IT IN THIS PR (ASK-6892")}
MARKETPLACE = "kipi"


def _read(p: Path) -> str:
    try:
        return p.read_text(errors="ignore")
    except OSError:
        return ""


def _ver(s: str) -> tuple:
    try:
        return tuple(int(x) for x in s.split("."))
    except (ValueError, AttributeError):
        return ()


def declared_skeleton(skel: Path) -> Path:
    """The registry's declared skeleton, not this copy's tree: a job or worktree copy
    graded itself, so its rows always passed (PR #1098 round 3, #1099 review)."""
    try:
        s = json.loads((skel / "instance-registry.json").read_text()).get("skeleton")
    except (OSError, ValueError, AttributeError):
        return skel
    p = s.get("path") if isinstance(s, dict) else None
    return Path(p) if p else skel


def registry_repos(skel: Path) -> list[tuple[str, Path]]:
    d = json.loads((skel / "instance-registry.json").read_text())
    out = [("kipi-system", declared_skeleton(skel))]
    for row in d.get("instances") or []:
        if isinstance(row, dict) and row.get("path"):
            out.append((row.get("name") or Path(row["path"]).name, Path(row["path"])))
    for row in d.get("learning_sources") or []:
        if isinstance(row, dict) and row.get("name") == "chief" and row.get("path"):
            out.append(("chief", Path(row["path"])))
    return out


def _merged_version(skel: Path, name: str) -> str:
    """The version on origin/main, not the working tree: a commit that bumps a
    plugin cannot be refused by its own pre-commit for a version no install can
    have until it merges (PR #1098 review, major 2). Falls back to the file when
    git cannot answer (a fixture skeleton with no git)."""
    import subprocess
    rel = f"plugins/{name}/.claude-plugin/plugin.json"
    r = subprocess.run(["git", "-C", str(skel), "show", f"origin/main:{rel}"],
                       capture_output=True, text=True)
    text = r.stdout if r.returncode == 0 else _read(skel / rel)
    try:
        return json.loads(text or "{}").get("version", "")
    except ValueError:
        return ""


def plugin_pieces(home: Path, skel: Path, repo: Path) -> dict[str, tuple[bool, str]]:
    """fix-now and plugin-versions: what Claude loads IN THIS REPO."""
    try:
        inst = json.loads((home / ".claude/plugins/installed_plugins.json").read_text())
    except (OSError, ValueError) as exc:
        msg = f"cannot read installed_plugins.json ({exc.__class__.__name__})"
        return {"fix-now": (False, msg), "plugin-versions": (False, msg)}
    plugins = inst.get("plugins", inst)
    fix_bad, ver_bad = [], []
    for name, (rel, marker) in FIX_NOW.items():
        rows = plugins.get(f"{name}@{MARKETPLACE}") or []
        rows = rows if isinstance(rows, list) else [rows]
        own = [r for r in rows if r.get("scope") in ("project", "local") and r.get("projectPath") == str(repo)]
        rows = own or [r for r in rows if r.get("scope") == "user"]
        if not rows:
            fix_bad.append(f"{name} not installed")
            ver_bad.append(f"{name} not installed")
            continue
        want = _merged_version(skel, name)
        for r in rows:
            path = Path(r.get("installPath", ""))
            if marker not in _read(path / rel):
                fix_bad.append(f"{name} {r.get('version')} at {path} lacks the refusal")
            if _ver(r.get("version", "")) < _ver(want):
                ver_bad.append(f"{name} loaded {r.get('version')} < skeleton {want}")
    return {"fix-now": (not fix_bad, "; ".join(fix_bad) or "loaded copies refuse in-diff findings"),
            "plugin-versions": (not ver_bad, "; ".join(ver_bad) or "loaded >= skeleton")}


def repo_pieces(repo: Path, home: Path) -> dict[str, tuple[bool, str]]:
    if not repo.is_dir():
        return {"exists": (False, f"{repo} is not a directory")}
    # A repo with no reviewer copy (chief) is reviewed by the skeleton's.
    rev = repo / REVIEWER_FILE if (repo / REVIEWER_FILE).is_file() else declared_skeleton(SKEL) / REVIEWER_FILE
    sel = repo / SELECTOR_FILE if (repo / SELECTOR_FILE).is_file() else repo / CHIEF_SELECTOR_FILE
    gate = GATE_MARKER in _read(home / ".claude/settings.json") or GATE_MARKER in _read(repo / ".claude/settings.json")
    return {
        "exec-ticket-gate": (gate, "wired" if gate else "not in ~/.claude/settings.json nor the repo's"),
        "reviewer": (REVIEWER_MARKER in _read(rev), str(rev)),
        "selector": (SELECTOR_MARKER in _read(sel), str(sel)),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo")
    args = ap.parse_args(argv)
    try:
        repos = registry_repos(SKEL)
    except (OSError, ValueError) as exc:
        print(f"new-setup-check: cannot read the registry under {SKEL}: {exc}", file=sys.stderr)
        return 2
    if args.repo:
        here = Path(args.repo).resolve()
        hits = [(n, p) for n, p in repos if here == p.resolve() or p.resolve() in here.parents]
        if not hits:
            # A linked worktree (~/.config/kipi/worktrees/ask-N) is its main
            # checkout's work; without this every worktree read "not a fleet repo".
            import subprocess
            r = subprocess.run(["git", "-C", str(here if here.is_dir() else here.parent),
                                "rev-parse", "--path-format=absolute", "--git-common-dir"],
                               capture_output=True, text=True)
            main_repo = Path(r.stdout.strip()).parent if r.returncode == 0 and r.stdout.strip() else None
            if main_repo:
                hits = [(n, p) for n, p in repos if main_repo == p.resolve()]
        if not hits:
            print(f"new-setup-check: {here} is not a fleet repo; nothing to check")
            return 0
        repos = [max(hits, key=lambda h: len(str(h[1])))]
    failed = 0
    for name, path in repos:
        pieces = {**repo_pieces(path, HOME), **plugin_pieces(HOME, SKEL, path)}
        bad = [k for k, (ok, _) in pieces.items() if not ok]
        failed += bool(bad)
        print(f"{'FAIL' if bad else 'PASS'} {name} ({path})")
        for k, (ok, why) in pieces.items():
            print(f"  {'ok  ' if ok else 'FAIL'} {k}: {why}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

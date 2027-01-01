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

The full run ends with a SETUP list: which parts of the ticket setup each registered
project lacks, and what puts them there (setup_parts.py, ASK-7405).

Exit 0 all PASS, 1 any FAIL, 2 bad input.
  --repo PATH  check only the registry repo that contains PATH (longest match);
               a PATH in no registry repo exits 0 with "not a fleet repo".
  --refresh    with --repo: a plugin lag of patch versions only is refreshed once
               (marketplace update + claude plugin update), then graded (ASK-7010).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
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


_FETCHED: set = set()
FETCH_TIMEOUT_S = 15


def _fetch_main(skel: Path) -> None:
    """Move the skeleton's origin/main ref to the remote's, once per run (ASK-7011).

    Scar 2026-12-13: the shared checkout's origin/main ref lagged at prd-os 0.33.4
    while main was 0.33.6, so every repo loading 0.33.4 printed PASS. A local
    ref is only as new as the last fetch, and nothing in the gate fetched. Offline
    or a ref-lock race with a concurrent fetch leaves the last known ref: the
    check then grades against that, which is no worse than before."""
    import subprocess
    if skel in _FETCHED:
        return
    _FETCHED.add(skel)
    try:
        subprocess.run(["git", "-C", str(skel), "fetch", "-q", "origin",
                        "+refs/heads/main:refs/remotes/origin/main"],
                       capture_output=True, text=True, timeout=FETCH_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _merged_version(skel: Path, name: str) -> str:
    """The version on origin/main, not the working tree: a commit that bumps a
    plugin cannot be refused by its own pre-commit for a version no install can
    have until it merges (PR #1098 review, major 2). Falls back to the file when
    git cannot answer (a fixture skeleton with no git)."""
    import subprocess
    _fetch_main(skel)
    rel = f"plugins/{name}/.claude-plugin/plugin.json"
    r = subprocess.run(["git", "-C", str(skel), "show", f"origin/main:{rel}"],
                       capture_output=True, text=True)
    text = r.stdout if r.returncode == 0 else _read(skel / rel)
    try:
        return json.loads(text or "{}").get("version", "")
    except ValueError:
        return ""


def _loaded_rows(plugins: dict, name: str, repo: Path) -> list[dict]:
    """The installed_plugins.json rows Claude loads in REPO: its own project or
    local row, else the user row."""
    rows = plugins.get(f"{name}@{MARKETPLACE}") or []
    rows = rows if isinstance(rows, list) else [rows]
    own = [r for r in rows if r.get("scope") in ("project", "local") and r.get("projectPath") == str(repo)]
    return own or [r for r in rows if r.get("scope") == "user"]


def lagging_rows(home: Path, skel: Path, repo: Path) -> list[dict]:
    """Loaded rows below the merged skeleton version, with name and want added."""
    try:
        inst = json.loads((home / ".claude/plugins/installed_plugins.json").read_text())
    except (OSError, ValueError):
        return []
    plugins = inst.get("plugins", inst)
    out = []
    for name in FIX_NOW:
        want = _merged_version(skel, name)
        for r in _loaded_rows(plugins, name, repo):
            if _ver(r.get("version", "")) < _ver(want):
                out.append({**r, "name": name, "want": want})
    return out


# A PATCH LAG IS REFRESHED ONCE, A MINOR OR MAJOR GAP IS REFUSED (ASK-7010).
# Scar: PR #1130 merged prd-os 0.33.4 on 2026-12-13 and every Agent spawn and
# reviewer run in the fleet was refused until an agent ran `claude plugin update`
# by hand. 26 of the 32 prd-os/kipi-dsse bumps since 2026-11-01 were patches. A patch is
# compatible by semver, so the gate brings the install up itself and then re-runs
# the SAME strict >= check: nothing old passes, the refresh only removes the
# manual step. A different minor or major can need the instance sync too, so it
# stays refused with the manual fix named: that is the gate's purpose.
REFRESH_RETRY_S = 600       # a failed refresh (offline) is not retried on every spawn
# ONE DEADLINE FOR THE WHOLE REFRESH, lock wait included (PR #1133 review, minor 1):
# 50s per command times three commands was 150s against the Agent hook's 120s, and
# a waiter blocked on the lock for the holder's whole run. Measured live: 3.2s.
REFRESH_BUDGET_S = 90


def _patch_only(lags: list[dict]) -> bool:
    return bool(lags) and all(
        len(_ver(l.get("version", ""))) == 3 and len(_ver(l["want"])) == 3
        and _ver(l.get("version", ""))[:2] == _ver(l["want"])[:2] for l in lags)


def refresh_patch_lag(home: Path, skel: Path, repo: Path) -> str:
    """Run the marketplace update and one `claude plugin update` per lagging row,
    once, under a lock. Returns a line for the gate's output; "" when nothing lags."""
    import fcntl
    import shutil
    import subprocess
    import time
    lags = lagging_rows(home, skel, repo)
    if not lags:
        return ""
    deadline = time.monotonic() + REFRESH_BUDGET_S
    if not _patch_only(lags):
        return "plugin refresh skipped: a minor or major gap needs the manual update"
    claude = os.environ.get("KIPI_CLAUDE_BIN") or shutil.which("claude") or ""
    if not os.access(claude, os.X_OK):
        return "plugin refresh failed: no claude CLI on PATH"
    state = home / ".local/state/kipi"
    state.mkdir(parents=True, exist_ok=True)
    # One writer for installed_plugins.json: concurrent spawns wait here, then the
    # re-read below finds the first run's result and runs no CLI at all.
    with open(state / "new-setup-refresh.lock", "w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    return "plugin refresh failed: another refresh held the lock past the budget"
                time.sleep(0.5)
        lags = lagging_rows(home, skel, repo)
        if not lags:
            return "plugin refresh: done by a concurrent run"
        key = f"{repo}|" + ",".join(sorted(f"{l['name']}@{l['want']}" for l in lags))
        stamp = state / "new-setup-refresh.json"
        try:
            seen = json.loads(stamp.read_text())
        except (OSError, ValueError):
            seen = {}
        if time.time() - float(seen.get(key, 0)) < REFRESH_RETRY_S:
            return f"plugin refresh failed under {REFRESH_RETRY_S}s ago; not retried yet"
        seen[key] = time.time()
        stamp.write_text(json.dumps(seen))
        cmds = [([claude, "plugin", "marketplace", "update", MARKETPLACE], str(repo))]
        for l in lags:
            scope = l.get("scope") or "user"
            cwd = l.get("projectPath") if scope in ("project", "local") else str(repo)
            cmds.append(([claude, "plugin", "update", f"{l['name']}@{MARKETPLACE}", "--scope", scope],
                         cwd or str(repo)))
        for cmd, cwd in cmds:
            try:
                left_s = deadline - time.monotonic()
                if left_s <= 1:
                    return f"plugin refresh failed: out of the {REFRESH_BUDGET_S}s budget"
                r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=left_s)
            except (OSError, subprocess.TimeoutExpired) as exc:
                return f"plugin refresh failed: {' '.join(cmd[1:])}: {exc.__class__.__name__}"
            if r.returncode != 0:
                tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
                return f"plugin refresh failed: {' '.join(cmd[1:])} exit {r.returncode} {tail[0]}"
    left = lagging_rows(home, skel, repo)
    if left:
        return "plugin refresh failed: still lagging after update"
    # The install is new; a session that is already running keeps its loaded copy
    # until it restarts, the same as after the manual update (PR #1133 review, minor 2).
    return ("plugin refresh: " + ", ".join(f"{l['name']} {l.get('version')} -> {l['want']}" for l in lags)
            + " (installed; a running session loads it on restart)")


def _fix_command(name: str, row: dict) -> str:
    """The update that moves THE ROW THAT LOADS (ASK-7011). A bare hint sent builders
    to --scope project, which never touches the user-scope copy consulting and
    kipi-system load. A project or local row updates only from its own directory."""
    scope = row.get("scope") or "user"
    cmd = f"claude plugin update {name}@{MARKETPLACE} --scope {scope}"
    return f"cd {row.get('projectPath')} && {cmd}" if scope in ("project", "local") else cmd


def plugin_pieces(home: Path, skel: Path, repo: Path) -> dict[str, tuple[bool, str]]:
    """fix-now and plugin-versions: what Claude loads IN THIS REPO."""
    try:
        inst = json.loads((home / ".claude/plugins/installed_plugins.json").read_text())
    except (OSError, ValueError) as exc:
        msg = f"cannot read installed_plugins.json ({exc.__class__.__name__})"
        return {"fix-now": (False, msg), "plugin-versions": (False, msg)}
    plugins = inst.get("plugins", inst)
    fix_bad, ver_bad, fixes = [], [], []
    for name, (rel, marker) in FIX_NOW.items():
        rows = _loaded_rows(plugins, name, repo)
        if not rows:
            fix_bad.append(f"{name} not installed")
            ver_bad.append(f"{name} not installed")
            fixes.append(f"claude plugin install {name}@{MARKETPLACE} --scope user")
            continue
        want = _merged_version(skel, name)
        for r in rows:
            path = Path(r.get("installPath", ""))
            if marker not in _read(path / rel):
                fix_bad.append(f"{name} {r.get('version')} at {path} lacks the refusal")
                fixes.append(_fix_command(name, r))
            if _ver(r.get("version", "")) < _ver(want):
                ver_bad.append(f"{name} loaded {r.get('version')} < skeleton {want}")
                fixes.append(_fix_command(name, r))
    return {"fix-now": (not fix_bad, "; ".join(fix_bad) or "loaded copies refuse in-diff findings"),
            "plugin-versions": (not ver_bad, "; ".join(ver_bad) or "loaded >= skeleton"),
            # A row both old and markerless needs one command, not two (PR #1135 review).
            "_fixes": list(dict.fromkeys(fixes))}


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


# A WIRED PreToolUse HOOK THAT IS MISSING OR NOT EXECUTABLE FAILS THE DAILY RUN (ASK-1250).
# Scar: destructive-op-deny.sh is run by settings.json as a BARE PATH, so `chmod -x`
# disarms the guard and Claude Code reports nothing. The only watcher was a sentence
# in the file's header asking a person to notice a file mode. ASK-1118 found it once,
# by luck, after a canary file was deleted.
# Judged: the program a hook command runs, when it is a path. A bare path must be
# executable; a path handed to an interpreter (python3, bash) must exist. Not judged
# and not printed: a `test -f X && ...` or `if` guard (optional by design), inline
# code (-c, -m), and shell that is not one plain command. settings.local.json is
# not read. Only the full daily run judges hooks; --repo (the Agent hook, worker
# pick, reviewer) does not, so a stale hook path cannot refuse every spawn.
INTERPRETERS = {"python", "python3", "bash", "sh", "zsh", "node", "ruby", "perl", "uv"}
# Judging only what is wired misses a guard whose settings entry was DROPPED: one
# fewer line, still green. So these must be wired in ~/.claude/settings.json and
# judged there (idea from the unpushed sana/ask-1250-v2 build, fde296b4).
REQUIRED_HOOKS = ("destructive-op-deny.sh",)
HOOK_STATE = ".local/state/kipi/new-setup-check-hooks.json"
PROTECTION_STATE = ".local/state/kipi/new-setup-check-protection.json"
PROTECTION_ALERT = "new-setup-check: {count} project(s) differ from the required main protection; the list is in new-setup-check.out.log."


def _expand(tok: str, home: Path, project: Path | None) -> str | None:
    if "CLAUDE_PROJECT_DIR" in tok:
        if project is None:
            return None
        tok = tok.replace("${CLAUDE_PROJECT_DIR}", str(project)).replace("$CLAUDE_PROJECT_DIR", str(project))
    tok = tok.replace("${HOME}", str(home)).replace("$HOME", str(home))
    if tok.startswith("~/"):
        tok = str(home) + tok[1:]
    return None if "$" in tok else tok


def hook_target(cmd: str, home: Path, project: Path | None) -> tuple[Path | None, str]:
    """(path, runner) for the program a hook command runs; runner is "" for a bare
    path, else the interpreter's name. (None, reason) when it is not judged."""
    first = re.split(r"&&|\|\||;|\|", cmd, maxsplit=1)[0].strip()
    if re.match(r"(test|if|\[)\b", first):
        return None, "conditional"
    try:
        toks = shlex.split(first)
    except ValueError:
        return None, "unparsed shell"
    # Prefixes hid a 0644 guard from the PR #346 parser (review minor, twice).
    while toks:
        if re.match(r"[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
            toks.pop(0)
        elif toks[0] in ("exec", "nohup", "command", "env"):
            toks.pop(0)
        elif toks[0] == "timeout" and len(toks) > 1:
            del toks[:2]
        else:
            break
    if not toks:
        return None, "no program"
    prog = _expand(toks[0], home, project)
    runner = ""
    if prog and Path(prog).name in INTERPRETERS:
        runner = Path(prog).name
        rest = toks[1:]
        if runner == "uv" and rest[:1] == ["run"]:
            rest = rest[1:]
        while rest and rest[0].startswith("-"):
            if rest[0] in ("-c", "-m"):
                return None, "inline code"
            # Flags that take a value: the value is not the script (review minor, PR #346).
            if rest[0] in ("-W", "-X", "-O", "--with", "--python") and len(rest) > 1:
                rest = rest[2:]
            else:
                rest = rest[1:]
        if not rest:
            return None, "no script"
        prog = _expand(rest[0], home, project)
    if not prog or not prog.startswith("/"):
        return None, "not a path"
    return Path(prog), runner


def hook_findings(home: Path, repos: list) -> tuple[list[tuple[bool, str]], list[str], int, int]:
    """Lines (ok, text) for every judged hook path once, the broken paths, and how
    many wired commands were not judged, and how many distinct paths were judged."""
    sources = [(home / ".claude/settings.json", None)] + [(p / ".claude/settings.json", p) for _, p in repos]
    lines, broken, seen, user_names, skipped = [], [], set(), set(), 0
    for sp, project in sources:
        if not sp.is_file():
            continue
        try:
            groups = json.loads(sp.read_text()).get("hooks", {}).get("PreToolUse", []) or []
        except (OSError, ValueError, AttributeError) as exc:
            # A bad JSON file is not a hook to chmod (PR #346 review minor).
            lines.append((False, f"{sp}: cannot read settings ({exc.__class__.__name__})"))
            broken.append(str(sp))
            continue
        for g in groups if isinstance(groups, list) else []:
            for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                cmd = h.get("command") if isinstance(h, dict) else None
                if not isinstance(cmd, str):
                    continue
                path, runner = hook_target(cmd, home, project)
                if path is None:
                    skipped += 1
                    continue
                if project is None:
                    user_names.add(path.name)
                if str(path) in seen:
                    continue
                seen.add(str(path))
                if not path.is_file():
                    ok, why = False, "missing"
                elif runner:
                    ok, why = True, f"present (run by {runner})"
                elif os.access(path, os.X_OK):
                    ok, why = True, "executable"
                else:
                    ok, why = False, f"not executable (mode {path.stat().st_mode & 0o777:04o})"
                lines.append((ok, f"{path}: {why}"))
                if not ok:
                    broken.append(str(path))
    user_settings = home / ".claude/settings.json"
    if str(user_settings) not in broken:      # unreadable is already its own FAIL
        for name in REQUIRED_HOOKS:
            if name not in user_names:
                lines.append((False, f"{name}: not wired as a PreToolUse hook in {user_settings}"))
                broken.append(f"unwired:{name}")
    return lines, broken, skipped, len(seen)


def alert_hooks_on_change(home: Path, broken: list[str], state_rel: str = HOOK_STATE,
                          message: str = "", unread: list[str] = ()) -> str:
    """One slack-notify.sh line per change of the broken set, not one per run.
    Recovery is recorded, not filed: a ticket that says "fine now" is noise for Sana.
    A failed send leaves the old state, so the next run sends again."""
    state = home / state_rel
    try:
        prev = sorted(json.loads(state.read_text()).get("broken") or [])
    except (OSError, ValueError, AttributeError):
        prev = []
    now = sorted(set(broken) | (set(prev) & set(unread)))  # None cannot add or remove a row
    if now == prev:
        return ""
    if now:
        notify = os.environ.get("KIPI_NEW_SETUP_NOTIFY") or str(Path(__file__).resolve().with_name("slack-notify.sh"))
        # FILE NAMES ONLY, NEVER PATHS (PR #1143 review blocker): a fleet repo path can
        # carry a client's name, and the Linear ticket slack-notify.sh files cannot be
        # deleted. The full paths stay local, in the state file and the run's log.
        names = sorted({Path(b).name for b in now})
        msg = message.format(count=len(now)) if message else (
            "new-setup-check: a PreToolUse hook is missing, not executable or not wired, so "
            f"the guard is OFF (ASK-1250): {', '.join(names)}. Paths in new-setup-check.out.log.")
        try:
            rc = subprocess.run(["bash", notify, msg], capture_output=True, text=True, timeout=60).returncode
        except (OSError, subprocess.TimeoutExpired):
            rc = -1
        if rc != 0:
            return f"{'protection' if message else 'hook'} alert not sent (notifier exit {rc}); retried next run"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"broken": now}))
    return (f"{'protection' if message else 'hook'} alert sent" if now else
            "protection recovered; state recorded" if message else "hooks recovered; state recorded")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo")
    ap.add_argument("--refresh", action="store_true",
                    help="with --repo: refresh a patch-only plugin lag once before grading (ASK-7010)")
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
    if args.refresh and args.repo:
        note = refresh_patch_lag(HOME, SKEL, repos[0][1])
        if note:
            print(note)
    for name, path in repos:
        pieces = {**repo_pieces(path, HOME), **plugin_pieces(HOME, SKEL, path)}
        fixes = pieces.pop("_fixes", [])
        bad = [k for k, (ok, _) in pieces.items() if not ok]
        failed += bool(bad)
        print(f"{'FAIL' if bad else 'PASS'} {name} ({path})")
        for k, (ok, why) in pieces.items():
            print(f"  {'ok  ' if ok else 'FAIL'} {k}: {why}")
        for f in fixes:
            print(f"  fix: {f}")
    if not args.repo:
        # "HOOKS", not "FAIL ...": the plist's old-setup alert greps '^FAIL ' for a
        # repo row, and this block alerts on its own, once per change.
        lines, broken, skipped, judged = hook_findings(HOME, repos)
        failed += bool(broken)
        print(f"HOOKS {'FAIL' if broken else 'PASS'} ({judged} PreToolUse hook path(s) judged; "
              f"{skipped} wired command(s) not judged: test -f guard, inline code or not one plain command)")
        for ok, text in lines:
            print(f"  {'ok  ' if ok else 'FAIL'} {text}")
        note = alert_hooks_on_change(HOME, broken)
        if note:
            print(f"  {note}")
        # What each project still lacks of the ticket setup (ASK-7405). Printed and kept as
        # state, never part of the exit code: a missing part is repaired by the script its
        # line names, and the '^FAIL ' above is what refuses work and alerts.
        # chief is no registered instance and takes no sync, so only its lock is read.
        import setup_parts
        protection = {}
        for line in setup_parts.report(HOME, SKEL, [r for r in repos if r[0] != "chief"], protection=protection,
                                       lock_only=[r for r in repos if r[0] == "chief"]):
            print(line)
        different = [n for n, (ok, _why) in protection.items() if ok is False]
        unread = [n for n, (ok, _why) in protection.items() if ok is None]
        note = alert_hooks_on_change(HOME, different, PROTECTION_STATE, PROTECTION_ALERT, unread)
        if note:
            print(f"  {note}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

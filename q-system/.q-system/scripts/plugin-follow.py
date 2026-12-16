#!/usr/bin/env python3
"""plugin-follow: bring every enabled kipi plugin up to its version on main (ASK-7106).

Called by checkout-follow.py after each tick (every 5 minutes), so it runs right after
main moves. Scar, 2026-12-15: prd-os, kipi-dsse and kipi-core went stale after every
version bump until someone ran `claude plugin update` by hand, and the new-setup check
then refused every agent. new-setup-check.py --refresh (ASK-7010) only covers a patch
lag, only for the two plugins it grades, and only when an agent is about to start.

What it does, when an enabled `<p>@kipi` user install is below plugins/<p> on origin/main:
  1. claude plugin marketplace update kipi
  2. claude plugin update <p>@kipi --scope user, for each lagging plugin
  3. apply-claude-changes.sh --mirror-logins, so the backup logins stay at parity
Every step is logged. Nothing here is fatal: exit 0 always, so a failed update never
stops the checkout moves. A failure is retried after RETRY_S, not on every tick.

Shares new-setup-check's lock (new-setup-refresh.lock), so it and the Agent hook's
patch refresh never run `claude plugin` at the same time. Reads the version on main
through new-setup-check's _merged_version, so the two cannot disagree about "newer".

Env (tests): KIPI_NEW_SETUP_HOME, KIPI_SKELETON, KIPI_CLAUDE_BIN, KIPI_PLUGIN_FOLLOW_APPLY.
"""
import fcntl
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("KIPI_NEW_SETUP_HOME") or Path.home())
SKEL = Path(os.environ.get("KIPI_SKELETON") or HERE.parents[2])
APPLY = os.environ.get("KIPI_PLUGIN_FOLLOW_APPLY") or str(HERE / "apply-claude-changes.sh")
MARKETPLACE = "kipi"
RETRY_S = 3600
STEP_TIMEOUT_S = 300


def log(msg):
    print("%s plugin-follow: %s" % (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), msg),
          flush=True)


def _check_module():
    spec = importlib.util.spec_from_file_location("new_setup_check", HERE / "new-setup-check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def enabled_plugins(home):
    """Names of the kipi plugins the default login enables."""
    try:
        settings = json.loads((home / ".claude/settings.json").read_text())
    except (OSError, ValueError):
        return []
    suffix = "@" + MARKETPLACE
    return sorted(k[:-len(suffix)] for k, v in (settings.get("enabledPlugins") or {}).items()
                  if v is True and k.endswith(suffix))


def lagging(home, skel, nsc):
    """[(name, installed, on_main)] for each enabled plugin whose user install is older."""
    try:
        inst = json.loads((home / ".claude/plugins/installed_plugins.json").read_text())
    except (OSError, ValueError):
        return []
    plugins = inst.get("plugins", inst)
    out = []
    for name in enabled_plugins(home):
        want = nsc._merged_version(skel, name)
        if not want:
            continue
        rows = plugins.get("%s@%s" % (name, MARKETPLACE)) or []
        rows = rows if isinstance(rows, list) else [rows]
        for r in rows:
            if r.get("scope") == "user" and nsc._ver(r.get("version", "")) < nsc._ver(want):
                out.append((name, r.get("version", ""), want))
    return out


def _run(cmd, cwd):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=STEP_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, exc.__class__.__name__
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-1:] or [""]
    return r.returncode == 0, "exit %d %s" % (r.returncode, tail[0][:200])


def follow(home=HOME, skel=SKEL):
    """One pass. Returns the number of plugins it updated."""
    nsc = _check_module()
    lags = lagging(home, skel, nsc)
    if not lags:
        return 0
    claude = os.environ.get("KIPI_CLAUDE_BIN") or shutil.which("claude") or ""
    if not os.access(claude, os.X_OK):
        log("lagging %s, but no claude CLI on PATH; not updated" % _fmt(lags))
        return 0
    state = home / ".local/state/kipi"
    state.mkdir(parents=True, exist_ok=True)
    with open(state / "new-setup-refresh.lock", "w") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("another plugin refresh holds the lock; next tick")
            return 0
        lags = lagging(home, skel, nsc)
        if not lags:
            return 0
        stamp = state / "plugin-follow.json"
        key = ",".join(sorted("%s@%s" % (n, w) for n, _, w in lags))
        try:
            seen = json.loads(stamp.read_text())
        except (OSError, ValueError):
            seen = {}
        if time.time() - float(seen.get(key, 0)) < RETRY_S:
            return 0
        log("lagging %s: updating" % _fmt(lags))
        ok, why = _run([claude, "plugin", "marketplace", "update", MARKETPLACE], str(skel))
        log("claude plugin marketplace update %s: %s" % (MARKETPLACE, why))
        done = 0
        if ok:
            for name, _, _ in lags:
                ok1, why = _run([claude, "plugin", "update", "%s@%s" % (name, MARKETPLACE),
                                 "--scope", "user"], str(home))
                log("claude plugin update %s@%s --scope user: %s" % (name, MARKETPLACE, why))
                done += ok1
        if done:
            okm, why = _run(["bash", APPLY, "--mirror-logins"], str(skel))
            log("apply-claude-changes.sh --mirror-logins: %s" % why)
        left = lagging(home, skel, nsc)
        if left:
            seen[key] = time.time()
            stamp.write_text(json.dumps(seen))
            log("still lagging %s; retried after %ds" % (_fmt(left), RETRY_S))
        else:
            seen.pop(key, None)
            stamp.write_text(json.dumps(seen))
            log("up to date; a running session loads the new version on restart")
        return done


def _fmt(lags):
    return ", ".join("%s %s -> %s" % (n, h or "?", w) for n, h, w in lags)


def main():
    try:
        follow()
    except Exception as exc:  # never fatal to the caller
        log("error %s: %s" % (exc.__class__.__name__, exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())

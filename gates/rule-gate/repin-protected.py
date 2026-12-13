#!/usr/bin/env python3
"""repin-protected.py: repin the hash of a file the protected manifest already pins.

Run by the founder, never by an agent:
    sudo python3 <this file> <pinned file> [<pinned file> ...] [--lock <gate-locked dir>]

WHY THIS EXISTS (ASK-6896). rule_gate's tamper_report() compares every file pinned in the
root-owned gate-locked/protected-manifest.json with its pinned sha256 after EVERY tool
call. install-claude-hooks.py installs destructive-op-deny.sh, a pinned file, and could
not repin it (the manifest is root-owned, and an agent must not write it). So a reviewed,
merged hook install (PR 1100, 2026-12-11) made rule_gate report TAMPER after every tool
call from 23:09Z to 23:23Z, until the founder repinned by hand. The installer and the
TAMPER message now both print the one command that runs this file.

WHAT IT REFUSES, on purpose:
  - a path the manifest does not pin. This only repins; adding a pin widens the gate and
    is a different decision (install-rule-gate.sh, lock-gate.sh).
  - a pinned file that is missing. A missing file is a removal, not an update.
It backs the manifest up beside itself (protected-manifest.json.bak-<time>, the naming the
earlier hand repins used), writes a temp file with the original owner and mode, swaps it in
with one rename (a hook firing mid-write never reads half a manifest), then reads it back.

KIPI_GATE_LOCK points the tests at a sandbox. sudo's env_reset drops it, so the founder's
run uses the real folder (the same contract install-rule-gate.sh uses).
"""

import argparse
import hashlib
import json
import os
import pwd
import shutil
import stat
import sys
import time


def default_lock():
    # Under sudo, HOME can be root's; SUDO_USER names the real user (lock-gate.sh scar).
    user = os.environ.get("SUDO_USER")
    home = pwd.getpwnam(user).pw_dir if user else os.path.expanduser("~")
    return os.environ.get("KIPI_GATE_LOCK") or os.path.join(home, ".config", "kipi", "gate-locked")


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Repin files the protected manifest already pins.")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--lock", default=None, help="gate-locked folder (default: the real user's)")
    args = ap.parse_args(argv)
    lock = args.lock or default_lock()
    manifest = os.path.join(lock, "protected-manifest.json")
    try:
        with open(manifest) as fh:
            man = json.load(fh)
    except (OSError, ValueError) as exc:
        print("REFUSED: cannot read %s: %s" % (manifest, exc), file=sys.stderr)
        return 2

    updates = {}
    for given in args.files:
        key = given if given in man else os.path.abspath(given)
        if key not in man:
            print("REFUSED: %s is not pinned in %s. This script only repins; it never adds a pin."
                  % (given, manifest), file=sys.stderr)
            return 2
        try:
            new = sha256(key)
        except OSError as exc:
            print("REFUSED: %s is pinned but unreadable (%s); a missing file is not repinned."
                  % (key, exc), file=sys.stderr)
            return 2
        if new == man[key]:
            print("%s: already pinned (%s)" % (key, new))
        else:
            print("%s: %s -> %s" % (key, man[key], new))
            updates[key] = new
    if not updates:
        print("nothing to repin")
        return 0

    if not os.access(lock, os.W_OK):
        print("REFUSED: %s is not writable by this user; run the command with sudo." % lock,
              file=sys.stderr)
        return 77

    st = os.stat(manifest)
    backup = "%s.bak-%s" % (manifest, time.strftime("%Y%m%dT%H%M%S"))
    shutil.copy2(manifest, backup)
    man.update(updates)
    tmp = manifest + ".repin.tmp"
    with open(tmp, "w") as fh:
        json.dump(man, fh, indent=2)
        fh.write("\n")
    os.chmod(tmp, stat.S_IMODE(st.st_mode))
    if os.geteuid() == 0:
        os.chown(tmp, st.st_uid, st.st_gid)
    os.replace(tmp, manifest)

    # Read BACK: a write that looks fine from the writing side is not proof.
    with open(manifest) as fh:
        got = json.load(fh)
    bad = [k for k, v in updates.items() if got.get(k) != v]
    if bad:
        print("FAILED: manifest read-back does not carry the new pin for %s; backup at %s"
              % (", ".join(bad), backup), file=sys.stderr)
        return 1
    print("repinned %d file(s); previous manifest kept at %s" % (len(updates), backup))
    return 0


if __name__ == "__main__":
    sys.exit(main())

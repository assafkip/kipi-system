#!/usr/bin/env python3
"""Monthly sycophancy check - SessionStart hook.

Pairs with .claude/rules/sycophancy-core.md ("review it monthly on the 1st"):
this script is the deterministic form of that line. On the first session of
each calendar month it runs sycophancy-harness.py --standalone (pi over
canonical/decisions.md, no pipeline artifacts) and surfaces the verdict.
Every other session: silent, exit 0.

Why a month-stamp file instead of checking day == 1: the founder may not open
a session on the 1st. The stamp fires on the FIRST session at or after the
month boundary, whenever that is.

The stamp lives under ~/.local/state/kipi, never in a checkout, and is keyed per
instance so each instance still audits its own decisions.md (ASK-7128).

Always exits 0 - SessionStart context injection, never a block.
"""

import hashlib
import os
import re
import subprocess
import sys
from datetime import datetime

QROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
# ASK-7128. The stamp is this JOB's state, so it lives under ~/.local/state/kipi
# and never in a checkout (separate-worktrees.md: "A job writes its state and
# output under ~/.config/kipi/ or ~/.local/state/kipi/, never into tracked files
# of a checkout"). It used to be the TRACKED file q-system/memory/
# .sycophancy-monthly-stamp, so every worktree a session touched read as dirty
# forever and the reaper could never remove it: measured 2026-12-15, that one
# path dirtied trees of ASK-323, ASK-6264 and ASK-7127 among others.
STATE_DIR = os.path.expanduser(
    os.environ.get("KIPI_STATE_DIR", "~/.local/state/kipi"))


def instance_key(qroot: str = QROOT) -> str:
    """One stamp per INSTANCE, not one per machine (PR #1220 finding 2).

    The in-repo stamp this replaced was per-checkout by construction, so each
    instance ran its own monthly audit. Round 1 moved it to a single machine-wide
    file, which silently collapsed 7 registered instances into one: whichever
    opened a session first wrote the month, the other 6 read it, returned 0 and
    printed nothing -- byte for byte the same as a clean run, so the loss was
    invisible. Each instance audits its OWN canonical/decisions.md, so one audit
    says nothing about the other six.

    The key is the resolved path of this instance's q-root: the two trailing
    components for a human reading `ls`, plus a hash of the whole path so two
    instances ending in `.../q-system` can never collide. Deriving it from a path
    costs no subprocess, which matters on a hook that runs at every SessionStart.

    Consequence, accepted: a git worktree of an instance has its own q-root path
    and so its own key, and runs the audit once itself. That is what the in-repo
    stamp did too, the harness only reads canonical/decisions.md and prints, and
    the alternative (resolving --git-common-dir) buys shared keys for a
    subprocess on every session start.
    """
    real = os.path.realpath(qroot)
    tail = re.sub(r"[^A-Za-z0-9]+", "-", "-".join(real.split(os.sep)[-2:])).strip("-")
    digest = hashlib.sha256(real.encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return f"{tail or 'instance'}-{digest}"


STAMP_PATH = os.path.join(STATE_DIR, "sycophancy-monthly", instance_key())
# Read-only, one direction. A checkout that still holds the old stamp answers
# "this month already ran", so this lands without re-running the harness in
# every open session. Nothing writes here again.
LEGACY_STAMP_PATH = os.path.join(QROOT, "memory", ".sycophancy-monthly-stamp")
HARNESS = os.path.join(QROOT, ".q-system", "sycophancy-harness.py")


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def read_stamp():
    return _read(STAMP_PATH) or _read(LEGACY_STAMP_PATH)


def main():
    current_month = datetime.now().strftime("%Y-%m")
    if read_stamp() == current_month:
        return 0
    if not os.path.isfile(HARNESS):
        return 0  # instance without the harness; nothing to run

    result = subprocess.run(
        [sys.executable, HARNESS, "--standalone"],
        capture_output=True, text=True, timeout=30,
    )
    print(f"[sycophancy-monthly-check] first session of {current_month}:")
    print(result.stdout.strip() or result.stderr.strip() or "(no output)")
    if result.returncode == 1:
        print(
            "[sycophancy-monthly-check] ALERT - surface this to the founder as "
            "a dedicated item, not an FYI line (sycophancy-core.md rule 3 "
            "framing: the system might be filtering, never shame)."
        )

    try:
        os.makedirs(os.path.dirname(STAMP_PATH), exist_ok=True)
        with open(STAMP_PATH, "w") as f:
            f.write(current_month)
    except OSError:
        pass  # an unwritable state dir must not break session start
    return 0


if __name__ == "__main__":
    sys.exit(main())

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

The stamp lives under ~/.local/state/kipi, never in a checkout (ASK-7128).

Always exits 0 - SessionStart context injection, never a block.
"""

import os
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
STAMP_PATH = os.path.join(STATE_DIR, "sycophancy-monthly-stamp")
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

#!/usr/bin/env python3
"""own_tmp.py <command> [args...] -- run a command with a temp folder of its own.

The folder goes when the command ends, passes or not, and when it is stopped. A run that was
killed outright cannot clean up, so the next run removes what a dead one left.

WHY (ASK-7444). On 2026-12-24 the user's temp folder held 3,808 tmp.* entries, 3.1 GB, from
shell tests that call mktemp and never remove what they made. The disk janitor keeps them on
purpose: they hold fake git repos it cannot prove to be saved.

A shell test starts itself through this file with one line, before its first mktemp:
  [ "${KIPI_OWN_TMP:-}" = "$PPID" ] || exec python3 <path>/own_tmp.py "$BASH" "$0" "$@"
The variable holds the pid of the run that made the folder, so a test under another run's
folder still gets one of its own.

Python and not bash: bash starts a background child with Ctrl-C ignored, and everything under
the test would inherit that.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def drop(folder):
    """Remove folder. A folder without write permission is opened first, as its owner may."""
    for top, dirs, _files in os.walk(folder):
        for name in dirs:
            path = os.path.join(top, name)
            if not os.path.islink(path) and os.lstat(path).st_mode & 0o700 != 0o700:
                os.chmod(path, 0o700)
    shutil.rmtree(folder, ignore_errors=True)


def main(argv):
    if not argv:
        print("own_tmp.py: needs a command", file=sys.stderr)
        return 64
    base = Path(os.environ.get("TMPDIR") or "/tmp") / "kipi-own"
    base.mkdir(parents=True, exist_ok=True)
    for old in base.glob("run-*"):
        m = re.match(r"run-([0-9]+)\.", old.name)
        if m and not alive(int(m.group(1))):
            drop(old)
    own = tempfile.mkdtemp(prefix="run-%d." % os.getpid(), dir=base)
    child = None

    def stop(_signum, _frame):
        if child is not None and child.poll() is None:
            child.terminate()
        elif child is None:
            raise SystemExit(143)

    # ALRM too: `perl -e alarm` is the timeout people use on this Mac.
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGALRM):
        signal.signal(sig, stop)
    try:
        child = subprocess.Popen(argv, env={**os.environ, "TMPDIR": own, "KIPI_OWN_TMP": str(os.getpid()),
                                            "BASH_ENV": str(HERE.parent / "mktemp-in-tmpdir.sh")})
        rc = child.wait()
        return rc if rc >= 0 else 128 - rc
    finally:
        drop(own)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

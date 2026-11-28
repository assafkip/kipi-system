#!/usr/bin/env python3
"""Rank what holds the disk, for ASK-5451.

Why a script and not `du -d 1`: du writes through a block-buffered pipe, so a
multi-minute walk shows nothing until it exits and a killed run leaves no
partial ranking. This runs `du -sk` per child and prints each row as it lands,
so a timeout still leaves the rows measured so far.

ONE UNIT, DECIMAL GB. Every number here is bytes/1e9, because disk_janitor.py
is the consumer and its own free_gb divides by 1e9 while FLOOR_GB = 20.0 is
decimal GB. An earlier revision reported GiB into that same sentence, so one
alert line carried two scales under one "GB" label (review of PR #925).

Read-only. It never removes anything; worktree-reaper.py and disk-reclaim.py
own removal.
"""
import argparse
import os
import plistlib
import subprocess
import sys

HOME = os.path.expanduser("~")

# A KiB figure from du or df to decimal GB.
KIB_TO_GB = 1024.0 / 1e9

# The paths ASK-5451's Definition of Ready names, plus the home roots that
# turned out to dominate the first measurement on 2026-11-28.
DEFAULT_ROOTS = [
    os.path.join(HOME, "projects"),
    os.path.join(HOME, ".config", "kipi", "worktrees"),
    os.path.join(HOME, ".local", "state", "kipi"),
    os.path.join(HOME, "Library", "Caches"),
    os.path.join(HOME, ".cache"),
]


def size_gb_detail(path):
    """(allocated GB, complete) for `path`. GB is None when du gave no number.

    du's EXIT STATUS is the whole point of this helper. Measured 2026-11-28 on
    darwin 25.6.0 (BSD du), real trees:

        mode-000 directory itself      stdout ''            exit 1
        mode-0444 dir, 900 KiB inside  stdout '0\\t<path>'   exit 1
        mode-000 child, parent walks   stdout '400\\t<path>' exit 1 (true 1000)
        same tree, all readable        stdout '1000\\t<path>' exit 0

    So an unreadable subtree does not look like a failure, it looks like a
    smaller disk. The 0444 row is the one the review named: a real `0` on
    stdout, which a parse-only reader turns into 0.00 GB and sorts last, while
    it is in fact the row a reader most needs to see.

    A PARTIAL TOTAL IS KEPT, not blanked. It is a floor on the real size and
    genuine information (the lessons entry
    check-what-is-already-on-disk-before-deciding-what-is-knowable: reaching
    for no answer over an imperfect one is its own defect). Most of
    ~/Library/Caches has at least one unreadable child, so returning None there
    would empty the ranking this script exists to produce. The caller is told
    `complete=False` and says PARTIAL next to the number.
    """
    try:
        out = subprocess.run(["du", "-sk", path], capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError):
        return (None, False)
    try:
        gb = int(out.stdout.split()[0]) * KIB_TO_GB
    except (IndexError, ValueError):
        return (None, False)
    return (gb, out.returncode == 0)


def size_gb(path):
    """Allocated size of `path` in decimal GB, or None when du could not read
    all of it. A partial walk is not a size, so it is not returned as one;
    size_gb_detail() is the reader that wants the floor and the flag."""
    gb, complete = size_gb_detail(path)
    return gb if complete else None


def children(parent):
    """Immediate real subdirectories of `parent` (symlinks excluded).

    Symlinks are skipped so a link into another root is not counted twice and
    a link to / does not send the walk off the volume.
    """
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return []
    out = []
    for name in names:
        full = os.path.join(parent, name)
        if os.path.isdir(full) and not os.path.islink(full):
            out.append(full)
    return out


def free_gb(mount="/System/Volumes/Data"):
    """Free space in decimal GB, matching disk_janitor.free_gb."""
    stat = os.statvfs(mount)
    return (stat.f_bavail * stat.f_frsize) / 1e9


DATA_VOLUME = "/System/Volumes/Data"
# Only explicitly measured purgeable space above this threshold merits an alert note.
PURGEABLE_FLOOR_GB = 5.0


def _df_fields(mount):
    """Read (size_kb, used_kb, avail_kb) from df, or None if unreadable."""
    try:
        r = subprocess.run(["df", "-k", mount], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    raw = r.stdout
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    fields = lines[1].split()
    if len(fields) < 4:
        return None
    try:
        return (int(fields[1]), int(fields[2]), int(fields[3]))
    except ValueError:
        return None


def volume_space(mount=DATA_VOLUME):
    """Return (size, used, available, purgeable) in decimal GB; unknown purgeable is None.

    ASK-5451: APFS df size includes sibling volumes. Its arithmetic remainder
    is not reclaimable space. Snapshot bytes alone also do not prove purgeability.
    """
    fields = _df_fields(mount)
    if fields is None:
        return None
    size, used, avail = (n * KIB_TO_GB for n in fields)
    purgeable = None
    try:
        result = subprocess.run(["diskutil", "info", "-plist", mount],
                                capture_output=True, timeout=10)
        if result.returncode == 0:
            info = plistlib.loads(result.stdout)
            value = info.get("APFSPurgeableSpaceSize") if isinstance(info, dict) else None
            if type(value) is int and value >= 0:
                purgeable = value / 1e9
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        pass
    return (size, used, avail, purgeable)


def purgeable_note(mount=DATA_VOLUME, space=None):
    """Name explicitly measured purgeable bytes, without promising reclamation."""
    if space is None:
        space = volume_space(mount)
    if space is None or space[3] is None or space[3] < PURGEABLE_FLOOR_GB:
        return ""
    return ("%.1f GB of %s is reported purgeable by diskutil; "
            "this is not a measurement of Time Machine snapshots or a guarantee "
            "of reclaimable space." % (space[3], mount))


def _row(gb, path, complete):
    mark = "" if complete else "\tPARTIAL (du could not read all of it)"
    return "%.2f GB\t%s%s" % (gb, path, mark)


def measure(roots, stream=None):
    """Return a list of (gb, path, complete) for every child of every root,
    printing each row as it lands. `complete` is False when du could not walk
    the whole subtree, so the number is a floor and the row says so."""
    stream = sys.stdout if stream is None else stream
    rows = []
    for root in roots:
        if not os.path.isdir(root):
            print("MISSING\t%s" % root, file=stream, flush=True)
            continue
        print("== %s ==" % root, file=stream, flush=True)
        for child in children(root):
            gb, complete = size_gb_detail(child)
            if gb is None:
                print("?\t%s\tUNREADABLE (du returned no size)" % child,
                      file=stream, flush=True)
                continue
            rows.append((gb, child, complete))
            print(_row(gb, child, complete), file=stream, flush=True)
    return rows


def main(argv=None, stream=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("roots", nargs="*", help="roots to rank (default: the ASK-5451 set)")
    ap.add_argument("--top", type=int, default=10, help="how many rows in the ranking")
    args = ap.parse_args(argv)

    # Resolved per call, never as a default: pytest's capsys replaces sys.stdout
    # after this module is imported, so a default bound at import would write to
    # the real stdout and the test would read an empty capture.
    stream = sys.stdout if stream is None else stream

    roots = args.roots or DEFAULT_ROOTS
    print("free before: %.2f GB" % free_gb(), file=stream, flush=True)
    space = volume_space()
    note = purgeable_note(space=space) if space is not None else ""
    if note:
        print(note, file=stream, flush=True)
    elif space is None or space[3] is None:
        print("purgeable space: unknown (explicit metadata unavailable)",
              file=stream, flush=True)
    else:
        print("purgeable space: %.2f GB (diskutil)" % space[3], file=stream, flush=True)
    rows = measure(roots, stream=stream)
    print("=== TOP %d ===" % args.top, file=stream, flush=True)
    for gb, path, complete in sorted(rows, reverse=True)[: args.top]:
        print(_row(gb, path, complete), file=stream, flush=True)
    print("free after: %.2f GB" % free_gb(), file=stream, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

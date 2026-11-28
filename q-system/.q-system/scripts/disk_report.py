#!/usr/bin/env python3
"""Rank what holds the disk, for ASK-5451.

Why a script and not `du -d 1`: du writes through a block-buffered pipe, so a
multi-minute walk shows nothing until it exits and a killed run leaves no
partial ranking. This runs `du -sk` per child and prints each row as it lands,
so a timeout still leaves the rows measured so far.

Read-only. It never removes anything; worktree-reaper.py and disk-reclaim.py
own removal.
"""
import argparse
import os
import subprocess
import sys

HOME = os.path.expanduser("~")

# The paths ASK-5451's Definition of Ready names, plus the home roots that
# turned out to dominate the first measurement on 2026-11-28.
DEFAULT_ROOTS = [
    os.path.join(HOME, "projects"),
    os.path.join(HOME, ".config", "kipi", "worktrees"),
    os.path.join(HOME, ".local", "state", "kipi"),
    os.path.join(HOME, "Library", "Caches"),
    os.path.join(HOME, ".cache"),
]


def size_gb(path):
    """Apparent size of `path` in GB, or None when du could not read it."""
    out = subprocess.run(["du", "-sk", path], capture_output=True, text=True)
    try:
        return int(out.stdout.split()[0]) / (1024.0 * 1024.0)
    except (IndexError, ValueError):
        return None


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
    stat = os.statvfs(mount)
    return (stat.f_bavail * stat.f_frsize) / (1024.0 ** 3)


DATA_VOLUME = "/System/Volumes/Data"
# Under this, the gap is APFS bookkeeping rather than a reclaimable pool worth
# naming in an alert. The measured gap on 2026-11-28 was 42.20 GB.
PURGEABLE_FLOOR_GB = 5.0


def _df_fields(mount, _env=os.environ):
    """(size_kb, used_kb, avail_kb) from `df -k mount`, or None if unreadable.

    DISK_REPORT_DF is the test seam: it holds df's stdout verbatim.
    """
    raw = _env.get("DISK_REPORT_DF")
    if raw is None:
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
    """(size_gb, used_gb, avail_gb, purgeable_gb) for `mount`, or None.

    Why this exists, and why statvfs alone is not enough (ASK-5451): on APFS,
    df's used + avail does NOT add up to size. The difference is the PURGEABLE
    pool -- Time Machine local snapshots and cached files the OS reclaims under
    pressure. statvfs counts that pool as USED and reports only `bavail` as
    free, so a janitor reading statvfs sees a nearly full disk and concludes
    "junk rules are exhausted, the rest is real data" while tens of GB sit in
    snapshots that no rule and no `du` walk can see.

    That is exactly what happened: disk_janitor.py sent that line on 7 days
    between 2026-11-21 and 2026-11-28 while the gap measured here was 42.20 GB
    (size 228.27, used 177.51, avail 8.56). Reclaiming it needs `tmutil
    thinlocalsnapshots`, which is a founder-level call, so this function only
    MEASURES and names it. It never reclaims.
    """
    fields = _df_fields(mount)
    if fields is None:
        return None
    gb = 1024.0 * 1024.0
    size, used, avail = (n / gb for n in fields)
    # Clamped at 0: a volume whose numbers do add up must report no pool rather
    # than a negative one, so a caller can test the value instead of its sign.
    return (size, used, avail, max(0.0, size - used - avail))


def purgeable_note(mount=DATA_VOLUME):
    """One clause naming the purgeable pool, or "" when there is nothing to say.

    Appended to disk_janitor.py's floor alerts so a breach names the pool
    instead of asserting the remainder is real data.
    """
    space = volume_space(mount)
    if space is None:
        return ""
    purgeable = space[3]
    if purgeable < PURGEABLE_FLOOR_GB:
        return ""
    return ("%.1f GB of %s is PURGEABLE (APFS snapshots and cached files: df "
            "used %.1f + avail %.1f falls short of size %.1f). No du walk and no "
            "janitor rule can see it; reclaiming it is `tmutil thinlocalsnapshots`, "
            "a founder call." % (purgeable, mount, space[1], space[2], space[0]))


def measure(roots, stream=sys.stdout):
    """Yield (gb, path) for every child of every root, printing as it goes."""
    rows = []
    for root in roots:
        if not os.path.isdir(root):
            print("MISSING\t%s" % root, file=stream, flush=True)
            continue
        print("== %s ==" % root, file=stream, flush=True)
        for child in children(root):
            gb = size_gb(child)
            if gb is None:
                print("?\t%s" % child, file=stream, flush=True)
                continue
            rows.append((gb, child))
            print("%.2f GB\t%s" % (gb, child), file=stream, flush=True)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("roots", nargs="*", help="roots to rank (default: the ASK-5451 set)")
    ap.add_argument("--top", type=int, default=10, help="how many rows in the ranking")
    args = ap.parse_args(argv)

    roots = args.roots or DEFAULT_ROOTS
    print("free before: %.2f GB" % free_gb(), flush=True)
    rows = measure(roots)
    print("=== TOP %d ===" % args.top, flush=True)
    for gb, path in sorted(rows, reverse=True)[: args.top]:
        print("%.2f GB\t%s" % (gb, path), flush=True)
    print("free after: %.2f GB" % free_gb(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

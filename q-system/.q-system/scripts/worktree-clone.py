#!/usr/bin/env python3
"""Create a git worktree whose unchanged tracked files are APFS clones (ASK-6653).

Why: `git worktree add` writes every tracked file fresh from the object store, so
no blocks are shared. 75 trees cost 6.3 GB, mostly tracked assets, with free disk
near the 5 GB floor. clonefile(2) makes a copy-on-write copy that costs no space
until written. Idea borrowed from the ABFS "Cacheman" shared local cache
(google/abfs, Apache-2.0); no code is taken from it.

Shape: `worktree add --no-checkout`, clone the source checkout's files, then let
git decide what is wrong. A clone is only a guess at the content of <base>; git
is the judge (`reset` loads the index, `ls-files -m -d` finds every file whose
content differs or is missing, `checkout` rewrites exactly those). So the result
is <base> byte for byte and `git status` is clean, whatever the source held.

Only files the source has UNMODIFIED against HEAD are offered for cloning
(`git diff HEAD`, so a staged edit counts as modified). The judge would catch a
dirty one anyway, but a leaked edit is a correctness risk we do not rely on a
later step to hide.

The helper NEVER runs a plain checkout itself. When the clone cannot be used it
exits 3 and the caller (worktree-create-lib.sh) runs its own original plain
`git worktree add`. Reasons for 3 go to stderr: not macOS, KIPI_WORKTREE_CLONE=0
(set it to switch cloning off), no source checkout, clonefile failing (not APFS,
cross-volume), own process start time unreadable, a publish refused because <tree>
exists, or any error before publish.

Contract: the tree is built in a PRIVATE staging worktree beside <tree> (same
filesystem) and published with an exclusive rename that refuses when <tree> exists
(then `git worktree repair`). Exit codes:
  0  the cloned tree is published at <tree>. stdout: "clone SHARED/TOTAL", SHARED =
     files still sharing blocks (cloned minus those git rewrote).
  3  clone not used: this run left nothing of its own at <tree> and nothing of its
     own registered; anything at <tree> belongs to another run (a publish refused
     because a worktree already sits there is exactly that). Covers EVERY failure
     before publish (staging cleaned), plus the reasons above.
  1  INFRA, the one irreducible case: after publish the repair failed, the
     back-rename failed and rmtree failed, so a directory we own is stuck at <tree>.
Only the staging path this process made is removed at exit; a dead owner's staging
is reaped at the start of EVERY run, the exit-3 paths included (reap_orphan_staging).

Scars (PR #1043/#1050): an exit that left a registered half-populated tree read to
the worker as a collision; removing <tree> on failure deleted a concurrent worker's
tree; a plain-checkout fallback inside the helper multiplied exit states (each patch
added a new one). Staging plus an exclusive rename means a concurrent worker never
sees our half tree and we never remove theirs; one plain path, owned by the caller.

Usage: worktree-clone.py --repo R --tree T --base REF [--branch B]
"""
import argparse
import ctypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import time

CLONE_NOFOLLOW = 0x0001  # clonefile(2): clone a symlink itself, not its target
XATTR_NOFOLLOW = 0x0001  # listxattr/removexattr on the symlink itself
# clonefile(2) has no "skip xattrs" flag (0x0004 is CLONE_ACL), so it copies them;
# strip_xattrs() removes them afterwards so the tree matches a plain checkout.
CLONE_FLAGS = CLONE_NOFOLLOW


def git(cwd, *args, inp=None, check=True):
    r = subprocess.run(["git", "-C", cwd, *args], input=inp,
                       capture_output=True, check=False)
    if check and r.returncode != 0:
        raise RuntimeError("git %s: %s" % (args[0], r.stderr.decode(errors="replace").strip()))
    return r.stdout


def nul_list(b):
    return [p for p in b.split(b"\0") if p]


def _clonefile():
    # The APFS decision lives in clone_files: clonefile itself fails on a volume
    # that cannot clone, which is a truer test than guessing from a mount name.
    if sys.platform != "darwin" or os.environ.get("KIPI_WORKTREE_CLONE") == "0":
        return None
    try:
        fn = ctypes.CDLL("libSystem.B.dylib", use_errno=True).clonefile
    except (OSError, AttributeError):
        return None
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
    return fn


def tracked_blobs(ls_tree_z):
    """Paths of the blob and symlink entries of `ls-tree -r -z` output.

    A submodule (gitlink, mode 160000) is a DIRECTORY in the source, and
    clonefile(2) clones a directory recursively, nested .git and all. No fleet
    repo has one today; skipping it keeps the clone bounded to tracked files.
    """
    out = []
    for entry in nul_list(ls_tree_z):
        meta, _, path = entry.partition(b"\t")
        if meta.split()[:1] != [b"160000"]:
            out.append(path)
    return out


def source_checkout(repo, tree):
    """The repo's main checkout: first entry of `git worktree list`."""
    out = git(repo, "worktree", "list", "--porcelain").decode()
    first = next((l[9:] for l in out.splitlines() if l.startswith("worktree ")), None)
    if not first or os.path.realpath(first) == os.path.realpath(tree) or not os.path.isdir(first):
        return None
    return first


def clone_files(fn, src_root, tree, base_files, dirty):
    """(paths cloned, ok). ok is False when a clone fails (not APFS): main() then
    discards the whole staging, so nothing cloned before the failure is kept."""
    done = []
    for rel in base_files:
        if rel in dirty:
            continue  # dirty source file: never leaks into the new tree
        s, d = os.path.join(os.fsencode(src_root), rel), os.path.join(os.fsencode(tree), rel)
        if not os.path.lexists(s):
            continue
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if fn(s, d, CLONE_FLAGS) != 0:
            return done, False  # not APFS or cross-volume: abandon, settle() takes over
        done.append(rel)
    return done, True


def fix_modes(tree, cloned):
    """Make cloned files carry the mode a plain checkout would write.

    clonefile copies the SOURCE's mode bits, so a source file chmod 0400 would
    stay 0400 in the new tree while git (which tracks only the exec bit) would
    have written 0644. Git's own rule: 0777 or 0666 minus the umask.
    """
    um = os.umask(0)
    os.umask(um)
    ls = git(tree, "ls-files", "-s", "-z")
    for entry in nul_list(ls):
        meta, _, path = entry.partition(b"\t")
        if path not in cloned:
            continue
        gm = meta.split()[0]
        if gm == b"120000":
            continue  # symlink: no mode of its own
        want = (0o777 if gm == b"100755" else 0o666) & ~um
        full = os.path.join(os.fsencode(tree), path)
        if (os.stat(full).st_mode & 0o7777) != want:
            os.chmod(full, want)


def _xattr_api():
    if sys.platform == "darwin":
        lib = ctypes.CDLL("libSystem.B.dylib", use_errno=True)
        lib.listxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
        lib.removexattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]

        def ls(path):
            n = lib.listxattr(path, None, 0, XATTR_NOFOLLOW)
            if n <= 0:
                return []
            buf = ctypes.create_string_buffer(n)
            lib.listxattr(path, buf, n, XATTR_NOFOLLOW)
            return [x for x in buf.raw[:n].split(b"\0") if x]

        return ls, lambda path, name: lib.removexattr(path, name, XATTR_NOFOLLOW)
    return ((lambda path: [n.encode() if isinstance(n, str) else n
                           for n in os.listxattr(path, follow_symlinks=False)]),
            lambda path, name: os.removexattr(path, name, follow_symlinks=False))


def strip_xattrs(tree, cloned):
    try:
        ls, rm = _xattr_api()
    except (OSError, AttributeError):
        return  # no xattr API here: nothing was cloned with xattrs either
    for rel in cloned:
        full = os.path.join(os.fsencode(tree), rel)
        for name in ls(full):
            rm(full, name)


def rename_noreplace(src, dst):
    """Rename src to dst, refusing if dst exists AT ALL (empty dir included).

    `git worktree move` is not that: measured, an existing destination directory
    makes it move the tree INTO it (exit 0). os.rename replaces an empty dir. The
    kernel call that refuses is renamex_np RENAME_EXCL (macOS) / renameat2
    RENAME_NOREPLACE (Linux). Raises FileExistsError or OSError.
    """
    s_, d_ = os.fsencode(src), os.fsencode(dst)
    try:
        if sys.platform == "darwin":
            rc = ctypes.CDLL("libSystem.B.dylib", use_errno=True).renamex_np(s_, d_, 0x4)
        else:
            rc = ctypes.CDLL(None, use_errno=True).renameat2(-100, s_, -100, d_, 1)
    except AttributeError:  # no exclusive rename here: check, then a plain rename
        if os.path.lexists(dst):
            raise FileExistsError(dst)
        return os.rename(src, dst)
    if rc != 0:
        e = ctypes.get_errno()
        raise (FileExistsError(dst) if e == 17 else OSError(e, os.strerror(e), dst))


def proc_start(pid):
    """Integer epoch start time of a process, or None when `ps` cannot say."""
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True,
                           env=dict(os.environ, LC_ALL="C"), timeout=10)
        txt = r.stdout.decode().split()
        if r.returncode != 0 or len(txt) != 5:
            return None
        return int(time.mktime(time.strptime(" ".join(txt), "%a %b %d %H:%M:%S %Y")))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def owner_alive(pid, start):
    """True when the process that made a staging path may still be running.

    A bare pid check is not enough: pids recycle, and a recycled pid would pin a
    dead run's staging (and its branch) forever. The start time in the name must
    also match. `ps` failing returns None, which counts as ALIVE: never reap on
    a doubt.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Exists but is not ours to signal. Still compare start times: returning True
        # here pinned a dead run's staging and its branch for good once its pid was
        # recycled onto another user's process (#1063 review finding 2).
        pass
    cur = proc_start(pid)
    return cur is None or cur == start


STAGING = re.compile(r"^\..+\.cloning-(\d+)-(\d+)-[0-9a-f]+$")


def reap_orphan_staging(repo, tree):
    """Remove registered staging worktrees in <tree>'s parent whose owner is dead.

    Scars (PR #1043 round 3, #1050 round 1): a killed run, or a failed removal,
    left a registered `.name.cloning-*` worktree holding the branch. It is
    dot-hidden from worktree-reaper, so every later `-B` run for the issue failed
    on the held branch and exited 1. Any name is reaped, not only this tree's: a
    dead run for an issue that never returns would otherwise sit there for good.
    A live owner (pid exists AND start time matches the name) is a concurrent run
    in its build phase and is never touched.
    """
    parent = os.path.dirname(tree)
    out = git(repo, "worktree", "list", "--porcelain", check=False).decode(errors="replace")
    reaped = False
    for line in out.splitlines():
        if not line.startswith("worktree "):
            continue
        path = line[9:]
        m = STAGING.match(os.path.basename(path))
        if not m or os.path.dirname(path) not in (parent, os.path.realpath(parent)):
            continue
        if owner_alive(int(m.group(1)), int(m.group(2))):
            continue
        subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", "--force", path],
                       capture_output=True)  # twice: git's `locked` marker from a kill inside `worktree add` survives one (#1063 round 2)
        reaped = True
    if reaped:
        subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True)


def settle(tree):
    """Index from <base>, then rewrite every file that differs or is missing."""
    git(tree, "reset", "-q")
    bad = nul_list(git(tree, "ls-files", "-z", "-m", "-d"))
    if bad:
        git(tree, "checkout", "-q", "--pathspec-from-file=-", "--pathspec-file-nul",
            inp=b"\0".join(bad) + b"\0")
    git(tree, "update-index", "-q", "--refresh", check=False)
    return set(bad)


def main(argv=None):
    """Any crash is exit 3, never python's default 1: 1 means "a directory we own is stuck
    at <tree>" and makes the caller skip the issue without the plain fallback (#1063 round 2)."""
    try:
        return _main(argv)
    except Exception as e:  # SystemExit (argparse) is not an Exception and passes through
        sys.stderr.write("worktree-clone: unexpected %s: %s; clone not used\n" % (type(e).__name__, e))
        return 3


def _main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--branch")
    ap.epilog = ("Clones unchanged files from the main checkout (APFS). Exit 0 published, "
                 "3 clone not used (caller does the plain checkout), 1 INFRA. "
                 "KIPI_WORKTREE_CLONE=0 switches cloning off (exit 3).")
    a = ap.parse_args(argv)
    tree = os.path.abspath(a.tree)

    def not_used(why):
        sys.stderr.write("worktree-clone: %s; clone not used\n" % why)
        return 3

    # First on EVERY path: a dead run's staging holds the branch, and the caller's
    # plain `-B` add would fail on it (#1050 round 3).
    reap_orphan_staging(a.repo, tree)
    own_start = proc_start(os.getpid())
    if own_start is None:
        return not_used("cannot read own process start time")
    fn = _clonefile()
    if not fn:
        return not_used("clone unavailable (not macOS, or KIPI_WORKTREE_CLONE=0)")
    try:
        src = source_checkout(a.repo, tree)
    except Exception as e:
        return not_used(str(e))
    if not src:
        return not_used("no separate source checkout")

    staging = os.path.join(os.path.dirname(tree), ".%s.cloning-%d-%d-%s" % (
        os.path.basename(tree), os.getpid(), own_start, secrets.token_hex(3)))
    add = ["worktree", "add", "-q", "--no-checkout"]
    if a.branch:
        add += ["-B", a.branch]
    r = subprocess.run(["git", "-C", a.repo, *add, staging, a.base], capture_output=True)

    def clean_staging():
        # Only ever the staging path THIS process created; never <tree>.
        # No directory = the add failed before creating one (branch contention): there is
        # nothing to remove, and reporting "could not remove" told operators a tree leaked
        # when none did (#1063 review finding 4). Prune below still drops a bare record.
        rm = (subprocess.run(["git", "-C", a.repo, "worktree", "remove", "--force", staging],
                             capture_output=True) if os.path.exists(staging) else None)
        if rm is not None and rm.returncode != 0:
            sys.stderr.write("worktree-clone: could not remove staging %s: %s\n" % (
                staging, rm.stderr.decode(errors="replace").strip()))
        # Exit 3 promises no registration: delete the directory ourselves and let
        # prune drop the record.
        shutil.rmtree(staging, ignore_errors=True)
        subprocess.run(["git", "-C", a.repo, "worktree", "prune"], capture_output=True)

    if r.returncode != 0:
        clean_staging()
        return not_used("staging add failed: %s" % r.stderr.decode(errors="replace").strip())

    try:
        base_files = tracked_blobs(git(staging, "ls-tree", "-r", "-z", "HEAD"))
        dirty = set(nul_list(git(src, "diff", "--name-only", "-z", "HEAD")))
        done, ok = clone_files(fn, src, staging, base_files, dirty)
        if not ok:
            raise RuntimeError("clonefile failed (not APFS or cross-volume)")
        rewritten = settle(staging)
        fix_modes(staging, set(done))
        strip_xattrs(staging, done)
    except Exception as e:  # any failure before publish: clean up, caller does the plain checkout
        clean_staging()
        return not_used(str(e))
    shared = len(set(done) - rewritten)  # a rewritten file shares nothing
    try:
        rename_noreplace(staging, tree)
    except OSError as e:
        clean_staging()
        return not_used("publish refused: %s" % e)
    # The rename moved the directory; git still records the old path. Repair it.
    rp = subprocess.run(["git", "-C", a.repo, "worktree", "repair", tree], capture_output=True)
    if rp.returncode != 0:
        # git still records the staging path, so `worktree remove <tree>` cannot
        # work. <tree> is ours (the exclusive rename just proved it): rename it
        # back; if that fails delete it ourselves.
        msg = "worktree repair failed: %s" % rp.stderr.decode(errors="replace").strip()
        try:
            rename_noreplace(tree, staging)
        except OSError as e:
            sys.stderr.write("worktree-clone: could not rename %s back: %s\n" % (tree, e))
            shutil.rmtree(tree, ignore_errors=True)
            subprocess.run(["git", "-C", a.repo, "worktree", "prune"], capture_output=True)
            if os.path.lexists(tree):
                sys.stderr.write("worktree-clone: %s left unusable\n" % tree)
                return 1
        clean_staging()
        return not_used(msg)
    print("clone %d/%d" % (shared, len(base_files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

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

Only files the source has UNMODIFIED are offered for cloning. The judge would
catch a dirty one anyway, but a leaked edit is a correctness risk we do not
rely on a later step to hide.

Fallback is always a plain checkout: not macOS, no source checkout, clonefile
failing (not APFS, cross-volume), or any error mid-clone. A clone-path problem
must never fail a tree creation.

Usage: worktree-clone.py --repo R --tree T --base REF [--branch B]
Exit: 0 tree created (stdout: "clone N/M" or "plain"), 1 git worktree add failed.
"""
import argparse
import ctypes
import os
import subprocess
import sys

CLONE_NOFOLLOW = 0x0001  # clonefile(2): clone a symlink itself, not its target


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
    """Count of files cloned, or None when the first clone fails (not APFS)."""
    n = 0
    for rel in base_files:
        if rel in dirty:
            continue  # dirty source file: never leaks into the new tree
        s, d = os.path.join(os.fsencode(src_root), rel), os.path.join(os.fsencode(tree), rel)
        if not os.path.lexists(s):
            continue
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if fn(s, d, CLONE_NOFOLLOW) != 0:
            return None  # not APFS or cross-volume: abandon, plain checkout takes over
        n += 1
    return n


def settle(tree):
    """Index from <base>, then rewrite every file that differs or is missing."""
    git(tree, "reset", "-q")
    bad = nul_list(git(tree, "ls-files", "-z", "-m", "-d"))
    if bad:
        git(tree, "checkout", "-q", "--pathspec-from-file=-", "--pathspec-file-nul",
            inp=b"\0".join(bad) + b"\0")
    git(tree, "update-index", "-q", "--refresh", check=False)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--branch")
    a = ap.parse_args(argv)
    add = ["worktree", "add", "-q", "--no-checkout"]
    if a.branch:
        add += ["-B", a.branch]
    r = subprocess.run(["git", "-C", a.repo, *add, a.tree, a.base], capture_output=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr.decode(errors="replace"))
        return 1
    mode = "plain"
    try:
        fn = _clonefile()
        src = source_checkout(a.repo, a.tree) if fn else None
        if src:
            base_files = tracked_blobs(git(a.tree, "ls-tree", "-r", "-z", "HEAD"))
            dirty = set(nul_list(git(src, "ls-files", "-z", "-m", "-d")))
            n = clone_files(fn, src, a.tree, base_files, dirty)
            if n is not None:
                mode = "clone %d/%d" % (n, len(base_files))
        settle(a.tree)
    except Exception as e:  # any clone-path failure: plain checkout, never a failed tree
        sys.stderr.write("worktree-clone: %s; plain checkout\n" % e)
        mode = "plain"
        git(a.tree, "reset", "-q")
        git(a.tree, "checkout", "-q", "--", ".")
    print(mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())

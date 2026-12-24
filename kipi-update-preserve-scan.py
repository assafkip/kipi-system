#!/usr/bin/env python3
"""Preflight guard for kipi-update.sh: find TRACKED instance-only files that the
skeleton sync's `rsync --delete` would silently delete, so the updater can snapshot
+ restore them and warn (policy: warn + preserve).

The updater already snapshots UNTRACKED instance files. The gap this closes: a file
the instance COMMITTED inside the synced tree (e.g. a launchd runner script) is not
untracked, so it was deleted with no protection. Scar 2026-06-24: the fractional-cxo
income scanners died this way for 6 days.

A file is a preserve-candidate when ALL hold:
  1. It exists in the instance under <prefix>/ but NOT in the skeleton archive
     (so `rsync --delete` would remove it), and not under an excluded dir.
  2. It is git-tracked in the instance (untracked files are already handled).
  3. The skeleton git has NEVER tracked the corresponding path -- i.e. it is
     genuinely instance-added, not a file the skeleton deliberately deleted (which
     SHOULD propagate as a deletion).

Prints the instance-relative paths (one per line) to stdout; warnings to stderr.
Exit 0 always (advisory; the updater decides what to do with the list).

Usage:
  kipi-update-preserve-scan.py --skeleton-archive DIR --instance DIR \
      --prefix q-system --skeleton-git DIR

  kipi-update-preserve-scan.py versions --skeleton-git DIR --rev SHA --registry FILE \
      --notes FILE [--only NAME] [--dry-run]
  Reads each project after a run: one row per registered project, name, state, reason
  (ASK-7405). fleet-sync-retry.py reads the same functions, so the updater and its
  retry cannot disagree about who has a version.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

# Mirror the --exclude list in kipi-update.sh exactly (relative to <prefix>/).
# "q-system/" is NOT an rsync exclude: it is the forbidden nested shadow tree (a
# stale skeleton copy from the old `git subtree add` creation path). Listing it
# here stops this scanner from flagging shadow-tree files as preserve-candidates,
# so the updater's rsync --delete can actually remove them (fleet cleanup 2026-07-01).
def _owned_subtrees():
    """INSTANCE_OWNED_SUBTREES, parsed out of kipi-update.sh.

    DERIVED, NOT TRANSCRIBED (sp-3d5a247e). The comment above has always claimed
    this list mirrors the updater's excludes "exactly"; measured 2026-08-14 it
    was missing `research` and `.q-system/data`, so the claim had been false for
    as long as those two entries had existed. A hand-kept second copy of a list
    that lives somewhere else drifts the moment anyone adds an entry, and a
    comment asserting the mirror is worse than no comment: it is read as
    coverage, so nobody goes looking.

    Refuses loudly rather than falling back to a literal. A silent fallback here
    would preserve a file the updater is about to delete, or skip one it is not
    permitted to touch, with nothing on screen either way.
    """
    import re
    updater = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "kipi-update.sh")
    with open(updater, encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r"^INSTANCE_OWNED_SUBTREES=\(\n(.*?)^\)", text, re.S | re.M)
    if not match:
        raise RuntimeError(
            f"INSTANCE_OWNED_SUBTREES not found in {updater}; the preserve scan "
            "cannot mirror the updater's excludes and refuses to guess them"
        )
    subs = [line.strip() for line in match.group(1).splitlines() if line.strip()]
    if not subs:
        raise RuntimeError(f"INSTANCE_OWNED_SUBTREES parsed empty from {updater}")
    return tuple(f"{sub}/" for sub in subs)


# The updater's own instance-owned subtrees, plus one entry that is NOT an rsync
# exclude: "q-system/" is the forbidden nested shadow tree described above, and
# it is excluded here for a different reason. Kept separate so the derived half
# stays a faithful mirror.
EXCLUDED_PREFIXES = _owned_subtrees() + ("q-system/",)


def is_excluded(rel):
    # Bytecode is never a preserve-candidate, even when an instance accidentally
    # committed it -- preserving a tracked .pyc kept it immortal across syncs.
    if rel.endswith(".pyc") or "__pycache__" in rel:
        return True
    return any(rel == p.rstrip("/") or rel.startswith(p) for p in EXCLUDED_PREFIXES)


def raise_walk_error(error):
    raise error


def skeleton_files(archive_dir):
    """Relative paths (under q-system/) present in the extracted skeleton archive."""
    root = os.path.join(archive_dir, "q-system") if os.path.isdir(
        os.path.join(archive_dir, "q-system")) else archive_dir
    present = set()
    if not os.path.isdir(root):
        raise OSError(f"skeleton archive root is missing: {root}")
    for dirpath, dirs, files in os.walk(root, onerror=raise_walk_error):
        entries = files + [
            name for name in dirs if os.path.islink(os.path.join(dirpath, name))
        ]
        for name in entries:
            present.add(os.path.relpath(os.path.join(dirpath, name), root))
    return present


def git_tracked(repo, path):
    result = subprocess.run(
        ["git", "-C", repo, "ls-files", "--error-unmatch", "--", path],
        capture_output=True,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise RuntimeError(
        f"git tracked-state lookup failed for {path}: rc={result.returncode}"
    )


def skeleton_ever_tracked(skeleton_git, skeleton_path):
    result = subprocess.run(
        ["git", "-C", skeleton_git, "log", "--all", "--oneline", "-1", "--", skeleton_path],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"skeleton history lookup failed for {skeleton_path}: "
            f"rc={result.returncode}"
        )
    return bool(result.stdout.strip())


def find_preserve_candidates(skeleton_archive, instance, prefix, skeleton_git):
    skel = skeleton_files(skeleton_archive)
    base = os.path.join(instance, prefix)
    if not os.path.isdir(base):
        raise OSError(f"instance prefix is missing: {base}")
    candidates = []
    for dirpath, dirs, files in os.walk(base, onerror=raise_walk_error):
        entries = files + [
            name for name in dirs if os.path.islink(os.path.join(dirpath, name))
        ]
        for name in entries:
            abs_path = os.path.join(dirpath, name)
            rel = os.path.relpath(abs_path, base)             # path under <prefix>/
            if is_excluded(rel):
                continue
            if rel in skel:
                continue                                       # skeleton has it; not deleted
            inst_path = os.path.join(prefix, rel)              # <prefix>/<rel>
            if not git_tracked(instance, inst_path):
                continue                                       # untracked: already handled
            if skeleton_ever_tracked(skeleton_git, os.path.join("q-system", rel)):
                continue                                       # skeleton deleted it: let it go
            candidates.append(inst_path)
    return sorted(candidates)


# What stands for "this project has that version": the files the updater copies byte for byte,
# from both halves it writes (q-system/ in one commit, plugins/ and .claude/ in the next), so a
# project that got one half is not current. Measured 2026-12-23 against the commit last synced:
# 906 of 906 and 680 of 680 files equal in 12 of 13 projects, and 79 off for the commit one day
# older. The thirteenth had 3 off, one of them a *.bak its own .gitignore keeps out for good, so
# a file a project ignores is not asked for.
PROBE = ("q-system/.q-system/scripts", "q-system/.q-system/verify.sh", "q-system/hooks",
         "plugins", ".claude/rules", ".claude/agents", ".claude/output-styles")


def _in_project(path, prefix):
    return re.sub(r"^q-system(?=/)", prefix, path)


def blobs(repo, rev, prefix="q-system"):
    """{path: blob} of the probe files at rev, with a project's own prefix read as q-system."""
    r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", "ls-tree", "-r", rev, "--",
                        *[_in_project(p, prefix) for p in PROBE]], capture_output=True, text=True)
    rows = (line.split("\t", 1) for line in r.stdout.splitlines()) if r.returncode == 0 else ()
    return {"q-system" + path[len(prefix):] if path.startswith(prefix + "/") else path: meta.split()[2]
            for meta, path in rows}


def ignored(repo, prefix, paths):
    """Those of `paths` that the project's own .gitignore keeps out."""
    names = {_in_project(p, prefix): p for p in paths}
    r = subprocess.run(["git", "-C", str(repo), "check-ignore", "--no-index", "--stdin"], input="\n".join(names),
                       capture_output=True, text=True)
    return {names[line] for line in r.stdout.splitlines() if line in names}


def files_off(row, tree, rev="HEAD"):
    """The files of a skeleton version (from blobs) that this registry row's project does not hold."""
    repo, prefix = os.path.expanduser(row["path"]), row.get("subtree_prefix") or "q-system"
    if row.get("type") == "direct-clone":   # the updater pulls its origin; no file is copied to it
        held = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", "refs/remotes/origin/main", rev],
                              capture_output=True)
        return [] if held.returncode == 0 else ["a commit of its origin/main"]
    mine = blobs(repo, rev, prefix)
    off = [path for path, blob in tree.items() if mine.get(path) != blob]
    missing = [path for path in off if path not in mine]
    kept_out = ignored(repo, prefix, missing) if missing else ()
    return [path for path in off if path not in kept_out]


def outcome(row, tree, notes, dry):
    """(state, reason) of one project. A step that says it worked is not asked: the files are."""
    said = notes.get(row["name"], {})
    if "failed" in said:
        return "failed", said["failed"]
    if str(row.get("status", "")).startswith("merged"):
        return "skipped", str(row["status"])
    if row.get("skeleton_managed") is False:
        return "skipped", "declared not skeleton-managed (skeleton_managed is false)"
    if not os.path.isdir(os.path.expanduser(row["path"])):
        return "skipped", f"not on this Mac on purpose: {row.get('absent')}"
    if "skipped" in said or dry:
        return "skipped", said.get("skipped", "dry run, nothing was written")
    off = files_off(row, tree)
    if off:
        return "failed", f"not on this version after the run: {len(off)} file(s) differ, first {off[0]}"
    if "gate" in said:
        return "updated", "has this version, but its capability gate is red, so the run fails"
    return ("already level" if "before" in said and not files_off(row, tree, said["before"]) else "updated"), ""


def versions(argv):
    ap = argparse.ArgumentParser(prog="versions")
    for flag in ("--skeleton-git", "--rev", "--registry", "--notes"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    notes = {}
    with open(args.notes, encoding="utf-8") as handle:
        for line in handle:
            name, kind, text = line.rstrip("\n").split("\t", 2)
            notes.setdefault(name, {}).setdefault(kind, text)   # the first reason is the cause
    tree = blobs(args.skeleton_git, args.rev)
    if not tree:
        print(f"no files of {args.rev} could be read in {args.skeleton_git}", file=sys.stderr)
        return 1
    with open(args.registry, encoding="utf-8") as handle:
        rows = json.load(handle)["instances"]
    for row in rows:
        if args.only in ("", row["name"]):
            state, reason = outcome(row, tree, notes, args.dry_run)
            print("\t".join((row["name"], row["path"], state, " ".join(reason.split()))))
    return 0


def main():
    if sys.argv[1:2] == ["versions"]:
        return versions(sys.argv[2:])
    ap = argparse.ArgumentParser()
    ap.add_argument("--skeleton-archive", required=True)
    ap.add_argument("--instance", required=True)
    ap.add_argument("--prefix", default="q-system")
    ap.add_argument("--skeleton-git", required=True)
    ap.add_argument("--receipt")
    args = ap.parse_args()

    found = find_preserve_candidates(
        args.skeleton_archive, args.instance, args.prefix, args.skeleton_git
    )
    output = "".join(f"{path}\n" for path in found).encode()
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()
    if args.receipt:
        receipt = {
            "candidate_count": len(found),
            "complete": True,
            "schema_version": 1,
            "stdout_sha256": hashlib.sha256(output).hexdigest(),
        }
        temporary = f"{args.receipt}.tmp.{os.getpid()}"
        with open(temporary, "x", encoding="utf-8") as handle:
            json.dump(receipt, handle, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, args.receipt)
    if found:
        print(f"  WARNING: {len(found)} tracked instance-only file(s) would be deleted by "
              f"the skeleton sync -- preserving them:", file=sys.stderr)
        for path in found:
            print(f"    + {path}", file=sys.stderr)
        print("  These live inside the synced tree. Move them to a repo-root dir "
              "(outside q-system/) so the updater never touches them.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

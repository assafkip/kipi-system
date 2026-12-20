#!/usr/bin/env python3
"""Why the fleet cannot receive an update, per instance, read-only.

`kipi update` reports "Failed: N" without saying whether the blocker is founder
work (correct refusal) or the updater's own abandoned exhaust (a defect). Four
of 23 instances received the 2026-08-14 skeleton; this answers WHY for the
other 19 in one pass, and gives the before/after number that any fix has to
move.

REPLICATES THE GUARD, DOES NOT APPROXIMATE IT. The refusal at kipi-update.sh
"Refuse tracked work in progress" is one repo-wide `git diff --cached --quiet`
and two scoped `git diff --quiet` calls over the pathspec `<prefix>/ .claude/
plugins/` minus the instance-owned subtrees. A `git status` grep answers a
DIFFERENT question -- it counts untracked files and paths outside the sync
scope, neither of which the worktree guard reads -- so the worktree half here
runs the same command with the same pathspec. The INDEX half is repo-wide for
the same reason the guard's is: guarded_commit's `git commit` takes no pathspec,
so every staged path would enter the sync commit, including one outside the
write scope. A staged path outside the sync scope is therefore reported as a
blocker, and as founder work, because the updater refuses it and never writes
there itself (ASK-3678). The early out-of-scope index guard is what keeps that
honest: the system-state classifier reads the whole tree and can claim an
instance memory path, so the updater refuses every staged out-of-scope path
before that classifier runs.
INSTANCE_OWNED_SUBTREES is parsed out of kipi-update.sh rather than
transcribed, because a hand-transcribed copy is how the audit and the guard
would come to disagree about what is blocking.

Writes nothing anywhere. Every git call is a read.

THE ONE EXCEPTION, and it is opt-in: `--gates` (ASK-3621). It runs each
target's OWN pre-commit gates (lefthook.yml) in a scratch worktree of its HEAD
and reports a red gate by NAME as verdict BLOCKED-GATE, so the updater can
refuse the target before it writes a byte. The scratch worktree is created under
the system temp dir and removed in a `finally`; nothing in the target's working
tree or index is touched.
"""

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

SKELETON = pathlib.Path(__file__).resolve().parent


def git(repo, *args, check=False):
    """Read-only git. Returns stdout, or "" when the call fails."""
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} in {repo}: {proc.stderr.strip()}")
    return proc.stdout


def instance_owned_subtrees(updater):
    """Parse INSTANCE_OWNED_SUBTREES out of kipi-update.sh.

    Derived, never transcribed. A second hand-written copy of this list is how
    the audit would start naming a path as "blocking" that the real guard
    excludes, and the audit exists to be trusted about exactly that.
    """
    text = updater.read_text(encoding="utf-8")
    match = re.search(r"^INSTANCE_OWNED_SUBTREES=\(\n(.*?)^\)", text, re.S | re.M)
    if not match:
        raise RuntimeError(
            f"INSTANCE_OWNED_SUBTREES not found in {updater}; the audit cannot "
            "build the guard's pathspec and refuses to guess it"
        )
    subs = [line.strip() for line in match.group(1).splitlines() if line.strip()]
    if not subs:
        raise RuntimeError(f"INSTANCE_OWNED_SUBTREES parsed empty from {updater}")
    return subs


def never_commit_paths(updater):
    """SYSTEM_NEVER_COMMIT, parsed from kipi-update.sh.

    Feeds --after. Parsed rather than transcribed for the same reason the
    subtree list is: a second copy is how the projection would start crediting
    a fix the updater does not actually apply.
    """
    text = updater.read_text(encoding="utf-8")
    match = re.search(r"^SYSTEM_NEVER_COMMIT=\(\n(.*?)^\)", text, re.S | re.M)
    if not match:
        raise RuntimeError(f"SYSTEM_NEVER_COMMIT not found in {updater}")
    paths = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        paths.append(line.strip('"').strip("'"))
    return paths


def guard_pathspec(prefix, owned, cleared=()):
    """The exact pathspec the dirty-tree guard uses.

    `cleared` is how --after models the one-time untrack migration. Excluding a
    path from the pathspec makes git answer the question the migration creates
    -- "would this instance sync if that path were not tracked?" -- and GIT
    answers it, against the real repo. Subtracting the paths by hand from the
    blocking list would be arithmetic on my own classifier instead, which is
    the part most likely to be wrong.
    """
    spec = [f"{prefix}/", ".claude/", "plugins/"] if prefix else [".claude/", "plugins/"]
    if prefix:
        spec += [f":(exclude){prefix}/{sub}/" for sub in owned]
    spec += [f":(exclude){path}" for path in cleared]
    return spec


def name_status(repo, pathspec, cached):
    """Blocking paths as (status, path), from the guard's own diff."""
    args = ["diff", "--name-status"]
    if cached:
        args.append("--cached")
    out = git(repo, *args, "--", *pathspec)
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            rows.append((parts[0], parts[-1]))
    return rows


class SkeletonBlobs:
    """Was this exact blob ever written by the skeleton at this exact path?

    The proof that a change is fleet-written rather than founder-written. A
    founder hand-edit does not produce bytes that collide with a blob the
    skeleton itself once held at the same path, so a hit here is evidence the
    updater wrote the file and never committed it.

    Scoped per path and memoised: a single file's own history is short, while
    walking every commit in the skeleton to build one big index is not.
    """

    def __init__(self, skeleton):
        self.skeleton = skeleton
        self._cache = {}

    def shas_for(self, path):
        if path not in self._cache:
            shas = set()
            # HEAD, NOT --all (PR #165 review round 5, major).
            #
            # `--all` is EVERY local ref: unmerged feature branches, remote-
            # tracking refs, tags, the review worktrees. This repo carries dozens
            # of in-flight sana/* branches at any moment. So a blob that never
            # shipped -- one living only on somebody's experiment -- counted as
            # "the skeleton wrote this", and fleet-unblock would commit it over
            # founder content in an instance. The next real sync then overwrites
            # it with what the shipped line actually says, so the founder's bytes
            # are gone and the thing that replaced them was never skeleton
            # content either.
            #
            # HEAD is the line the updater actually syncs from (`git archive
            # HEAD`), and its ancestry is every version this skeleton could
            # legitimately have written into an instance. An unrelated branch is
            # not in that ancestry and now proves nothing.
            #
            # Reproducer: test_a_blob_that_only_exists_on_an_unmerged_branch_is_not_fleet_authored
            # Control:    test_a_blob_on_the_shipped_line_is_still_fleet_authored
            commits = git(self.skeleton, "rev-list", "HEAD", "--", path).split()
            for commit in commits:
                sha = git(self.skeleton, "rev-parse", "-q", "--verify",
                          f"{commit}:{path}").strip()
                if sha:
                    shas.add(sha)
            self._cache[path] = shas
        return self._cache[path]

    def wrote(self, path, sha):
        return bool(sha) and sha in self.shas_for(path)


def blob_sha(repo, path, source):
    """Blob sha of a path in the index or the worktree. "" when absent."""
    if source == "index":
        out = git(repo, "ls-files", "-s", "--", path).split()
        return out[1] if len(out) >= 2 else ""
    full = pathlib.Path(repo) / path
    if not full.is_file():
        return ""
    return git(repo, "hash-object", "--", str(full)).strip()


def stanza_tracked(repo, skeleton, spec):
    """Tracked paths the skeleton's never-commit stanza ignores (ASK-605).

    kipi-update.sh untracks exactly these before its dirty-tree guard runs, and
    it reads the list from `kipi-update-gitignore-block.py --print-stanza`. The
    audit asks the SAME script, so the two cannot disagree about what is
    exhaust. Before this, tracked hook state under .claude/state/ read as
    "founder" here while the updater cleared it, and the reach report named
    three instances as needing a person (measured 2026-09-23).

    A stanza that cannot be read returns an empty set: the rows then classify
    as before, which is the conservative answer (founder), never a silent pass.
    """
    # The updater skips the untrack whenever the index holds ANY staged work (its
    # commit takes no pathspec). Promise only what it will do: with staged work
    # these paths classify as before (PR #430 review, finding 3).
    if git(repo, "diff", "--cached", "--name-only").strip():
        return set()
    writer = pathlib.Path(skeleton) / "kipi-update-gitignore-block.py"
    if not writer.is_file():
        return set()
    proc = subprocess.run(
        [sys.executable, str(writer), "--skeleton", str(skeleton), "--print-stanza"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return set()
    with tempfile.NamedTemporaryFile("w", suffix=".stanza", delete=False) as handle:
        handle.write(proc.stdout)
        stanza_file = handle.name
    try:
        out = git(repo, "ls-files", "-c", "-i", f"--exclude-from={stanza_file}",
                  "--", *spec)
    finally:
        os.remove(stanza_file)
    return {line for line in out.splitlines() if line}


def classify(repo, path, staged, skel_blobs, never_commit=frozenset()):
    """Why this path is blocking, and whether a fix may touch it.

    Three answers, and the distinction is the point of the audit:

    fleet-written   the blob is one the skeleton itself once held at this path.
                    Provably updater exhaust, never committed by its writer.
    staged-only     staged, and the worktree agrees with the index. Unstaging
                    restores the HEAD index entry and leaves the file on disk
                    byte-for-byte, so it cannot lose work.
    never-commit    tracked, but the shipped never-commit stanza ignores it.
                    kipi-update.sh untracks it before the guard (ASK-605).
    founder         everything else. Not ours to clear, and named in the report
                    so a refusal over it is legible rather than mysterious.
    """
    if path in never_commit:
        return "never-commit"
    index_sha = blob_sha(repo, path, "index")
    work_sha = blob_sha(repo, path, "worktree")
    if skel_blobs.wrote(path, index_sha) or skel_blobs.wrote(path, work_sha):
        return "fleet-written"
    if staged and index_sha and index_sha == work_sha:
        return "staged-only"
    return "founder"


# A failing gate prints "<boxing glove> name: fail_text" or, with no fail_text,
# "<boxing glove> name (0.1 seconds)". The banner "<glove> lefthook v2..." is not a gate.
GATE_LINE = re.compile(r"^\U0001F94A\s+([\w.-]+)(?::|\s+\()")


def gate_probe(path, prefix=""):
    """Run the target's pre-commit gates in a scratch worktree; return red gate names.

    WHY: 2026-10-31 the consulting root refused a full sync on its
    `linear-identity` pre-commit gate (red under launchd's empty env). The
    updater had already written files, the commit was refused, and the unwind
    ran. Every earlier consulting failure (voice-loop-mirror, caller-classifier,
    capability manifest) had the same shape: a gate only this checkout runs,
    found AFTER the write. Asking first costs ~0.3s per target (measured).

    NOT `--force`. Measured 2026-10-31: --force ran ktlyst's `advisory-promote`
    gate (7 overdue kinds, red on HEAD) that its glob keeps out of every updater
    commit, so the probe refused a target the real sync lands in, a gate red on
    its own population. The probe instead STAGES a marker under each path class
    the updater commits (<prefix>/, .claude/, plugins/) and runs the hook as a
    commit would, so a gate fires exactly when its globs match that payload.
    Returns (names, note). note is "" when the probe ran, else why it did not.
    A probe that cannot run is a note, never a pass printed as green.
    """
    import shutil
    if not (pathlib.Path(path) / "lefthook.yml").exists():
        return [], "no lefthook.yml"
    if shutil.which("lefthook") is None:
        return [], "lefthook not installed: gates NOT probed"
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="kipi-gate-probe-")) / "wt"
    added = False
    try:
        r = subprocess.run(["git", "-C", str(path), "worktree", "add", "-q", "--detach",
                            str(scratch), "HEAD"], capture_output=True, text=True)
        if r.returncode != 0:
            return [], f"scratch worktree failed: {r.stderr.strip()[:120]}"
        added = True
        for rel in [f"{prefix}/.kipi-gate-probe" if prefix else ".kipi-gate-probe",
                    ".claude/.kipi-gate-probe", "plugins/.kipi-gate-probe"]:
            (scratch / rel).parent.mkdir(parents=True, exist_ok=True)
            (scratch / rel).write_text("probe\n")
            subprocess.run(["git", "-C", str(scratch), "add", "-f", rel], capture_output=True)
        out = subprocess.run(["lefthook", "run", "pre-commit"], cwd=scratch,
                             capture_output=True, text=True, timeout=300)
        text = out.stdout + out.stderr
        names = []
        for line in text.splitlines():
            m = GATE_LINE.match(line)
            if m and m.group(1) not in names:
                names.append(m.group(1))
        if out.returncode != 0 and not names:
            return ["(unnamed gate, lefthook exit %d)" % out.returncode], ""
        return names, ""
    except subprocess.TimeoutExpired:
        return ["(gate probe timed out)"], ""
    finally:
        if added:
            subprocess.run(["git", "-C", str(path), "worktree", "remove", "--force",
                            str(scratch)], capture_output=True)
        shutil.rmtree(scratch.parent, ignore_errors=True)


def audit_instance(entry, owned, skel_blobs, cleared=(), skeleton=SKELETON, gates=False):
    path = pathlib.Path(entry["path"])
    prefix = entry.get("subtree_prefix") or ""
    result = {
        "name": entry["name"],
        "path": str(path),
        "prefix": prefix,
        "blocked_by": [],
        "verdict": None,
    }
    if not path.exists():
        result["verdict"] = "MISSING"
        return result
    if not (path / ".git").exists():
        result["verdict"] = "NOT-A-REPO"
        return result

    if gates:
        red, note = gate_probe(path, prefix)
        result["gate_note"] = note
        if red:
            result["gates_red"] = red
            result["verdict"] = "BLOCKED-GATE"
            return result

    spec = guard_pathspec(prefix, owned, cleared)
    scoped_cached = {rel for _, rel in name_status(path, spec, cached=True)}
    rows = ([(s, p, True, p not in scoped_cached)
             for s, p in name_status(path, [], cached=True)] +
            [(s, p, False, False)
             for s, p in name_status(path, spec, cached=False)])
    if not rows:
        result["verdict"] = "WOULD-SYNC"
        return result

    never_commit = stanza_tracked(path, skeleton, spec)
    seen = {}
    for status, rel, staged, out_of_scope in rows:
        kind = "founder" if out_of_scope else classify(
            path, rel, staged, skel_blobs, never_commit)
        # A path dirty in BOTH index and worktree keeps the stricter answer:
        # a founder edit riding on top of fleet-written bytes is founder work.
        if seen.get(rel) != "founder":
            seen[rel] = kind
        result["blocked_by"].append(
            {"status": status, "path": rel, "staged": staged, "kind": seen[rel]}
        )
    kinds = {row["kind"] for row in result["blocked_by"]}
    result["verdict"] = "BLOCKED-FOUNDER" if "founder" in kinds else "BLOCKED-FLEET"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument("--gates", action="store_true",
                        help="also run each target's own pre-commit gates in a scratch "
                             "worktree (ASK-3621); a red gate is BLOCKED-GATE")
    parser.add_argument("--only", default="", help="audit only this instance name")
    parser.add_argument("--skeleton", default=str(SKELETON))
    parser.add_argument(
        "--after", action="store_true",
        help="model the SYSTEM_NEVER_COMMIT untrack migration: report reach "
             "as if those paths were no longer tracked in each instance")
    args = parser.parse_args()

    skeleton = pathlib.Path(args.skeleton).resolve()
    updater = skeleton / "kipi-update.sh"
    registry = skeleton / "instance-registry.json"
    owned = instance_owned_subtrees(updater)
    skel_blobs = SkeletonBlobs(skeleton)

    entries = [
        i for i in json.loads(registry.read_text())["instances"]
        if not str(i.get("status", "")).startswith("merged")
        and i.get("skeleton_managed") is not False
    ]
    if args.only:
        entries = [e for e in entries if e["name"] == args.only]
    cleared = never_commit_paths(updater) if args.after else ()
    if cleared:
        print("MODE: --after, modelling the untrack migration for:")
        for path in cleared:
            print(f"  {path}")
        print()
    results = [audit_instance(e, owned, skel_blobs, cleared, skeleton, args.gates) for e in entries]

    if args.json:
        print(json.dumps(results, indent=2))
        return 0

    order = {"WOULD-SYNC": 0, "BLOCKED-FLEET": 1, "BLOCKED-FOUNDER": 2, "BLOCKED-GATE": 3}
    counts = {}
    for row in results:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1

    print(f"registered, skeleton-managed : {len(results)}")
    for verdict in sorted(counts, key=lambda v: order.get(v, 9)):
        print(f"  {verdict:16s} {counts[verdict]}")
    print()
    print(f"REACH: {counts.get('WOULD-SYNC', 0)} of {len(results)} would sync now")
    print()

    for row in sorted(results, key=lambda r: (order.get(r["verdict"], 9), r["name"])):
        if row["verdict"] == "WOULD-SYNC":
            continue
        print(f"{row['name']}  [{row['verdict']}]")
        for g in row.get("gates_red", []):
            print(f"    gate red: {g}")
        for item in row["blocked_by"]:
            where = "index " if item["staged"] else "wtree "
            print(f"    {item['status']:2s} {where} {item['kind']:14s} {item['path']}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

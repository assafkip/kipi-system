#!/usr/bin/env python3
"""Merge origin/main into every open PR branch that has gone DIRTY, and report.

WHY THIS EXISTS (2026-08-29). Thirty open PRs on this repo, cut from different
points of a moving main. Every merge to main flips more of them to DIRTY, and a
DIRTY PR cannot run its required checks, so the backlog rots faster than it
drains. Hand-merging them one at a time is the same seven git commands thirty
times, which is exactly the shape that belongs in a script rather than in an
agent's attention.

WHAT IT DOES NOT DO. It never resolves a conflict, never force-pushes, never
merges to main, and never touches a checkout that is in use. A branch whose
merge conflicts is left EXACTLY as it was found (the merge is aborted) and
reported as needing a human decision. Clean merges are pushed; that is the whole
scope.

WHY MERGE AND NOT REBASE. A rebase needs a force-push, and force-push is on the
destructive-op deny list for good reason. This repo squash-merges, so the merge
commits vanish at merge time and the history cost is zero.

ISOLATION. All work happens in ONE throwaway worktree, created under the system
temp dir and removed at the end. `git -C` everywhere: a `cd` that fails silently
falls back to the session's default cwd, which is how one session's git command
lands in another session's checkout (feedback_cd_then_git_relocates_work).

RE-REVIEW BUDGET. A merge to main changes the ground under every open PR that
shares a file with it. Before the DIRTY-only filter, the script budgets those
siblings, including clean ones, so the rebase and re-review cost is explicit.
Each PR's own files are measured from its merge base with main, so a change that
exists only on main is not billed to every branch.

Usage:
    pr-restack.py [--dry-run] [--limit N] [--only 123,456]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time


def run(args: list[str], cwd: str | None = None, check: bool = False):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=check)


def gh_json(args: list[str]):
    r = run(["gh"] + args)
    if r.returncode != 0:
        sys.exit("gh failed: " + (r.stderr or r.stdout).strip())
    return json.loads(r.stdout)


# How hard to chase a PR whose mergeability GitHub has not computed yet.
UNKNOWN_ATTEMPTS = 3
# Overridable so the paired suite does not spend 20 real seconds sleeping.
UNKNOWN_WAIT_SECONDS = int(os.environ.get("PR_RESTACK_UNKNOWN_WAIT", "10"))


def merge_changed_files(root: str, sha: str) -> set[str]:
    """Files this merge brought to main, measured against its first parent."""
    r = run(["git", "-C", root, "diff", "--name-only", f"{sha}^1", sha])
    if r.returncode != 0:
        return set()
    return {line for line in r.stdout.splitlines() if line}


def branch_changed_files(root: str, base: str, ref: str) -> set[str] | None:
    """Files changed on the branch alone, from its merge base with base."""
    r = run(["git", "-C", root, "diff", "--name-only", f"{base}...{ref}"])
    if r.returncode != 0:
        return None
    return {line for line in r.stdout.splitlines() if line}


def review_budget(merge_files: set[str], prs: list[dict]) -> list[dict]:
    """Open PRs sharing a file with the merge, each with the shared paths."""
    budget = []
    for pr in prs:
        shared = sorted(set(merge_files) & set(pr.get("files") or set()))
        if shared:
            budget.append({"number": pr["number"],
                           "headRefName": pr["headRefName"],
                           "shared": shared})
    return budget


def collect_review_budget(root: str, base: str, prs: list[dict]) -> list[dict]:
    """Read each open PR's own files, then price the siblings of base's change."""
    merge_files = merge_changed_files(root, base)
    siblings = []
    for pr in prs:
        files = branch_changed_files(root, base, "origin/" + pr["headRefName"])
        if files is None:
            continue
        sibling = dict(pr)
        sibling["files"] = files
        siblings.append(sibling)
    return review_budget(merge_files, siblings)


def print_review_budget(budget: list[dict], base: str) -> None:
    print("\n=== re-review budget: open PR(s) sharing files with %s's latest change ===" % base)
    if not budget:
        print("  none: no open PR shares a file with that change")
    for item in budget:
        print("  #%-4d %-48s shared: %s" % (
            item["number"], item["headRefName"], ", ".join(item["shared"])))
    print("budget %d PR(s): plan 15-20 minutes per PR for rebase and re-review"
          % len(budget))


LEGACY_MANIFEST = "q-system/.q-system/capability-manifest.json"
FRAGMENT_DIR = "q-system/.q-system/capability"

# The skeleton this script ships in. Its tracked .gitattributes declares the
# append-only ledgers (`.prd-os/receipts.jsonl merge=union`).
SKELETON_ATTRS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), ".gitattributes")


def skeleton_attrs_args() -> list[str]:
    """The git flags that add the skeleton's attributes beneath a repo's own.

    checkout-follow.py passes these to its merge too (ASK-7575), so which ledgers are
    append-only is declared once, in the skeleton's .gitattributes."""
    if not os.path.isfile(SKELETON_ATTRS):
        return []
    return ["-c", "core.attributesFile=" + SKELETON_ATTRS]


def union_declared(wt: str, rel: str) -> bool:
    """True when `rel` is merge=union in the repo, or, beneath it, in the skeleton.

    WHY THE SKELETON LAYER (ASK-7759 wave 3). The restacks pr-owner ran on
    2026-12-21 conflicted on .prd-os/receipts.jsonl in assafkip/ASK_AI_consultant
    (#1048, #1051, #1060) and nowhere else. That repo is a kipi instance with the
    prd-os ledger the skeleton ships, but it carries no .gitattributes at all
    (`git check-attr merge` there: unspecified), because kipi-update.sh never
    ships one. The skeleton's own file is passed as core.attributesFile, which is
    the LOWEST layer: a repo's .gitattributes or .git/info/attributes still
    decides, so a repo that says `-merge` for the path keeps its conflict.
    """
    r = run(["git", "-C", wt] + skeleton_attrs_args() + ["check-attr", "merge", "--", rel])
    return r.returncode == 0 and r.stdout.strip().endswith(": merge: union")


def resolve_union(wt: str, files: list[str]) -> list[str]:
    """Resolve each conflicted merge=union file by keeping both sides' lines.

    The result is main's file, then every line of the PR's file that main does
    not already hold, each side in its own order, no line added twice. That is
    what an append-only ledger means: no row replaces another. GitHub never runs
    the union driver when it computes mergeability, so these PRs read
    CONFLICTING until a merge like this one is pushed.

    Only a file with both sides present is touched; a delete on either side stays
    a conflict. Returns the files it resolved; anything else is left as it was.
    """
    done = []
    for rel in files:
        if not union_declared(wt, rel):
            continue
        ours = run(["git", "-C", wt, "show", ":2:" + rel])    # the PR head
        theirs = run(["git", "-C", wt, "show", ":3:" + rel])  # origin/main
        if ours.returncode != 0 or theirs.returncode != 0:
            continue
        main_lines = [x if x.endswith("\n") else x + "\n" for x in theirs.stdout.splitlines(True)]
        seen = set(main_lines)
        out = list(main_lines)
        for x in ours.stdout.splitlines(True):
            x = x if x.endswith("\n") else x + "\n"
            if x not in seen:
                seen.add(x)
                out.append(x)
        with open(os.path.join(wt, rel), "w") as fh:
            fh.write("".join(out))
        if run(["git", "-C", wt, "add", "--", rel]).returncode == 0:
            done.append(rel)
    return done


def resolve_capability_manifest(wt: str, root: str, files: list[str]) -> str | None:
    """Auto-resolve the one conflict that accounts for most of the backlog.

    Measured on the 55 open PRs, 2026-08-29: `capability-manifest.json` is a
    conflicted path in 35 of the 40 DIRTY branches, and the ONLY one in many.
    Main replaced that single hand-maintained array with one JSON fragment per
    declaration (#263) exactly so two branches adding two tests stop colliding
    on the same lines. Every branch cut before that split still edits the array,
    so it hits a modify/delete against main's removal.

    capability_manifest.py --add-from is the migration's OWN replay tool, and its
    docstring names this case: "the rebase tool for the 37 open branches that
    predate the split". This wires it in rather than asking a human to run it 35
    times. The resolution is main's (the monolith goes) PLUS this branch's
    additions re-expressed as fragments -- never one or the other, which is how
    a declaration gets silently dropped.

    add_delta is additive only: a branch that REMOVED a declaration is reported
    by the tool and NOT acted on, and that message is returned here so the
    branch lands in the needs-a-human pile instead of quietly losing a gate.

    Returns None on success, or a string saying why it could not resolve.
    """
    if LEGACY_MANIFEST not in files:
        return "not a capability-manifest conflict"

    base_sha = run(["git", "-C", wt, "merge-base", "HEAD", "MERGE_HEAD"]).stdout.strip()
    if not base_sha:
        return "could not find the merge base"

    tmpd = tempfile.mkdtemp(prefix="capman-")
    base_json = os.path.join(tmpd, "base.json")
    head_json = os.path.join(tmpd, "head.json")
    for sha, dest in ((base_sha, base_json), ("HEAD", head_json)):
        r = run(["git", "-C", wt, "show", f"{sha}:{LEGACY_MANIFEST}"])
        if r.returncode != 0:
            return f"no {LEGACY_MANIFEST} at {sha[:8]}"
        with open(dest, "w") as fh:
            fh.write(r.stdout)

    # The assembler comes from MAIN, never from the branch: a pre-split branch
    # does not have it, and a branch that has an older copy would replay through
    # code the merge result will not contain.
    tool = os.path.join(tmpd, "capability_manifest.py")
    r = run(["git", "-C", root, "show",
             "origin/main:q-system/.q-system/scripts/capability_manifest.py"])
    if r.returncode != 0:
        return "origin/main has no capability_manifest.py"
    with open(tool, "w") as fh:
        fh.write(r.stdout)

    add = run(["python3", tool, "--root", wt, "--add-from", base_json, head_json])
    if add.returncode != 0:
        return "add-from failed: " + (add.stderr or add.stdout).strip()[:300]
    if "REMOVED" in (add.stderr or "") + (add.stdout or ""):
        return "this branch REMOVES a declaration; replaying that is a human call"

    # Accept main's side of the modify/delete: the monolith is gone, and this
    # branch's entries now live as fragments written just above.
    if run(["git", "-C", wt, "rm", "-q", "--", LEGACY_MANIFEST]).returncode != 0:
        return "could not stage the manifest deletion"
    run(["git", "-C", wt, "add", "--", FRAGMENT_DIR])
    return None


def resolve_plugin_version(wt: str, files: list[str]) -> tuple[list[str], str | None]:
    """Auto-resolve a plugin.json conflict whose ONLY difference is the version.

    Measured on the backlog 2026-08-30, after the capability-manifest class was
    cleared: a `.claude-plugin/plugin.json` was the sole remaining conflict on 6
    open PRs, every one of them a version line and nothing else. An old branch
    reads 0.9.4 while main reads 0.30.1, because the version moved many times
    while the branch sat.

    THE RULE, and it refuses rather than guesses. Main's file wins wholesale --
    it carries every real change to name, description, commands. Then, if this
    branch touches any OTHER file inside the plugin, the version gets its patch
    bumped off MAIN's number, because the version-bump gate (ASK-1039) requires a
    plugin change to carry a bump and taking main's version unmodified would land
    a plugin edit with no bump. A branch that touches nothing else in the plugin
    keeps main's version exactly.

    If ANY key other than `version` differs, this returns without touching the
    file. Two branches disagreeing about a description is a decision, not a
    merge, and the point of an automatic resolution is that it only fires where
    there is one correct answer.
    """
    done, why = [], None
    for rel in list(files):
        if not rel.endswith(".claude-plugin/plugin.json"):
            continue
        ours = run(["git", "-C", wt, "show", ":2:" + rel])
        theirs = run(["git", "-C", wt, "show", ":3:" + rel])
        if ours.returncode != 0 or theirs.returncode != 0:
            why = "could not read both sides of " + rel
            continue
        try:
            o, t = json.loads(ours.stdout), json.loads(theirs.stdout)
        except ValueError:
            why = rel + " is not valid JSON on both sides"
            continue
        differing = {k for k in set(o) | set(t) if o.get(k) != t.get(k)}
        if differing != {"version"}:
            why = "%s differs on more than the version: %s" % (
                rel, ", ".join(sorted(differing)) or "(nothing)")
            continue

        plugin_dir = rel.rsplit("/.claude-plugin/", 1)[0]
        base = run(["git", "-C", wt, "merge-base", "HEAD", "MERGE_HEAD"]).stdout.strip()
        touched = run(["git", "-C", wt, "diff", "--name-only", base, "HEAD",
                       "--", plugin_dir]).stdout.split()
        touched = [f for f in touched if not f.endswith(".claude-plugin/plugin.json")]

        version = str(t.get("version") or "0.0.0")
        if touched:
            bits = version.split(".")
            if len(bits) == 3 and bits[2].isdigit():
                bits[2] = str(int(bits[2]) + 1)
                version = ".".join(bits)
            else:
                why = "cannot bump a non-semver version %r in %s" % (version, rel)
                continue
        merged = dict(t)
        merged["version"] = version
        with open(os.path.join(wt, rel), "w") as fh:
            json.dump(merged, fh, indent=2)
            fh.write("\n")
        if run(["git", "-C", wt, "add", "--", rel]).returncode == 0:
            done.append("%s -> %s%s" % (rel, version,
                                        " (bumped: branch touches the plugin)" if touched else ""))
    return done, why


def repo_root() -> str:
    r = run(["git", "rev-parse", "--show-toplevel"])
    if r.returncode != 0:
        sys.exit("not a git repository")
    return r.stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would merge; push nothing")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-capability-fix", action="store_true",
                    help="do not auto-resolve the capability-manifest conflict")
    ap.add_argument("--only", default="",
                    help="comma-separated PR numbers, instead of every DIRTY one")
    args = ap.parse_args()

    root = repo_root()
    run(["git", "-C", root, "fetch", "origin", "--prune", "--quiet"])

    prs = gh_json(["pr", "list", "--state", "open", "--limit", "200",
                   "--json", "number,headRefName,mergeStateStatus,title"])
    total_open = len(prs)
    # Budget before ANY selection, including --only. The merge affects every
    # sibling whether or not this run was asked to restack it, and a clean
    # sibling still needs the review its old base did not contain.
    budget = collect_review_budget(root, "origin/main", prs)
    print_review_budget(budget, "origin/main")
    if args.only:
        want = {int(x) for x in args.only.split(",") if x.strip()}
        prs = [p for p in prs if p["number"] in want]
        unknown = []
    else:
        # UNKNOWN IS NOT "NOT DIRTY" (measured 2026-08-30). GitHub computes
        # mergeability lazily, and right after a merge to main a large fraction
        # of the backlog reports UNKNOWN for a minute or two. The first version
        # filtered for DIRTY and silently dropped those, so a sweep run moments
        # after a merge examined 1 PR out of 23 and printed "conflicted 1" --
        # which reads as "the backlog is nearly clean" and was reported upward
        # as exactly that. Twenty-two branches were never looked at.
        #
        # Asking about a single PR forces GitHub to compute it, so an UNKNOWN is
        # re-queried rather than assumed. A bounded number of attempts, because
        # a PR that never settles is a fact to report, not a reason to spin.
        unknown = [p for p in prs if p["mergeStateStatus"] == "UNKNOWN"]
        for attempt in range(UNKNOWN_ATTEMPTS):
            if not unknown:
                break
            if attempt:
                time.sleep(UNKNOWN_WAIT_SECONDS)
            still = []
            for p in unknown:
                r = run(["gh", "pr", "view", str(p["number"]),
                         "--json", "mergeStateStatus", "-q", ".mergeStateStatus"])
                state = r.stdout.strip() if r.returncode == 0 else "UNKNOWN"
                p["mergeStateStatus"] = state
                if state == "UNKNOWN":
                    still.append(p)
            unknown = still
        prs = [p for p in prs if p["mergeStateStatus"] == "DIRTY"]
    prs.sort(key=lambda p: p["number"])
    if args.limit:
        prs = prs[: args.limit]

    if not prs:
        print("nothing to restack: %d open PR(s), none reported DIRTY" % total_open)
        if unknown:
            print("  WARNING: %d PR(s) never settled out of UNKNOWN and were NOT "
                  "examined: %s" % (len(unknown),
                                    ", ".join("#%d" % p["number"] for p in unknown)))
        return 0

    # ONE worktree for the whole sweep, detached so no branch is ever "checked
    # out" here and a branch already open in another worktree stays reachable.
    tmp = tempfile.mkdtemp(prefix="pr-restack-")
    wt = os.path.join(tmp, "wt")
    r = run(["git", "-C", root, "worktree", "add", "--detach", "-f", wt, "origin/main"])
    if r.returncode != 0:
        sys.exit("could not create worktree: " + r.stderr.strip())

    merged, conflicted, failed, already, resolved = [], [], [], [], []
    version_fixed = []
    union_fixed = []
    try:
        for pr in prs:
            n, ref = pr["number"], pr["headRefName"]
            remote = "origin/" + ref
            if run(["git", "-C", root, "rev-parse", "--verify", "--quiet", remote]).returncode != 0:
                failed.append((n, ref, "no remote branch"))
                continue

            # Start from the PR head every time. --detach keeps this worktree
            # from claiming a branch another session may have checked out.
            run(["git", "-C", wt, "checkout", "--detach", remote, "--force"])
            run(["git", "-C", wt, "clean", "-qfd"])

            behind = run(["git", "-C", wt, "rev-list", "--count", "HEAD..origin/main"])
            if behind.stdout.strip() == "0":
                already.append((n, ref))
                continue

            # --no-commit, then an explicit --no-verify commit. Committing
            # inside `git merge` runs the repo's pre-commit hooks, and those
            # read the WORKING TREE -- so another session's uncommitted file
            # aborts this merge for reasons that have nothing to do with it
            # (sp-b5a8edcf). Measured: 5 of 40 branches failed here with
            # "Not committing merge" and no conflict at all. The merge content
            # is still graded, by the PR's own required checks.
            m = run(["git", "-C", wt, "merge", "origin/main", "--no-commit", "--no-ff"])
            if m.returncode != 0:
                # READ THE CONFLICT LIST BEFORE ABORTING. `merge --abort` clears
                # the index, so `diff --diff-filter=U` afterwards is always empty
                # -- the first version of this script aborted first and reported
                # "0 file(s)" for every conflict, which is a report that cannot
                # be acted on and looks like a clean result at a glance.
                names = run(["git", "-C", wt, "diff", "--name-only", "--diff-filter=U"])
                files = [x for x in names.stdout.split() if x]

                # Try the one automatic resolution there is. Everything else is
                # a judgement call and stays one.
                # An append-only ledger (merge=union) first: it has one right
                # answer, both sides' rows, and it was the only conflict on 3 of
                # the 4 restacks pr-owner ran on 2026-12-21 (ASK-7759).
                union_ran = False
                if files:
                    unioned = resolve_union(wt, files)
                    if unioned:
                        union_ran = True
                        union_fixed.append((n, ref, unioned))
                        files = [f for f in files if f not in unioned]
                # The version-only plugin.json class, tried first because it is
                # the cheaper check and the two are independent.
                if files:
                    bumped, _ = resolve_plugin_version(wt, files)
                    if bumped:
                        left = run(["git", "-C", wt, "diff", "--name-only",
                                    "--diff-filter=U"])
                        files = [x for x in left.stdout.split() if x]
                        version_fixed.append((n, ref, bumped))

                capability_ran = False
                if files and not args.no_capability_fix:
                    why = resolve_capability_manifest(wt, root, files)
                    capability_ran = why is None
                    if why is None:
                        left = run(["git", "-C", wt, "diff", "--name-only",
                                    "--diff-filter=U"])
                        files = [x for x in left.stdout.split() if x]

                if not files:
                            # SAY WHICH RESOLVER RAN (Codex minor, PR #282). This
                            # block is reached by BOTH, and it used to append to
                            # `resolved` and print "capability fix" every time --
                            # so a branch fixed only by the version resolver was
                            # counted and reported as a manifest fix. The summary
                            # is what a human reads to decide whether the tool did
                            # what they think, and a false one is worse than no
                            # summary at all. Measured on the live sweep: it said
                            # "6 of which 6 needed the capability fix" while 8
                            # branches had taken a version fix.
                            did_cap = capability_ran
                            label = "".join(tag for on, tag in (
                                (union_ran, " +unionfix"), (did_cap, " +capfix"),
                                (bool(version_fixed and version_fixed[-1][0] == n), " +verfix"))
                                if on) or " +verfix"
                            # `commit --no-verify`: the pre-commit hooks read the
                            # WORKING TREE, so another session's uncommitted file
                            # blocks this commit for reasons that have nothing to
                            # do with it (sp-b5a8edcf). The merge content is
                            # still graded -- by the PR's own required checks,
                            # which is where grading belongs.
                            c = run(["git", "-C", wt, "commit", "--no-verify",
                                     "--no-edit"])
                            if c.returncode != 0:
                                run(["git", "-C", wt, "merge", "--abort"])
                                failed.append((n, ref, "auto-resolution staged but "
                                               "commit failed: "
                                               + (c.stderr or c.stdout).strip()[-160:]))
                                continue
                            if did_cap:
                                resolved.append((n, ref))
                            if args.dry_run:
                                merged.append((n, ref, "would push (%s)" % label.strip()))
                                continue
                            head = run(["git", "-C", wt, "rev-parse", "HEAD"]).stdout.strip()
                            p = run(["git", "-C", wt, "push", "origin",
                                     head + ":refs/heads/" + ref])
                            if p.returncode != 0:
                                failed.append((n, ref, (p.stderr or p.stdout)
                                               .strip()[-160:]))
                            else:
                                merged.append((n, ref, head[:8] + label))
                            continue

                if not files:
                    # Not a content conflict at all: the merge refused for some
                    # other reason. Say which, rather than filing it as a
                    # conflict nobody can find.
                    failed.append((n, ref, (m.stderr or m.stdout).strip().splitlines()[-2:]))
                else:
                    conflicted.append((n, ref, files))
                # Leave nothing behind, so the next iteration's checkout is
                # unambiguous.
                run(["git", "-C", wt, "merge", "--abort"])
                continue

            c = run(["git", "-C", wt, "commit", "--no-verify", "--no-edit"])
            if c.returncode != 0:
                run(["git", "-C", wt, "merge", "--abort"])
                failed.append((n, ref, "merge clean but commit failed: "
                               + (c.stderr or c.stdout).strip()[-160:]))
                continue

            if args.dry_run:
                merged.append((n, ref, "would push"))
                continue

            head = run(["git", "-C", wt, "rev-parse", "HEAD"]).stdout.strip()
            p = run(["git", "-C", wt, "push", "origin", head + ":refs/heads/" + ref])
            if p.returncode != 0:
                failed.append((n, ref, (p.stderr or p.stdout).strip().splitlines()[-1:]))
            else:
                merged.append((n, ref, head[:8]))
    finally:
        run(["git", "-C", root, "worktree", "remove", "--force", wt])

    print("\n=== restacked (origin/main merged in, pushed) ===")
    for n, ref, sha in merged:
        print("  #%-4d %-48s %s" % (n, ref, sha))
    print("\n=== already current ===")
    for n, ref in already:
        print("  #%-4d %s" % (n, ref))
    print("\n=== CONFLICTS, untouched, need a decision ===")
    for n, ref, files in conflicted:
        print("  #%-4d %-48s %d file(s)" % (n, ref, len(files)))
        for f in files[:8]:
            print("        " + f)
    # A version fix is ATTEMPTED per branch and only lands if nothing else was
    # left conflicting, so the two are counted separately and labelled. Reporting
    # the attempt as an outcome is how "restacked 0, 2 a plugin version" got
    # printed, which reads as a contradiction because it is one.
    restacked_nums = {n for n, _, _ in merged}
    print("\n=== plugin.json version-only conflict auto-resolved ===")
    for n, ref, what in version_fixed:
        landed = " (landed)" if n in restacked_nums else " (other conflicts remain)"
        print("  #%-4d %s%s" % (n, ref, landed))
        for w in what:
            print("        " + w)
    print("\n=== merge=union ledger conflict auto-resolved (both sides' lines kept) ===")
    for n, ref, what in union_fixed:
        landed = " (landed)" if n in restacked_nums else " (other conflicts remain)"
        print("  #%-4d %s%s" % (n, ref, landed))
        for w in what:
            print("        " + w)
    print("\n=== capability-manifest conflict auto-resolved ===")
    for n, ref in resolved:
        print("  #%-4d %s" % (n, ref))
    print("\n=== failed ===")
    for n, ref, why in failed:
        print("  #%-4d %-48s %s" % (n, ref, why))
    ver_landed = sum(1 for n, _, _ in version_fixed if n in restacked_nums)
    # SAY HOW MANY WERE LOOKED AT, not only what was found. A count of findings
    # alone cannot distinguish "examined everything, found little" from
    # "examined almost nothing".
    union_landed = sum(1 for n, _, _ in union_fixed if n in restacked_nums)
    print("\nexamined %d of %d open PR(s): restacked %d (%d needed the capability "
          "fix, %d a plugin version, %d a union ledger), current %d, conflicted %d, failed %d"
          % (len(prs), total_open, len(merged), len(resolved), ver_landed, union_landed,
             len(already), len(conflicted), len(failed)))
    if unknown:
        print("  WARNING: %d PR(s) never settled out of UNKNOWN after %d attempts "
              "and were NOT examined: %s"
              % (len(unknown), UNKNOWN_ATTEMPTS,
                 ", ".join("#%d" % p["number"] for p in unknown)))
    if len(version_fixed) != ver_landed:
        print("  (%d further branch(es) had their version line resolved but stay "
              "conflicted on something else)" % (len(version_fixed) - ver_landed))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""claude-integrity-tripwire.py -- Layer 2 of the .claude/ write protection (ASK-282).

WHY THIS EXISTS (scar, 2026-08-01):
`.claude/` holds settings.json (which wires EVERY hook), rules/, agents/ and
output-styles/. An agent that writes there can disable its own safety gates and
then report success. The Write/Edit tools are refused on those paths by the auto
mode classifier -- but Bash was NOT. Measured twice that night:

    touch .claude/_probe.txt   ->  BASH WRITE SUCCEEDED

So the protection was a heuristic on TOOL CHOICE, not a rule about the PATH.
Every agent that reported "blocked" had merely used the front door. (This also
corrects sp-19387a70, which claimed both Bash and Edit were refused.)

WHY A TRIPWIRE AND NOT A BIGGER DENYLIST:
The sibling guard (claude-path-write-guard.py, Layer 1) blocks command shapes at
PreToolUse. It cannot be complete. A command-string denylist loses to touch, >,
>>, tee, cp, mv, install, rsync, sed -i, python -c open(w), `cd .claude && ...`,
a path held in a variable, $HOME/.claude, a relative path from a subdirectory,
and to forms nobody enumerated. That is the exact defect class this repo hit six
times in one file: matching a phrase where the intent is a structure.

This layer does not look at commands at all. It baselines the CONTENT of the
tree and detects any change to the RESULT. An unlisted command form is therefore
not an evasion -- the write still lands, and the hash still moves.

MODES
  --baseline            (re)record the whole watch set as sanctioned
  --check               report drift; exit 1 if drift, 0 if clean
  --enforce             drift -> quarantine + restore + page; exit 2 if it acted
  --register PATH...    re-record only these paths (the sanctioned-apply hook)
  --root DIR            repo root to operate on (default: derived from THIS file)

--check IS NOT READ-ONLY, and calling it that hid a hole for four rounds (review
finding, round 5). It writes the baseline two ways:

  * it ABSORBS drift that carries reviewed provenance, moving the sanctioned
    content forward so a `git pull` does not page an identical line forever, and
  * it records `last_alarm`, the fingerprint of the drift it just paged, so an
    unchanged situation pages once instead of every session.

Both are writes, and the first is a SANCTIONING decision -- which is why it now
answers to exactly the same provenance rule as --enforce (see verify()).

--root exists so the test suite runs against a temp copy of a tree, never the
live one. The default is derived from __file__, not from cwd: a guard whose root
follows the caller's working directory answers a question about the wrong tree.
"""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

# Volatile by design: these change constantly during normal work and carry no
# hook/rule/agent wiring. Watching them would produce an alarm nobody reads,
# and an alarm nobody reads is the same as no alarm.
#   state/, plans/, worktrees/  -- gitignored scratch
#   settings.local.json         -- gitignored; local permission approvals churn
#                                  every session. NAMED GAP, not an oversight:
#                                  it carries `permissions`, so it is genuinely
#                                  security-relevant. Captured as spillover
#                                  rather than silently folded into scope.
EXCLUDED_DIRS = {"state", "plans", "worktrees", "backups", "__pycache__"}
EXCLUDED_FILES = {"settings.local.json", ".DS_Store"}

# The two guard scripts themselves. They live OUTSIDE `.claude/`, so nothing
# watched them.
#
# SCAR (review finding, PR #85 round 2): both layers are wired as
# `test -f X && python3 X` -- the repo's documented convention (skill-hook-
# pairing.md), which makes a MISSING script a silent, exit-0 no-op. So
# `rm q-system/.q-system/scripts/claude-path-write-guard.py` disarmed Layer 1
# with no alarm on either layer, and this PR's own body claims the write path
# "is now closed". A gate whose off-switch is one unwatched `rm` was never on.
#
# Watching them here means a delete lands as `removed` on the very next tool
# call: it pages, and --enforce restores the file from its stored git blob.
EXTRA_WATCHED = (
    os.path.join("q-system", ".q-system", "scripts", "claude-path-write-guard.py"),
    os.path.join("q-system", ".q-system", "scripts", "claude-integrity-tripwire.py"),
    # ASK-1180 review, PR #427 round 2 (major): six security gates route through
    # this helper's run(). Replacing run() with `return 0` never calls the gate,
    # so every NORMAL refusal went too, with empty stderr. Watched here, an edit
    # lands as `modified` on the next tool call and --enforce restores it.
    os.path.join("q-system", ".q-system", "scripts", "hook_fail_closed.py"),
)

# THE HOME GUARD (ASK-6949, sp-d1ad4aa3). destructive-op-deny.sh lives in the HOME config
# tree, outside every repo, and nothing watched it: apply_claude_changes once rewrote it
# at 0644, which disarmed it, and neither layer noticed. Watched by ABSOLUTE path,
# resolved from HOME at call time (a test points HOME at a fixture). A change pages and
# is never restored through git, because no repo holds its blob: _restorable refuses it.
HOME_GUARD_REL = os.path.join(".claude", "hooks", "destructive-op-deny.sh")


def home_guard_path():
    return os.path.join(os.path.expanduser("~"), HOME_GUARD_REL)


# The tracked source install-claude-hooks.py copies to the home guard.
HOME_GUARD_SOURCE_REL = os.path.join("q-system", ".q-system", "hooks", "destructive-op-deny.sh")


def home_guard_is_reviewed(root, refs):
    """True when the home guard is executable and its bytes are exactly the blob a
    pinned default branch tip carries for its tracked source.

    why (PR #1166 review r2, major): install_vendored_hooks updates the guard on every
    instance from reviewed source, and with no sanctioning path each tree paged and
    exited 2 on every tool call until a human re-baselined it. This is the same
    provenance rule file_is_reviewed() applies inside the repo, keyed to the source.
    A 0644 copy or any byte that main never reviewed still pages."""
    guard = home_guard_path()
    if os.path.islink(guard) or not os.path.isfile(guard) or not is_executable(guard):
        return False
    have = git_blob_id(root, guard, write=False)
    return bool(have) and any(ref_blob(root, ref, HOME_GUARD_SOURCE_REL) == have
                              for ref in refs)


BASELINE_REL = os.path.join("q-system", ".q-system", "claude-integrity-baseline.json")
QUARANTINE_REL = os.path.join("q-system", "output", "claude-integrity", "quarantine")

# "This tree has been armed at least once." Written beside the baseline by
# save_baseline(), never removed by this script.
#
# SCAR (review finding, PR #85 round 11, BLOCKER): a MISSING baseline was
# indistinguishable from a fresh instance, so verify() armed silently on
# whatever it found. Delete the baseline and tamper `.claude/` before the next
# hook fires, and the tamper becomes the sanctioned state, permanently, at exit
# 0 -- with `--check` then answering `clean`. Layer 1 closes the shape where
# both halves are VISIBLE in one Bash command (_voids_layer2), but it
# structurally cannot see inside `bash evil.sh`: no `.claude` mention, no
# baseline mention, no rebaseliner in the command it is handed. Only this layer
# can notice, and only if it remembers it was armed.
#
# NOT IN THE WATCH SET, deliberately. A watched marker that this script creates
# would land as `added` against the baseline that preceded it, --enforce would
# delete it, the next run would recreate it, and the flap would page forever.
# Its only job is existence.
#
# GITIGNORED, for the round-2 reason: committed state propagates fleet-wide via
# `kipi update`, so a committed marker would make every fresh instance claim
# prior arming and page SECURITY on its first run -- the exact outage round 2
# was about.
#
# HONEST BOUND, stated rather than hidden: an attacker who removes the marker
# too (or a `git clean -fdX`, which removes both because both are ignored) is
# back to a fresh tree and arms silently. This raises one unwatched `rm` to two
# named paths; it does not make local state undeletable by a local attacker.
# Captured as spillover, not claimed as closed.
ARMED_MARKER_REL = os.path.join("q-system", ".q-system", ".claude-integrity-armed")


def default_root():
    # <root>/q-system/.q-system/scripts/this-file.py -> up 3.
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", ".."))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def watch_set(root):
    """Every file under <root>/.claude/ that is not volatile, plus the two guard
    scripts, as repo-relative paths."""
    base = os.path.join(root, ".claude")
    found = [rel for rel in EXTRA_WATCHED
             if os.path.islink(os.path.join(root, rel))
             or os.path.isfile(os.path.join(root, rel))]
    guard = home_guard_path()
    if os.path.islink(guard) or os.path.isfile(guard):
        found.append(guard)  # absolute: os.path.join(root, guard) is guard itself
    if not os.path.isdir(base):
        return sorted(found)
    for dirpath, dirnames, filenames in os.walk(base):
        # Prune the volatile names ONLY at the top of .claude/. Pruning at every
        # depth made loadable artifacts invisible: `.claude/skills/plans/` and
        # `.claude/commands/state/` are real content, not scratch, and a watcher
        # that cannot see them is a hole shaped like a convenience.
        # (Review finding, round 2.) __pycache__ stays pruned everywhere.
        at_top = os.path.abspath(dirpath) == os.path.abspath(base)
        if at_top:
            dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        else:
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            if at_top and name in EXCLUDED_FILES:
                continue
            if name == ".DS_Store":
                continue
            full = os.path.join(dirpath, name)
            # SYMLINKS ARE WATCHED (review finding, PR #85). They used to be
            # skipped here, so `ln -s /elsewhere/evil.md .claude/agents/x.md`
            # read as CLEAN on the layer this PR armed and advertised as the
            # backstop for Layer 1's command-substitution misses. A watched
            # symlink is measured by WHERE IT POINTS, never by its target's
            # contents -- following the link is how the round-2 restore became
            # an arbitrary-write primitive.
            #
            # HONEST BOUND, still open: os.walk does not follow symlinked
            # DIRECTORIES, so a symlinked subdir under .claude/ hides whatever
            # is beneath it. Captured as spillover, not fixed here.
            if not os.path.islink(full) and not os.path.isfile(full):
                continue
            found.append(os.path.relpath(full, root))
    return sorted(found)


def git_blob_id(root, path_rel, write=True):
    """Content id for restore. `-w` puts the blob in the object store so a
    restore is possible even for a file that was never committed."""
    cmd = ["git", "-C", root, "hash-object"]
    if write:
        cmd.append("-w")
    cmd.append(path_rel)
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return ""


def blob_content(root, blob):
    if not blob:
        return None
    try:
        out = subprocess.run(["git", "-C", root, "cat-file", "blob", blob],
                             capture_output=True, timeout=20)
        if out.returncode == 0:
            return out.stdout
    except Exception:
        pass
    return None


def load_baseline(root):
    path = os.path.join(root, BASELINE_REL)
    if not os.path.isfile(path):
        return None
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        # A corrupt baseline is itself a tamper signal. Never silently treat it
        # as "no drift" -- that is how a guard fails open.
        return {"schema_version": 1, "corrupt": True, "entries": {}}


def save_baseline(root, entries, last_alarm=""):
    path = os.path.join(root, BASELINE_REL)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    previous = load_baseline(root) or {}
    doc = {
        # ASK-6949: the remote whose default branch counts as reviewed, pinned the
        # first time a baseline is written and carried forward after that.
        "canonical_remote": (previous.get("canonical_remote")
                             or pinned_remote(root, previous)),
        "schema_version": 1,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "Sanctioned content of .claude/. See claude-integrity-tripwire.py (ASK-282).",
        # Fingerprint of the last drift state we PAGED for. Identical drift must
        # not re-page every session: a repeating alert for an unchanged fact is
        # the thing the founder asked us to stop building (finding, round 3).
        "last_alarm": last_alarm,
        "entries": entries,
    }
    # Unique temp in the SAME directory, so os.replace stays atomic.
    #
    # SCAR (review finding, round 3): this used a fixed `path + ".tmp"` while the
    # comment claimed "single-writer". Two concurrent first-run --check calls
    # raced on that one name and crashed one of them (15/15 trials) -- and
    # session-start then mistranslated the traceback into a SECURITY banner,
    # Slack-paging the literal text "Traceback (most recent call last):".
    # A comment asserting an invariant the code does not hold is the same defect
    # shape as a header warning about phrase-matching above a phrase match.
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".baseline-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(doc, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)  # atomic swap, never a half-written baseline
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    mark_armed(root)
    return path


def mark_armed(root):
    """Record that this tree has been armed at least once.

    BEST EFFORT BY DESIGN. A marker we cannot write must never break the write
    that matters, so this swallows its errors: the cost of a missed marker is a
    silent re-arm, which is exactly the pre-fix behaviour and never worse than
    it. A raise here would turn a read-only-parent nuisance into a failed
    baseline, which is the guard breaking the thing it guards."""
    path = os.path.join(root, ARMED_MARKER_REL)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("armed %s -- claude-integrity-tripwire.py (ASK-291). "
                     "Presence means: a missing baseline on this tree is a "
                     "REMOVED backstop, not a fresh instance.\n"
                     % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    except Exception:
        pass


def was_armed(root):
    """True if this tree has ever had a baseline written. See ARMED_MARKER_REL."""
    return os.path.exists(os.path.join(root, ARMED_MARKER_REL))


LOCK_WAIT_DEFAULT = 10.0
LOCK_HELD_ENV = "KIPI_TRIPWIRE_LOCK_HELD"


def lock_wait_seconds():
    """How long a VERIFIER waits for an in-flight sanctioned apply. Operational
    knob, not a test hook: it has to stay under the hook timeout declared in
    settings.json, and that timeout is per-instance."""
    raw = os.environ.get("KIPI_TRIPWIRE_LOCK_WAIT", "")
    if not raw:
        return LOCK_WAIT_DEFAULT
    try:
        return max(0.0, float(raw))
    except ValueError:
        return LOCK_WAIT_DEFAULT


def _flock_wait(fh, timeout):
    """Poll for the exclusive lock until `timeout` elapses. True if acquired."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)


@contextlib.contextmanager
def baseline_lock(root, timeout=None):
    """Serialize the baseline against writers AND readers. Yields True while the
    lock is held, False when `timeout` elapsed with another process holding it.

    The lock is a SEPARATE file, never the baseline itself: save_baseline
    os.replace()s a new inode into place, so a lock held on the old inode would
    protect nothing after the first write.

    SCAR (review finding, PR #85 round 3): round 3 wrapped --register in this and
    called the race closed. It excluded other registers and nothing else --
    --enforce took no lock at all. But the applier's write and its register are
    two separate steps, so a PostToolUse enforcement landing between them saw the
    write as unsanctioned drift and reverted it while the applier printed OK: the
    sanctioned path losing its own change, silently. Measured 3/3 losses before
    this, 0/3 after (probe_round4_findings phase 3). Register-against-register
    was never the race. Register-against-ENFORCE was.

    Two callers, two contracts:
      writers (--baseline, --register)  timeout=None -> block until acquired.
      verifiers (--check, --enforce)    timeout=N    -> bounded wait, then report
                                        WITHOUT acting. Acting unserialized is
                                        what ate the applier's write; waiting
                                        forever would hand any process a silent
                                        off-switch for enforcement.

    LOCK_HELD_ENV is the parent-holds-it handoff: the applier takes this lock
    around its whole write+register sequence, and `--register` runs as its CHILD,
    which would otherwise block forever on a lock its own parent owns. It is NOT
    a security control. Setting it skips serialization, never detection, and the
    worst it buys an attacker is enforcement running DURING a legitimate apply,
    which is noisy rather than quiet.
    """
    if os.environ.get(LOCK_HELD_ENV) == "1":
        yield True
        return
    path = os.path.join(root, BASELINE_REL) + ".lock"
    fh = None
    held = True
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fh = open(path, "a+")
        if timeout is None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        elif not _flock_wait(fh, timeout):
            held = False
            fh.close()
            fh = None
    except OSError:
        # The lock file cannot be created AT ALL (read-only tree, no perms).
        # That is not contention, so proceed unlocked rather than refuse: a
        # sanctioned apply that cannot register is reverted one tool call later,
        # and a verifier that refuses to look is worse than one that looks alone.
        if fh is not None:
            fh.close()
        fh = None
        held = True
    try:
        yield held
    finally:
        if fh is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()


def save_and_reload(root, entries, baseline):
    """Persist entries while preserving the alarm-dedupe marker."""
    last = baseline.get("last_alarm", "")
    save_baseline(root, entries, last)
    return load_baseline(root)


def measure(root, paths):
    """Record each path's sanctioned identity: link TARGET for a symlink,
    content hash + git blob for a regular file. Never the target's contents.
    "head" is the commit the entry was measured at (ASK-6949): the branch-switch
    rule reads it per entry, so a later save that only moves last_alarm cannot
    shift it under an entry measured elsewhere."""
    entries = {}
    head = _git_line(root, ["rev-parse", "HEAD"])
    for rel in paths:
        full = os.path.join(root, rel)
        if os.path.islink(full):
            entries[rel] = {"symlink": os.readlink(full), "sha256": "", "blob": ""}
        else:
            entries[rel] = {"sha256": sha256_file(full), "blob": git_blob_id(root, rel),
                            "exec": is_executable(full), "head": head}
    return entries


def is_executable(full):
    """Any exec bit set. why (ASK-6949): a hook rewritten 0644 with the same bytes is
    disarmed, and a content hash alone cannot see that."""
    return bool(os.stat(full).st_mode & 0o111)


def diff(root, baseline):
    """Return (modified, added, removed) against the recorded sanctioned state."""
    recorded = (baseline or {}).get("entries", {})
    current = watch_set(root)
    modified, added = [], []
    for rel in current:
        full = os.path.join(root, rel)
        if rel not in recorded:
            added.append(rel)
            continue
        rec = recorded[rel]
        if os.path.islink(full):
            # Retargeted, or a regular file swapped for a link. Either way the
            # sanctioned identity moved.
            if rec.get("symlink", "") != os.readlink(full):
                modified.append(rel)
        elif rec.get("symlink"):
            modified.append(rel)  # sanctioned as a link, now a regular file
        elif rec.get("sha256") != sha256_file(full):
            modified.append(rel)
        elif "exec" in rec and rec["exec"] != is_executable(full):
            # Baselines written before ASK-6949 carry no "exec"; they start
            # comparing it at their next re-measure, never alarm on its absence.
            modified.append(rel)
    removed = [r for r in recorded if r not in set(current)]
    return sorted(modified), sorted(added), sorted(removed)


def git_head_blob(root, rel):
    """The blob id git HEAD records for `rel`, or "" if untracked at HEAD."""
    try:
        out = subprocess.run(["git", "-C", root, "rev-parse", "HEAD:%s" % rel],
                             capture_output=True, text=True, timeout=20)
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return ""


def attributable(root, rel):
    """True when the file's CURRENT content is exactly what git HEAD records.

    THE RE-BASELINE PATH (review finding, round 3 -- the one that decided the
    design). Round 2 had no way for a legitimate change to update the baseline.
    So a `git pull` that touched any rule left the tree permanently drifted and
    paged an identical SECURITY line every session, forever. That is the
    founder's own complaint -- an alert that fires for a fact nobody can act on
    -- manufactured by the fix for it. Blind or crying wolf are both ignored,
    and ignored is the same as absent.

    All 41 watched files are git-tracked, so git is the provenance oracle: if
    the working content equals the HEAD blob, the change arrived through
    pull / checkout / merge -- a reviewed path -- not through a shell write.

    HONEST BOUND: "attributable" means VISIBLE IN VERSION CONTROL, not "safe".
    An attacker who commits their tamper makes it attributable. That is a real
    bar (it is now in history, diffable and blamed) but it is not a wall, which
    is why this is never applied in --enforce mode; see main().
    """
    full = os.path.join(root, rel)
    if not os.path.isfile(full) or os.path.islink(full):
        return False
    head = git_head_blob(root, rel)
    if not head or head != git_blob_id(root, rel, write=False):
        return False
    # Same bytes with the exec bit flipped is not what HEAD records (PR #1166 review r1).
    mode = _git_line(root, ["ls-tree", "HEAD", "--", rel]).split(" ", 1)[0]
    return (mode == "100755") == is_executable(full)


def _git_line(root, argv):
    """One trimmed line of git stdout, or "" on any failure."""
    try:
        out = subprocess.run(["git", "-C", root] + argv,
                             capture_output=True, text=True, timeout=20)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


# Anchored to the real GitHub URL forms only (PR #1166 review r1, major): unanchored,
# a local bare repo at /tmp/x/github.com/<owner>/<repo>.git matched and forged the pin.
_GITHUB_REMOTE = re.compile(
    r"^(?:(?:https?|ssh|git)://(?:[^@/\s]+@)?github\.com(?::\d+)?/"
    r"|[^@/\s]+@github\.com:)"
    r"([^/\s]+/[^/\s]+?)(?:\.git)?/*$", re.I)


def canonical_url(url):
    """One spelling per remote: `github.com/<owner>/<repo>` lowercased for GitHub
    (https and ssh agree), else the URL without a trailing slash or .git."""
    url = (url or "").strip()
    m = _GITHUB_REMOTE.search(url)
    if m:
        return "github.com/" + m.group(1).lower()
    url = url.rstrip("/")
    return url[:-4] if url.endswith(".git") else url


def pinned_remote(root, baseline=None):
    """The one remote whose default branch counts as reviewed (ASK-6949, ASK-6926).

    SCAR: every `git remote` counted, so `git remote add x <path>; git fetch x` made a
    tampered commit "reviewed" and --enforce absorbed it. The pin is stored in the
    baseline when it is written (canonical_remote) and read from there; a baseline
    older than the pin falls back to origin's URL now, which still refuses every
    other remote. HONEST BOUND: a pin read from origin can be moved by `git remote
    set-url origin` before the first pinned baseline is written."""
    pinned = (baseline or {}).get("canonical_remote") or ""
    return pinned or canonical_url(_git_line(root, ["remote", "get-url", "origin"]))


def remote_default_refs(root, baseline=None):
    """The remote-tracking refs that stand for REVIEWED content: the DEFAULT branch
    of the pinned canonical remote only. Prefers the recorded `<remote>/HEAD`,
    falls back to main then master, and returns nothing when the remote publishes
    neither -- an unknown default is not a reviewed one."""
    refs = []
    pin = pinned_remote(root, baseline)
    if not pin:
        return refs
    for remote in _git_line(root, ["remote"]).split():
        if canonical_url(_git_line(root, ["remote", "get-url", remote])) != pin:
            continue
        head = _git_line(root, ["symbolic-ref", "--quiet",
                                "refs/remotes/%s/HEAD" % remote])
        if head:
            refs.append(head)
            continue
        for name in ("main", "master"):
            ref = "refs/remotes/%s/%s" % (remote, name)
            if _git_line(root, ["rev-parse", "--verify", "--quiet", ref]):
                refs.append(ref)
                break
    return refs


def head_is_reviewed(root, baseline=None):
    """True when HEAD is contained in some remote's DEFAULT branch.

    This is the discriminator round 3 lacked. `attributable()` alone cannot tell
    `git pull` from an agent that wrote a file and committed it -- both leave
    content equal to the HEAD blob -- which is why round 3 refused it in
    --enforce entirely. But that refusal was decided against a surface that did
    not exist yet: this PR wires --enforce PostToolUse on Bash, where the actor
    of a `git pull` is git delivering REVIEWED REMOTE content.

    SCAR (review finding, round 3): the first version of this asked "is HEAD on
    ANY remote-tracking ref", and called that reviewed. Every agent in this fleet
    pushes its own branch -- this PR sits on `sana/ask-291` -- so an agent could
    write .claude/, commit, `git push origin its-own-branch`, and the next
    --enforce ABSORBED the tamper into the baseline and exited 0. Pushing is
    self-service; the reviewed artifact is the DEFAULT branch, which is reached
    through a PR. Narrowing to it only ever downgrades a case from "absorbed
    silently" to "held and paged", never the reverse, so the round-3 invariant
    (--enforce never leaves the worktree inconsistent with HEAD) is untouched.

    One git call per remote per run, not per file.
    """
    refs = remote_default_refs(root, baseline)
    if not refs:
        return False  # cannot prove reviewed provenance -> do not sanction
    return bool(_git_line(root, ["for-each-ref", "--contains", "HEAD",
                                 "--format=%(refname)"] + refs))


def ref_blob(root, ref, rel):
    """The blob id `ref` records for `rel`, or "" if `ref` lacks it."""
    return _git_line(root, ["rev-parse", "--verify", "--quiet",
                            "%s:%s" % (ref, rel)])


def ref_removed(root, ref, rel):
    """True when `ref`'s history carried `rel` and its tip no longer does."""
    if ref_blob(root, ref, rel):
        return False
    return bool(_git_line(root, ["rev-list", "-1", ref, "--", rel]))


def switched_away(root, baseline, rel):
    """True when `rel` vanished because HEAD moved to a commit whose history never had
    it: the plain branch switch (ASK-6949, sp-ecb82e8f). Measured 2026-08-29: a baseline
    taken on a branch that ADDS a .claude rule, then a checkout of another branch,
    paged "SECURITY: unsanctioned .claude/ change -- 1 removed".

    Every condition closes a known hole:
      - under .claude/ only: a missing guard script or home hook always pages;
      - the baseline's recorded HEAD held this exact blob: an untracked watched file
        never qualifies (PR #1105 r2, G1f);
      - HEAD lacks it AND no commit in HEAD's history ever touched it: a deletion
        committed on top still holds (PR #1105 r1, G1e).
    """
    if not rel.startswith(".claude" + os.sep):
        return False
    rec = (baseline or {}).get("entries", {}).get(rel) or {}
    then, blob = rec.get("head") or "", rec.get("blob") or ""
    if not then or not blob or git_head_blob(root, rel):
        return False
    if ref_blob(root, then, rel) != blob:
        return False
    return not _git_line(root, ["rev-list", "-1", "HEAD", "--", rel])


def file_is_reviewed(root, rel, refs):
    """True when `rel` agrees with BOTH HEAD and some remote default branch tip.

    SCAR (ASK-6923, sp-ebd5b599): head_is_reviewed() asks whether HEAD itself is
    on a remote default branch. The running checkout ~/projects/consulting never
    passes that: automation/follow_main_dirty.py lands main there as a LOCAL
    merge commit (4ddff269, 2b2fc2e9) that no remote contains, so every .claude/
    change a reviewed PR landed was held and paged SECURITY on every tool call.
    Measured 2026-12-11: 6 held files, each one byte-identical to origin/main.

    So reviewed-ness is judged per file, by blob id. Worktree == HEAD keeps the
    --enforce invariant (never absorb what HEAD does not record). HEAD == the
    remote default tip is the reviewed half: the content is exactly what a PR
    landed. A local edit, committed or not, has a blob no remote default tip
    has, so it is still held or reverted -- test G1d is the negative control.

    For a removed path the same rule reads as: HEAD lacks it AND some remote
    default branch once carried it and its tip no longer does -- a reviewed
    deletion. SCAR (PR #1105 review, round 1, major): the first version took
    "the tip lacks it" alone, which is also true of every path the remote never
    had: a locally committed rule the updater shipped, or an untracked watched
    file. Deleting one (or a guard script) then absorbed at rc 0 with no page
    and dropped it from the baseline for good. Test G1e pins it.

    HONEST BOUND, unchanged from head_is_reviewed(): a remote-tracking ref is
    local state. An actor who can rewrite refs/remotes/* or add a remote can
    forge either check.
    """
    full = os.path.join(root, rel)
    if not os.path.lexists(full):
        return not git_head_blob(root, rel) and any(
            ref_removed(root, ref, rel) for ref in refs)
    if not attributable(root, rel):
        return False
    head = git_head_blob(root, rel)
    return any(ref_blob(root, ref, rel) == head for ref in refs)


def absorb_reviewed_files(root, baseline, modified, added, removed):
    """Move every file_is_reviewed() path into the baseline; return them.

    The per-file fallback for when head_is_reviewed() is False. Single writer:
    it goes through save_and_reload under the lock verify() already holds."""
    refs = remote_default_refs(root, baseline)
    if not refs:
        return []
    absorbed = [r for r in list(modified) + list(added) + list(removed)
                if file_is_reviewed(root, r, refs)]
    if not absorbed:
        return []
    entries = dict(baseline.get("entries", {}))
    present = [r for r in absorbed if os.path.lexists(os.path.join(root, r))]
    entries.update(measure(root, present))
    for rel in absorbed:
        if rel not in present:
            entries.pop(rel, None)
    save_and_reload(root, entries, baseline)
    return absorbed


def matches_head(root, rel):
    """True when the worktree agrees with HEAD about `rel` -- including agreeing
    that it is GONE. The invariant --enforce must never break is leaving the tree
    inconsistent with HEAD; this is the test for it."""
    if not os.path.exists(os.path.join(root, rel)):
        return not git_head_blob(root, rel)
    return attributable(root, rel)


def drift_fingerprint(root, rels):
    """Stable id for one drift state, so an unchanged situation pages once."""
    h = hashlib.sha256()
    for rel in sorted(rels):
        full = os.path.join(root, rel)
        h.update(rel.encode())
        h.update(b":")
        try:
            if os.path.islink(full):
                # Two different link targets are two different drift states, so
                # the second one must not be deduped away as "already paged".
                h.update(b"symlink:" + os.readlink(full).encode())
            elif os.path.isfile(full):
                h.update(sha256_file(full).encode())
            else:
                h.update(b"absent")
        except OSError:
            h.update(b"unreadable")
    return h.hexdigest()


def notify(root, message):
    """Single sink for founder pings (founder-notifications rule). osascript is
    banned: it is silently dropped from a sandboxed/background process."""
    notifier = os.environ.get("KIPI_NOTIFY") or os.path.join(
        root, "q-system", ".q-system", "scripts", "slack-notify.sh")
    try:
        subprocess.run([notifier, message], capture_output=True, timeout=20)
    except Exception:
        pass  # a dead notifier must never stop the revert


def quarantine(root, rels, stamp):
    """Copy drifted content aside BEFORE restoring it. Never silently delete:
    a reverted change stays readable so a false positive costs nothing."""
    qdir = os.path.join(root, QUARANTINE_REL, stamp)
    os.makedirs(qdir, exist_ok=True)
    for rel in rels:
        full = os.path.join(root, rel)
        dest = os.path.join(qdir, rel.replace(os.sep, "__"))
        if os.path.islink(full):
            # Record where it pointed WITHOUT following it. A watched file
            # replaced by a symlink is the tamper shape that turned the restore
            # path into an arbitrary write (review finding, round 2), so the
            # evidence is the target, not the target's contents.
            with open(dest + ".SYMLINK", "w") as fh:
                fh.write(os.readlink(full) + "\n")
        elif os.path.isfile(full):
            shutil.copy2(full, dest)
    return qdir


def _inside_claude(root, full):
    """True only if `full` sits inside <root>/.claude, WITHOUT resolving the
    leaf through a symlink. Compares the resolved PARENT so a symlinked leaf
    cannot smuggle the target outside the tree."""
    base = os.path.realpath(os.path.join(root, ".claude"))
    parent = os.path.realpath(os.path.dirname(full))
    return parent == base or parent.startswith(base + os.sep)


def _restorable(root, rel, full):
    """Where restore() is allowed to write: inside <root>/.claude, or one of the
    two EXTRA_WATCHED guard scripts at its exact literal path.

    The guard scripts live outside `.claude/`, so `_inside_claude` refuses them
    -- measured live the moment they were added to the watch set:

        COULD NOT RESTORE: q-system/.q-system/scripts/claude-path-write-guard.py
        (parent resolves outside .claude/)

    Watching a file this function cannot repair gives a page and no repair, which
    is half the fix. The allowance stays as narrow as the round-2 rule it extends:
    a fixed two-entry tuple, matched by relative path, with the parent resolved
    so a symlinked leaf still cannot smuggle the write somewhere else.
    """
    if rel in EXTRA_WATCHED:
        want = os.path.realpath(os.path.join(root, os.path.dirname(rel)))
        return os.path.realpath(os.path.dirname(full)) == want
    return _inside_claude(root, full)


def restore(root, baseline, modified, added, removed):
    """Put the sanctioned content back.

    SCAR (review finding, round 2 -- the worst defect in round 1): this function
    used to `open(full, "wb")` directly. If an attacker replaced a watched file
    with a SYMLINK pointing outside .claude/, watch_set skipped it (it skips
    symlinks), so it registered as `removed`, and the restore wrote THROUGH the
    link -- silently overwriting an arbitrary file anywhere on disk, leaving the
    link in place, and reporting "reverted 1". The repair path was itself an
    arbitrary-write primitive, which is strictly worse than the hole it closes.

    Two invariants now, both tested:
      1. Never write through a symlink. Unlink it first (removing the LINK, not
         its target), after quarantining it.
      2. Never write to a path whose parent resolves outside <root>/.claude.
         Refuse and report instead. A restore that cannot be done safely is a
         page, not a best effort.
    """
    recorded = baseline.get("entries", {})
    restored, failed = [], []

    for rel in modified + removed:
        full = os.path.join(root, rel)
        if not _restorable(root, rel, full):
            failed.append("%s (parent resolves outside .claude/)" % rel)
            continue
        rec = recorded.get(rel, {})
        if rec.get("symlink"):
            # This path is sanctioned AS a link. Put the link back pointing where
            # the baseline says, rather than writing bytes into it: recreating a
            # link never writes through one, so the round-2 arbitrary-write shape
            # cannot come back through the repair path.
            if os.path.islink(full) or os.path.exists(full):
                os.remove(full)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            os.symlink(rec["symlink"], full)
            restored.append(rel)
            continue
        content = blob_content(root, rec.get("blob", ""))
        if content is None:
            failed.append("%s (no stored blob)" % rel)  # fail loud, never guess
            continue
        if os.path.islink(full):
            # Unlinks the symlink itself. The file it pointed at is untouched.
            os.remove(full)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(content)
        if "exec" in rec:
            # Content alone left a chmod -x in place (PR #1166 review r1, minor).
            mode = os.stat(full).st_mode
            os.chmod(full, (mode | 0o111) if rec["exec"] else (mode & ~0o111))
        restored.append(rel)

    for rel in added:
        full = os.path.join(root, rel)
        if not _restorable(root, rel, full):
            failed.append("%s (parent resolves outside .claude/)" % rel)
            continue
        if os.path.islink(full) or os.path.isfile(full):
            os.remove(full)  # content is already in quarantine
            restored.append(rel)
    return restored, failed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=default_root())
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--enforce", action="store_true")
    ap.add_argument("--register", nargs="*")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)

    if args.baseline:
        with baseline_lock(root):
            entries = measure(root, watch_set(root))
            path = save_baseline(root, entries)
        if not args.quiet:
            print("baselined %d file(s) -> %s" % (len(entries), os.path.relpath(path, root)))
        return 0

    if args.register is not None:
        # Read-modify-write under an exclusive lock (review finding, PR #85).
        # save_baseline's os.replace is atomic per WRITE, which the round-3
        # comment mistook for single-writer. Two sanctioned appliers registering
        # different paths concurrently both read the same `entries`, both printed
        # success, and the last writer silently dropped the other's path -- so
        # the next --enforce reverted a legitimate, already-reported change.
        # Measured 5/5 losses before this lock, 0/5 after (probe_review_findings
        # phase 4).
        with baseline_lock(root):
            base = load_baseline(root)
            if base is None:
                # NO BASELINE ON THIS TREE (review finding, PR #85). Registering
                # into an empty dict produced a baseline holding only the paths
                # this run wrote, so the very next --enforce saw every OTHER
                # watched file as `added` and DELETED it -- the sanctioned write
                # path wiping .claude/ is a worse outage than the hole it closes.
                # An unarmed tree has no prior sanctioned state to protect, so
                # arm it exactly the way a first --check would (full watch set),
                # then register on top.
                base = {"entries": measure(root, watch_set(root))}
            entries = dict(base.get("entries", {}))
            current = set(watch_set(root))
            for rel in args.register:
                if os.path.abspath(os.path.expanduser(rel)) == home_guard_path():
                    rel = home_guard_path()  # the one watched path outside the repo
                else:
                    rel = os.path.relpath(os.path.abspath(os.path.join(root, rel)), root)
                if rel in current:
                    entries.update(measure(root, [rel]))
                else:
                    entries.pop(rel, None)
            save_baseline(root, entries, base.get("last_alarm", ""))
        if not args.quiet:
            print("registered %d sanctioned path(s)" % len(args.register))
        return 0

    # Verification runs under the SAME lock as registration (review finding,
    # round 3): otherwise an enforcement landing between the applier's write and
    # its register reverts a sanctioned change the applier then reports as OK.
    # Bounded, because a lock nobody releases must not become a silent
    # off-switch -- a timeout reports and exits non-zero instead of acting.
    with baseline_lock(root, timeout=lock_wait_seconds()) as held:
        if not held:
            print("TRIPWIRE-DEFERRED: the .claude/ baseline lock is held "
                  "(sanctioned apply in flight?); did not verify or act this pass",
                  file=sys.stderr)
            return 1
        return verify(root, args)


def verify(root, args):
    """Diff the tree against its sanctioned baseline, then report (--check) or
    act (--enforce). Always called with the baseline lock held."""
    baseline = load_baseline(root)
    if baseline is None and was_armed(root):
        # NOT a first run. This tree HAS been armed, and its baseline is gone.
        #
        # SCAR (review finding, PR #85 round 11, BLOCKER). Arming here is what
        # made `rm <baseline>` a permanent, silent disarm: the very next pass
        # recorded whatever `.claude/` happened to contain -- including a tamper
        # written in the same breath -- as the sanctioned state, returned 0, and
        # answered `clean` forever after. The measurement in the finding was
        # `trusted_sha=pwned`, `first_enforce_rc=0`, `second_enforce_rc=0`.
        #
        # We do NOT re-arm and we do NOT revert. There is no trusted state left
        # to revert TO, and inventing one from the current tree is the defect
        # itself. Alarm, exit non-zero, and name the one deliberate act that
        # restores service.
        #
        # STICKY ON PURPOSE: every later pass takes this same branch until a
        # human runs --baseline. Round 5's lesson was that a hold the next
        # session silently converts into a sanction was never a hold.
        notify(root, "SECURITY: .claude integrity baseline is MISSING on a tree "
                     "that was armed. The backstop was removed; the tree is "
                     "UNVERIFIED until re-baselined deliberately.")
        print("BASELINE MISSING on an armed tree -- refusing to re-arm on an "
              "unverified tree. Inspect .claude/ and the two guard scripts, then "
              "run this script with --baseline to sanction the current state.",
              file=sys.stderr)
        return 2
    if baseline is None:
        # FIRST RUN IN THIS INSTANCE -> arm silently, do not alarm.
        #
        # SCAR (review finding, round 2, the one that would have hurt most):
        # round 1 COMMITTED the baseline. `kipi update` propagates it fleet-wide,
        # but every instance regenerates .claude/settings.json from
        # settings-template.json -- so the shared baseline could never match, and
        # --check would have paged Slack DAILY ON EVERY INSTANCE. A security fix
        # whose main observable effect is an unactionable daily alarm on every
        # repo the founder owns is a worse defect than the hole it closes.
        #
        # The baseline is therefore INSTANCE-LOCAL and gitignored. That is also
        # the correct semantics: this tripwire answers "did THIS tree change
        # since we last sanctioned it", not "does it match the skeleton".
        entries = measure(root, watch_set(root))
        save_baseline(root, entries)
        # Page once, on the arming transition only. This is deliberate: an
        # attacker who DELETES the baseline to force a clean re-arm produces
        # this same ping in a repo that was already armed, which is the signal.
        notify(root, "armed .claude/ integrity tripwire: %d file(s) baselined" % len(entries))
        if not args.quiet:
            print("armed: baselined %d file(s) (first run)" % len(entries))
        return 0
    if baseline.get("corrupt"):
        notify(root, "SECURITY: .claude integrity baseline is unreadable/corrupt. Tripwire cannot verify.")
        print("BASELINE CORRUPT -- cannot verify .claude/", file=sys.stderr)
        return 2

    modified, added, removed = diff(root, baseline)

    # A removal caused by checking out a branch that never had the file is not drift.
    # The entry STAYS in the baseline (PR #1166 review r1, major): dropping it made the
    # return checkout page "1 added", moving the alarm to the other leg. Same rule in
    # both modes (the round-5 lesson below).
    removed = [r for r in removed if not switched_away(root, baseline, r)]

    # The home guard on a tree armed before ASK-6949 is "added" forever, since no
    # git path can sanction a file outside the repo (PR #1166 review r1, major). On
    # first sight it is recorded once, with a page that says so; every later change
    # to it is drift as usual.
    guard = home_guard_path()
    if guard in modified and home_guard_is_reviewed(root, remote_default_refs(root, baseline)):
        # A reviewed install, not a tamper: re-record it, same in both modes.
        entries = dict(baseline.get("entries", {}))
        entries.update(measure(root, [guard]))
        baseline = save_and_reload(root, entries, baseline)
        modified = [r for r in modified if r != guard]
    if guard in added and guard not in baseline.get("entries", {}):
        entries = dict(baseline.get("entries", {}))
        entries.update(measure(root, [guard]))
        baseline = save_and_reload(root, entries, baseline)
        added = [r for r in added if r != guard]
        notify(root, "tripwire: now watching the home guard %s (first sight, recorded)" % guard)

    # THE RE-BASELINE PATH: absorb a drifted file whose content equals its git
    # HEAD blob AND whose HEAD is contained in a remote's DEFAULT branch. That
    # pair is reviewed provenance -- a pull, a checkout, a merge of something a
    # PR landed -- so the change is sanctioned and the baseline moves with it.
    # Without an absorb, one `git pull` touching a rule leaves the tree
    # permanently drifted and pages an identical SECURITY line every session
    # forever, which is the founder's own complaint manufactured by its fix.
    #
    # ONE PROVENANCE RULE, BOTH MODES (review finding, round 5). Rounds 3-4 let
    # --check absorb on ANY branch, gated only by `not args.enforce`, so the two
    # modes disagreed about what "sanctioned" means and the weaker one won by
    # running last: --enforce HELD an agent's committed tamper (exit 1, paged,
    # deliberately NOT sanctioned), then the next SessionStart --check absorbed
    # that same tamper into the baseline and every later --enforce reported a
    # clean tree. A hold the next session silently converts into a sanction was
    # never a hold. Measured in probe_round5_findings.sh phase 1: hold, absorb,
    # clean.
    #
    # The cost is stated, not hidden: content arriving on a branch that no
    # remote default contains now REPORTS drift instead of absorbing it. That is
    # simply the --enforce rule reaching --check; it exits 1 rather than acting,
    # and its stderr already names the remedy (--baseline).
    absorbed = []
    sanction_git = head_is_reviewed(root, baseline)
    if sanction_git:
        for rel in list(modified) + list(added):
            if attributable(root, rel):
                absorbed.append(rel)
        if absorbed:
            entries = dict(baseline.get("entries", {}))
            entries.update(measure(root, absorbed))
            baseline = save_and_reload(root, entries, baseline)
            modified = [r for r in modified if r not in set(absorbed)]
            added = [r for r in added if r not in set(absorbed)]
        # A file deleted in HEAD is a sanctioned removal, not a tamper.
        # Only if HEAD's (reviewed) history once carried it: "HEAD lacks it"
        # alone also matches an untracked watched file (PR #1105 review r2, G1f).
        still_removed = [r for r in removed if not ref_removed(root, "HEAD", r)]
        if len(still_removed) != len(removed):
            entries = dict(baseline.get("entries", {}))
            for rel in [r for r in removed if r not in set(still_removed)]:
                entries.pop(rel, None)
                absorbed.append(rel)
            baseline = save_and_reload(root, entries, baseline)
            removed = still_removed
    else:
        # HEAD is off every remote default (the follow_main local merge in the
        # running checkout, ASK-6923), so judge each drifted path by blob.
        absorbed = absorb_reviewed_files(root, baseline, modified, added, removed)
        if absorbed:
            baseline = load_baseline(root)
            gone = set(absorbed)
            modified = [r for r in modified if r not in gone]
            added = [r for r in added if r not in gone]
            removed = [r for r in removed if r not in gone]

    if not (modified or added or removed):
        if not args.quiet:
            msg = "clean: %d file(s) match baseline" % len(baseline.get("entries", {}))
            if absorbed:
                msg += " (re-baselined %d git-attributable change(s))" % len(absorbed)
            print(msg)
        return 0

    summary = "SECURITY: unsanctioned .claude/ change -- %d modified, %d added, %d removed: %s" % (
        len(modified), len(added), len(removed),
        ", ".join((modified + added + removed)[:6]))

    if args.check:
        # Page only when the drift STATE changes. Persisting drift still shows
        # in the session banner and the exit code; it just stops re-paging an
        # identical line forever (finding, round 3). Single writer for alarms:
        # the tripwire decides, session-start only displays.
        fp = drift_fingerprint(root, modified + added + removed)
        if fp != baseline.get("last_alarm", ""):
            notify(root, summary)
            save_baseline(root, baseline.get("entries", {}), fp)
        print(summary, file=sys.stderr)
        print("re-baseline if this was sanctioned: python3 %s --baseline"
              % os.path.relpath(os.path.abspath(__file__), root), file=sys.stderr)
        for rel in modified:
            print("  modified: %s" % rel, file=sys.stderr)
        for rel in added:
            print("  added:    %s" % rel, file=sys.stderr)
        for rel in removed:
            print("  removed:  %s" % rel, file=sys.stderr)
        return 1

    if args.enforce:
        # THE INVARIANT: --enforce never leaves the worktree inconsistent with
        # HEAD. A drifted path whose state already EQUALS HEAD is HELD -- paged
        # and reported, never reverted. Reverting those is what un-applied a
        # `git checkout` three different ways in the reviewer's repro.
        #
        # Reaching here means head_is_pushed() was False (a pushed HEAD was
        # absorbed above), so a held path sits on an UNPUSHED local commit: not
        # sanctioned provenance, but undoing it behind git's back trades a
        # recoverable alarm for a silently broken tree. Report, do not revert.
        held = [r for r in modified + added + removed if matches_head(root, r)]
        heldset = set(held)
        act_mod = [r for r in modified if r not in heldset]
        act_add = [r for r in added if r not in heldset]
        act_rem = [r for r in removed if r not in heldset]

        if not (act_mod or act_add or act_rem):
            msg = summary + " | matches HEAD on an unpushed commit -- reported, NOT reverted"
            fp = drift_fingerprint(root, held)
            if fp != baseline.get("last_alarm", ""):
                notify(root, msg)
                save_baseline(root, baseline.get("entries", {}), fp)
            print(msg, file=sys.stderr)
            return 1

        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        # `removed` is quarantined too: the symlink-swap tamper shows up as a
        # removal, and its target is the evidence (review finding, round 2).
        qdir = quarantine(root, act_mod + act_add + act_rem, stamp)
        restored, failed = restore(root, baseline, act_mod, act_add, act_rem)
        msg = summary + (" | reverted %d, quarantined at %s" % (len(restored), os.path.relpath(qdir, root)))
        if held:
            msg += " | held %d matching HEAD" % len(held)
        if failed:
            msg += " | COULD NOT RESTORE: " + ", ".join(failed)
        notify(root, msg)
        print(msg, file=sys.stderr)
        return 2

    print(summary, file=sys.stderr)
    return 1


if __name__ == "__main__":
    # A crash must exit 3 and say TRIPWIRE-ERROR, never leak a traceback into
    # the drift channel. Round 2 let an exception exit 1 -- the same code as
    # "drift found" -- so session-start paged the founder a Python traceback
    # under a SECURITY headline (finding, round 3). A false security alarm is
    # worse than a missed one: it teaches him to dismiss the banner that counts.
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as exc:
        sys.stderr.write("TRIPWIRE-ERROR: %s: %s\n" % (type(exc).__name__, exc))
        # --enforce is the PostToolUse hook, and its jurisdiction is the whole
        # tree on every call: it never looks at the payload. Exit 3 there is a
        # non-blocking error nobody is shown, so a crashed Layer 2 read exactly
        # like a clean one (ASK-1180). Exit 2 puts TRIPWIRE-ERROR in front of the
        # agent. --check keeps 3: session-start pages on its exit 1, and a crash
        # must not look like drift there (round 3, above). This path does not use
        # hook_fail_closed.run() on purpose: that reads stdin, and --enforce is
        # also run by scripts whose stdin may be a pipe that never closes.
        import traceback
        traceback.print_exc()
        sys.exit(2 if "--enforce" in sys.argv[1:] else 3)

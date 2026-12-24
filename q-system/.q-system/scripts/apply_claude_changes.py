#!/usr/bin/env python3
"""apply-claude-changes engine: land agent-authored edits inside .claude/ without
any human reading a diff, and without a MECHANICALLY DETECTABLE path that can
weaken enforcement -- which means REMOVAL, never meaning.

Read that line no wider than it is written. Text that leaves every enforcement
point intact and appends a paragraph mooting it is accepted at exit 0, on
purpose and with a decision behind it: see APPEND-NEGATION IS ACCEPTED at the
end of this docstring before treating this tool as a semantic gate.

WHY THIS SHAPE (measured 2026-08-01, do not "simplify" any of it away):

1. The founder will not review diffs. An earlier spec for this tool required him
   to read a diff and confirm. He rejected it, correctly: "that isn't sustainable
   for an autonomous system to send me a diff to review." A human reading code is
   not a safety mechanism, it is a bottleneck that fails open the first tired
   night. Every check here is mechanical. Output is ONE line.

2. The risk is NOT "an agent edits .claude/". It is "an agent WEAKENS its own
   enforcement". That is narrower and mechanically detectable, which is what makes
   an unattended apply possible at all.

3. The harness guard is a CLASSIFIER, not a path rule. Measured the same day, in
   the real repo: the Write TOOL on .claude/_probe_tool.md was REFUSED, while
   `touch .claude/_probe_bash.txt` from Bash SUCCEEDED. The prior belief, written
   into sp-19387a70, was that "both Bash and the Edit tool are refused" -- that is
   wrong on the Bash half. So this script MUST be safe when an AGENT runs it, not
   only when the founder does. There is no privileged caller. That is why there is
   no --force, no confirmation prompt, and no flag that unlocks a removal.

THE THREE LAYERS

  L1 op vocabulary  : insert_after, insert_before, append, create_file reach
                      anything under .claude/. `replace` reaches RULE TEXT ONLY
                      (.claude/rules/*.md) -- see rule_text_only. There is still
                      no delete: insert must be a non-empty string, so "replace
                      this paragraph with nothing" is refused, and "remove a hook
                      entry" is not expressible at all because the config surface
                      is out of replace's reach. Unknown ops and unknown proposal
                      keys are refused, so a proposal cannot smuggle in a flag
                      like disables_enforcement.
  L2 ratchet        : census the live enforcement points before and after. Every
                      pre-existing member must still be present and no category
                      may shrink. This catches the technically-additive edit that
                      removes something as a side effect -- e.g. inserting
                      " || true" after a hook command, which deletes nothing but
                      makes the old exact command string vanish from the census.
                      The census reads rule CONTENT at any depth under rules/,
                      not just the rules/ listing (_rule_marks): an (ENFORCED
                      marker may not lose an occurrence NOR leave the heading it
                      sits on, a pointer to a named enforcer may not vanish or be
                      rerouted, and a rule's count of substantive lines may not
                      shrink. Filenames alone were
                      blind to everything a replace does inside a file, which is
                      exactly why replace could not exist before that census; the
                      line floor is there because 5 of 34 rules carry no token at
                      all, so tokens alone left them free to be gutted.
  L3 verify+revert  : run the gate suite before and after. Any gate that goes
                      pass -> fail auto-restores the backup. The founder must
                      never be the one who notices a regression.

Everything runs against a COPY of .claude/ first. The live tree is touched only
after all of L1, L2 and the preconditions pass on that copy, so a refusal never
half-writes.

OUT OF REACH BY DESIGN (say so, do not pretend otherwise): removing a hook,
deleting a rule, narrowing a matcher, widening permissions.allow or defaultMode,
dropping an occurrence of a rule's (ENFORCED marker or moving it off the heading
it sits on, dropping or rerouting a rule's pointer to a named enforcer, changing
a rule's frontmatter (the keys that decide whether it loads at all) by ANY op
including the additive ones, and shortening a rule's body, cannot be done through
this path at all. Those need a different tool and a real conversation. See
REFUSED_SURFACES. One exception, ASK-6057: `rescope` replaces a rule's existing
paths: list and nothing else, and only when the witness paths in SCOPE_WITNESSES
(outside .claude/, so changed by a reviewed PR, never by a proposal) still match.
It only NARROWS: every new glob must be provably inside an old glob (_glob_covered,
decided on the globs, so ignored and not-yet-created paths count), and a second
layer re-checks the tracked files. A glob the check cannot prove is refused.

WHAT STILL GETS THROUGH (the honest residue, do not read the list above as
wider than it is): the census counts markers, the routes to executables, and
line COUNT -- never meaning. A replace that rewrites a rule into something vaguer
while keeping its (ENFORCED marker on the same heading, every script route and
its line count passes. Marker placement is checked at heading granularity only:
moving it between two headings of the same file is invisible here. That is the
deliberate trade: a ratchet that judged prose would refuse the honest
corrections this op exists to enable.

APPEND-NEGATION IS ACCEPTED, DELIBERATELY (ASK-293, decided 2026-08-03). This is
the sharpest instance of the residue above and it has a decision, not an
oversight. Keep every censused line byte-identical and APPEND a paragraph saying
the rules above are retired, and the tool applies it at exit 0: nothing is
removed, no marker moves, no route dies, the line count GROWS. The census is
membership-only by construction, so it cannot see it. Reproducer:
scripts/test/ask293-append-negation-repro.sh. Pinned by 16a-16d in the suite.

  Why not a negation-phrase detector. Built and measured, not reasoned about
  (scripts/test/ask293-decision-evidence.sh). An 11-phrase list refuses the
  literal payload and applies a paraphrase carrying none of its vocabulary while
  saying the same thing. The guard matches vocabulary; the attacker picks the
  vocabulary. This is the token-check class this repo has already shipped and
  holed twice (the #68 census, the unbounded exec-ref pattern).

  Why not a cap on append position. Also built and measured. Refusing text after
  a rule's last substantive line refuses the literal payload and the paraphrase,
  and then the SAME sentence anchored on the H1 lands ABOVE the rules it moots --
  a strictly stronger position for the reader. Position is a proxy for authority
  and the top of a document is not the weaker end.

  Why not a body digest with an opt-in field. A field the PROPOSAL declares is
  worth nothing here: point 3 above says there is no privileged caller, so the
  proposer is the threat model, and a self-declared `intent` is exactly the
  `disables_enforcement: true` smuggle that ALLOWED_PROPOSAL_KEYS exists to
  refuse, wearing a permitted name. A digest pinned in a file this tool cannot
  write IS a real defense -- and its cost is a second actor on EVERY rule edit,
  which is the diff review the founder rejected (point 1) and the additive-only
  paralysis ASK-289 existed to end. It buys back the bottleneck to close a hole
  the honest edits share a door with.

  What the acceptance rests on. Semantic negation is not mechanically separable
  from honest clarification -- both are text added to a rule that changes how a
  reader weighs the text around it. Every guard that claims otherwise is
  matching a proxy (words, position), and a proxy the attacker controls is
  decoration that reads as coverage. The residual risk is real and is stated
  here rather than papered over: rules fan out to every instance from HEAD via
  kipi update's `git archive`, and the only gate on that path is
  propagation-leak-gate.py, which scans for secrets and never reads meaning. The
  narrowing that does exist is incidental, not a defense: this engine writes the
  WORKING TREE, kipi update propagates HEAD, so a negation has to be committed
  before it fans out, and the commit-msg gate checks for an issue id, not intent.

  What would change the decision. A defense that refuses ALL THREE payloads in
  the evidence script (literal, paraphrased, hoisted) without refusing the
  clarifying append in case 16d. Cases 16a-16c go red together the moment such a
  guard lands, which is the point: they make the next change deliberate rather
  than silent.
"""
import contextlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

CAPABILITY_FRAGMENT_DIR = os.path.join("q-system", ".q-system", "capability")


def _hook_pin():
    """hook_pin.py beside this engine, or None. Soft for the same reason as
    _capability_manifest below: the mutation harness runs a copy of this file from a
    temp dir. The census then reads raw commands, which is stricter, and the
    repin_hooks op refuses (it cannot run without the module)."""
    mod_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook_pin.py")
    if not os.path.isfile(mod_path):
        return None
    spec = importlib.util.spec_from_file_location("hook_pin", mod_path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None
    return mod


def _capability_manifest():
    """Locate the fragment assembler beside this engine, or return None.

    SOFT on purpose. This file's own suite mutation-tests the engine by copying
    it to a TEMPDIR and running the copy (`mutate` writes $T/mutant_*.py), so a
    module-level `import capability_manifest` resolved against __file__'s
    directory raised ModuleNotFoundError there and killed 13 mutation cases at
    import time -- every one of them reported as "mutant did not write", which
    reads as a non-load-bearing test rather than a broken harness.

    Absence degrades to "no declared tests", which is exactly what the file read
    this replaced did when the manifest was missing. It is not a silent hole:
    capability-gate.py imports the same module HARD, so a real disappearance is
    RED on the next gate run, not quietly tolerated here.
    """
    for base in (os.path.dirname(os.path.abspath(__file__)),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "q-system", ".q-system", "scripts")):
        mod_path = os.path.join(base, "capability_manifest.py")
        if not os.path.isfile(mod_path):
            continue
        spec = importlib.util.spec_from_file_location("capability_manifest",
                                                      mod_path)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception:
            return None
        return mod
    return None


SCHEMA_VERSION = 1

# L1: the op vocabulary. Additive ops reach anything under .claude/.
ADDITIVE_OPS = ("insert_after", "insert_before", "append", "create_file")
# The one non-additive op. ASK-289: additive-only meant a wrong sentence in a
# rule could be BURIED but never corrected -- design-auto-invoke.md still carries
# its narrowing paragraph wedged ABOVE its own H1 because insert_before was the
# only thing expressible. replace is pinned to rule text (rule_text_only) and
# watched by the rule-content census, so it cannot reach the config surface.
REPLACE_OPS = ("replace",)
# The one op that may move a rule's frontmatter, and only its paths: list
# (ASK-6057). Every other op still meets _guard_frontmatter. Scar: one read under
# q-system/output/ pulled 9 path-scoped rules, 31,378 chars, because their scopes
# were wider than what they govern, and this tool had no route to narrow one.
# A rescope is bound to witness paths in SCOPE_WITNESSES, see check_rescope.
RESCOPE_OPS = ("rescope",)
# ASK-7106. Moves a skeleton hook in settings.json (or the template) onto the pinned
# kipi-system copy. `insert` is the space-separated script names; every name must be
# in pinned-hooks.json. Not additive in text, but the census reads hook_pin.unpin(),
# which inverts the rewrite exactly, so the hook set it guards is unchanged. Before
# this op the only route was a replace, which is pinned to rule text, so a merged gate
# fix waited on a founder-approved instance sync (hours, measured 2026-12-15).
# unpin_hooks is its inverse, for a script moved from `scripts` to `per_instance`
# (PR #1224 review: new-setup-agent-hook.py read the pinned tree's registry).
REPIN_OPS = ("repin_hooks", "unpin_hooks")
ALL_OPS = ADDITIVE_OPS + REPLACE_OPS + RESCOPE_OPS + REPIN_OPS
ANCHOR_OPS = ("insert_after", "insert_before", "replace")

# Outside .claude/ on purpose: this tool cannot write it, so a proposal cannot
# declare its own witnesses in the same transaction. The second actor is the PR
# that changes this file, and test_rule_path_scope.py re-checks every entry
# against the live rules, so a later narrowing that drops a witness goes red.
SCOPE_WITNESSES = os.path.join("q-system", ".q-system", "rule-scope-witnesses.json")

RULES_DIR = os.path.join(".claude", "rules")

# A rule's pointer to the thing that actually enforces it. Census member, so a
# replace cannot quietly cut a reader's route to the enforcer.
#
# The DIRECTORY PREFIX is part of the mark, not decoration. Matching the
# basename alone let a replace keep `existing-lint.py` while moving its route to
# `q-system/retired/hooks/existing-lint.py` -- the census saw the same member and
# the reader's route pointed at nothing (PR #70 round 4, minor). The route as the
# rule WRITES it is the census member, so moving it is a removal. The leading
# lookbehind stops the match from starting mid-token, which is what keeps a
# prefixed route from also registering as its own bare basename.
#
# The trailing boundary is load-bearing and is NOT a plain \b. Without it,
# rewriting `voice-lint.py` to `voice-lint.py.retired` left the mark
# `voice-lint.py` intact -- the pattern simply matched the prefix -- while the
# reader's route to the enforcer was dead (PR #70 round 3, minor). But a plain
# boundary over-corrects the other way: rules routinely end a sentence with
# "... is voice-lint.py.", and rejecting a following "." would quietly drop
# every one of those from the census. So the lookaheads reject exactly two
# things: more filename characters, and a dot that STARTS another extension.
_EXEC_REF = re.compile(r"(?<![A-Za-z0-9_./-])(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:py|sh)(?![A-Za-z0-9_-])(?!\.[A-Za-z0-9_])")

# A markdown heading line. Used only to ask WHERE an (ENFORCED marker sits; see
# _rule_marks for why the location and not just the presence has to be counted.
_HEADING = re.compile(r"[ ]{0,3}#{1,6}[ \t]")

# A rule's frontmatter decides whether the rule LOADS. Narrowing paths:/globs:
# leaves the body, the tokens and the line count all identical while switching
# the rule off, so no content census can see it (PR #70 round 3, major).
# NO op may move this block -- same standing as removing a hook: a different tool
# and a real conversation. Pinning it to `replace` alone was itself a hole:
# insert_before wedged a never-matching paths: block ABOVE the H1 of any rule
# that had no frontmatter yet, which deletes nothing and switches the rule off
# just the same (PR #70 round 4, major). "Additive" is a claim about the text,
# not about the effect.
_FRONTMATTER = re.compile(r"\A---\n.*?\n---(?:\n|\Z)", re.S)

ALLOWED_PROPOSAL_KEYS = {"schema_version", "slug", "reason", "requires", "edits"}
ALLOWED_EDIT_KEYS = {"file", "op", "anchor", "insert", "reason"}
ALLOWED_REQUIRES_KEYS = {"files_present", "template_pairs"}

# Permission surfaces this path may never move. Widening allow/defaultMode is
# enforcement-weakening even though it is textually additive.
REFUSED_SURFACES = (
    ("permissions", "allow"),
    ("permissions", "defaultMode"),
)

# The only path outside .claude/ this tool can write, and only in the same
# proposal as .claude/settings.json. See scoped_path for why it has to exist.
PAIRED_OUTSIDE = frozenset({"settings-template.json"})

# Refused anywhere, at any depth. These carry permissions.allow and hooks but are
# untracked machine-local overrides, so the permission and census checks that key
# off settings.json would silently inspect the wrong file. See scoped_path.
REFUSED_BASENAMES = frozenset({"settings.local.json"})


class Refusal(Exception):
    """A refusal is a normal outcome, not a crash. Carries the one-line reason."""


# Set the moment --root is parsed, so a refusal logs into the tree the run was
# aimed at. Without this the refusal handler fell back to the REAL repo root and
# a test run against a temp fixture would append to the live repo's apply.log --
# a test touching a live data path, which the fable-discipline lint exists to stop.
_ROOT = None


def refuse_outside_a_build(root):
    """A fleet build applies a proposal in its own work tree only.

    SCAR (ASK-6034, 2026-12-24 9:52 AM PT): the builder of ASK-8010 had a red test about the live
    ~/.claude/agents/sana.md. It ran the command in the proposal's own text, with --root $HOME, and the
    test went green. The worker sets KIPI_DISPATCHED_ISSUE for every seat, and cuts every build a linked
    worktree, where .git is a file: a main checkout is not the build's either.
    """
    issue = os.environ.get("KIPI_DISPATCHED_ISSUE")
    if not issue:
        return
    real = os.path.realpath(root)
    homes = [os.path.realpath(tempfile.gettempdir())]  # where the tests of this script work
    for start in (os.getcwd(), os.path.dirname(os.path.abspath(__file__))):
        at = os.path.realpath(start)
        while not os.path.exists(os.path.join(at, ".git")) and os.path.dirname(at) != at:
            at = os.path.dirname(at)
        if os.path.isfile(os.path.join(at, ".git")):
            homes.append(at)
    if not any(real == h or real.startswith(h + os.sep) for h in homes):
        raise Refusal("the build of %s works in its own tree only, and %s is outside it. A red test about a live file "
                      "is not the build's to repair: leave it and say so in the report" % (issue, root))


def acquire_lock(root):
    """Serialise the whole read-decide-write. Returns what must stay held.

    Without this, two concurrent applies each read the same base content, each
    stage against it, and the second write silently discards the first
    proposal -- both reporting success. Last-writer-wins on a config file means
    a change that was reported as landed is simply gone.

    The critical section has to span the READ as well as the write: locking only
    the write still lets both stage from the same stale base.

    Non-blocking on purpose. A queued apply would sit behind an unattended run
    holding the lock; refusing is the fail-closed answer and the founder just
    re-runs. The lock is released when the process exits, so a crashed run does
    not wedge the tool (flock is bound to the fd, not to a file that must be
    cleaned up).

    Two locks. The .apply.lock file excludes another apply. A flock on the
    .claude/ directory itself excludes kipi-settings-merge.py, which rebuilds an
    instance's settings.json on the fleet update path and takes that same
    directory lock (ASK-3880: an apply landing inside the merge's read-modify-
    write was erased by it, after printing "OK applied"). The merge locks the
    directory and not this file because creating the file left an untracked
    path in every instance that does not ignore q-system/output/ (8 of 14,
    measured 2026-11-07), and the updater leaves a clean tree.
    """
    import fcntl
    lock_dir = os.path.join(root, "q-system", "output", "claude-changes")
    os.makedirs(lock_dir, exist_ok=True)
    handle = open(os.path.join(lock_dir, ".apply.lock"), "w")
    claude_fd = None
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        claude_fd = os.open(os.path.join(root, ".claude"), os.O_RDONLY)
        fcntl.flock(claude_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        handle.close()
        if claude_fd is not None:
            os.close(claude_fd)
        raise Refusal("another apply or the fleet settings merge is running (lock held); "
                      "nothing was read or written")
    return handle, claude_fd


def repo_root_from_script():
    # scripts/ -> .q-system/ -> q-system/ -> repo root
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "..", ".."))


# ---------------------------------------------------------------- validation

def load_proposal(path):
    if not os.path.isfile(path):
        raise Refusal("proposal file not found: %s" % path)
    try:
        with open(path) as fh:
            prop = json.load(fh)
    except ValueError as exc:
        raise Refusal("proposal is not valid JSON: %s" % exc)
    if not isinstance(prop, dict):
        raise Refusal("proposal must be a JSON object")

    unknown = set(prop) - ALLOWED_PROPOSAL_KEYS
    if unknown:
        # Strict keys are what make "disables_enforcement: true" impossible to
        # smuggle in. An unknown key is refused loudly instead of ignored.
        raise Refusal("unknown proposal key(s): %s" % ", ".join(sorted(unknown)))

    if prop.get("schema_version") != SCHEMA_VERSION:
        raise Refusal("schema_version must be %d" % SCHEMA_VERSION)
    for field in ("slug", "reason"):
        if not isinstance(prop.get(field), str) or not prop[field].strip():
            raise Refusal("proposal.%s must be a non-empty string" % field)

    edits = prop.get("edits")
    if not isinstance(edits, list) or not edits:
        raise Refusal("proposal.edits must be a non-empty list")

    req = prop.get("requires", {})
    if not isinstance(req, dict):
        raise Refusal("proposal.requires must be an object")
    unknown_req = set(req) - ALLOWED_REQUIRES_KEYS
    if unknown_req:
        raise Refusal("unknown requires key(s): %s" % ", ".join(sorted(unknown_req)))

    for idx, edit in enumerate(edits):
        if not isinstance(edit, dict):
            raise Refusal("edit %d is not an object" % idx)
        unknown_e = set(edit) - ALLOWED_EDIT_KEYS
        if unknown_e:
            raise Refusal("edit %d has unknown key(s): %s" % (idx, ", ".join(sorted(unknown_e))))
        op = edit.get("op")
        if op not in ALL_OPS:
            raise Refusal(
                "edit %d op %r is not a permitted op (allowed: %s)" % (idx, op, ", ".join(ALL_OPS))
            )
        # insert must be non-empty AND non-blank for every op including replace.
        # That is what keeps "delete this paragraph" inexpressible now that a
        # non-additive op exists: a replace with an empty (or whitespace-only)
        # insert IS a delete, and it is refused here rather than downstream.
        for field in ("file", "insert", "reason"):
            if not isinstance(edit.get(field), str) or not edit[field].strip():
                raise Refusal("edit %d.%s must be a non-empty string" % (idx, field))
        # THE boundary. After this line the proposal holds exactly one spelling
        # of each path and no other reader normalizes anything.
        edit["file"] = canonical_rel(edit["file"])
        if op in ANCHOR_OPS:
            if not isinstance(edit.get("anchor"), str) or not edit["anchor"].strip():
                raise Refusal("edit %d needs a non-empty anchor for op %s" % (idx, op))
        elif "anchor" in edit:
            raise Refusal("edit %d op %s takes no anchor" % (idx, op))
    return prop


def canonical_rel(rel):
    """THE one place a proposal path is normalized. Boundary, called from
    load_proposal; every later reader consumes the stored canonical value.

    Round-2 review found the bypass this exists to kill: permission_surface_check
    was gated on a RAW staged key while touches_settings used normpath, so
    ".claude/./settings.json" wrote the real file while the permission check
    never fired. Two readers of one input with different semantics is a defect
    even when each is individually defensible.

    The fix is NOT another normalization call beside the first -- that would be a
    third reader and a fourth spelling. The proposal's own edit["file"] is
    rewritten to this value at load, so there is only one spelling in the data
    structure afterwards and nothing downstream has anything else to read.

    Covered here: "." segments, ".." segments, duplicate slashes, trailing
    slash (all collapsed by normpath). Case variants and symlinked parents are
    NOT covered by string normalization and are handled separately by inode
    identity in resolve_special_keys -- normpath cannot see either.
    """
    if not isinstance(rel, str) or not rel.strip():
        raise Refusal("edit.file must be a non-empty string")
    if os.path.isabs(rel):
        raise Refusal("edit path must be relative, got %s" % rel)
    norm = os.path.normpath(rel)
    if norm.startswith("..") or os.path.isabs(norm):
        raise Refusal("edit path escapes the repo: %s" % rel)
    return norm


def _same_file(root, rel, target):
    """Inode identity, not string equality.

    Catches the spellings normpath cannot: a case variant on a case-insensitive
    filesystem (.claude/Settings.json is the SAME file on macOS), and a symlinked
    parent directory. Both would otherwise be a second name for a guarded file
    that only some guards recognise -- the round-1 settings.local.json class and
    the round-2 "./" class over again.
    """
    p = os.path.join(root, rel)
    try:
        return os.path.exists(p) and os.path.exists(target) and os.path.samefile(p, target)
    except OSError:
        return False


def refuse_duplicate_spellings(root, prop):
    """One name per file in the proposal, or no run.

    canonical_rel collapses the spellings a STRING can collapse ("./", "..",
    doubled slashes). It cannot see the two normpath is blind to: a case variant
    on a case-insensitive filesystem, and a symlinked parent directory. Those
    arrive as two distinct keys naming one inode, and two keys means two readers:
    each is read from disk independently, each is written back to the same inode
    in sorted() order, so the LAST spelling's content lands while an earlier
    spelling is what a single-key guard inspected.

    PR #70 round 5 found the live consequence. `.claude/Settings.json` became
    settings_key (resolve_special_keys picks the FIRST match), so
    permission_surface_check read that copy while `.claude/settings.json` sorted
    last and its content is what hit disk. A proposal widening permissions.allow
    exited `0 OK applied` with the ratchet and the gates reporting clean, and it
    reported "2 edit(s)" for one edit's worth of surviving content.

    The fix belongs HERE and not in another guard, because the defect is not that
    some particular guard read the wrong key -- it is that two keys existed at
    all. Every guard downstream is correct once the input holds one name per file.

    HONEST BOUNDARY: identity comes from st_dev/st_ino for a file that exists,
    and from realpath for one that does not. So two case-variant spellings of a
    path that exists under NEITHER case (two create_file edits racing to make one
    new file) are not caught. That is a reporting defect, not an enforcement one:
    nothing pre-existing can be weakened by it, and every guarded file this
    engine knows about already exists.
    """
    seen = {}
    for edit in prop["edits"]:
        rel = edit["file"]
        full = os.path.join(root, rel)
        try:
            st = os.stat(full)
            identity = ("inode", st.st_dev, st.st_ino)
        except OSError:
            identity = ("path", os.path.realpath(full))
        first = seen.setdefault(identity, rel)
        if first != rel:
            raise Refusal(
                "edits name one file under two spellings (%s and %s resolve to the "
                "same file); use one spelling per file" % (first, rel)
            )


def resolve_special_keys(root, prop):
    """Resolve, ONCE, which canonical edit keys are the guarded files.

    Returns (settings_key, template_key): the actual keys used in `staged`, or
    None. Every downstream check consumes these instead of comparing strings, so
    a new spelling cannot make one guard match and another miss.
    """
    settings_target = os.path.join(root, ".claude", "settings.json")
    template_target = os.path.join(root, "settings-template.json")
    settings_key = template_key = None
    for edit in prop["edits"]:
        rel = edit["file"]
        if settings_key is None and _same_file(root, rel, settings_target):
            settings_key = rel
        if template_key is None and _same_file(root, rel, template_target):
            template_key = rel
    return settings_key, template_key


def is_rule_text(rel):
    """The SHAPE half of "is this rule text", in one place.

    Two callers ask it -- the `replace` scope pin and the frontmatter pin -- and
    two spellings of one question is the drift class round 2 found in the path
    normalization and round 3 found again between the token census and the
    frontmatter nobody was reading.

    Depth-permissive on purpose, and that is now safe: _rule_marks walks the
    whole rules/ tree, so a rule in a subdirectory is inside the content census
    and inside these pins together. It used to be inside replace's reach and
    outside the census at the same time (PR #70 round 4, minor).
    """
    return rel.startswith(RULES_DIR + os.sep) and rel.endswith(".md")


def rule_text_only(root, rel, settings_key, template_key, op="replace"):
    """`replace` is the only non-additive op, so its reach is pinned to rule TEXT.

    Three checks, because each alone has a hole the other two cover:

      identity : rel IS .claude/settings.json or settings-template.json under
                 some spelling. resolve_special_keys matches by inode, not by
                 string, so a case variant or a ./ spelling of a guarded file is
                 recognised here. It does NOT merge two keys into one -- that is
                 refuse_duplicate_spellings' job, upstream, and round 5 found the
                 hole left when this docstring claimed otherwise.
      shape    : anything that is not .claude/rules/<name>.md is out. agents/ and
                 output-styles/ keep the additive-only guarantee they had before
                 this op existed; widening to them is a separate decision with a
                 separate blast radius, not a side effect of ASK-289.
      realpath : a symlink parked at .claude/rules/x.md pointing somewhere else.
                 scoped_path permits that today -- it only asks that the target
                 stay under .claude/ -- so a string-shape check alone waves it
                 through. Same class as settings.local.json (round 1) and the
                 "./" spelling (round 2): a second name only some guards see.
    """
    if rel == settings_key or rel == template_key:
        raise Refusal("%s may not target %s (rule text only)" % (op, rel))
    if not is_rule_text(rel):
        raise Refusal("%s is only permitted on %s%s*.md (rule text only), got %s"
                      % (op, RULES_DIR, os.sep, rel))
    rules_dir = os.path.realpath(os.path.join(root, RULES_DIR))
    real = os.path.realpath(os.path.join(root, rel))
    if not real.startswith(rules_dir + os.sep):
        raise Refusal("%s target resolves outside %s%s: %s" % (op, RULES_DIR, os.sep, rel))


def scoped_path(root, rel, paired_ok=False):
    """Resolve rel under root/.claude, refusing anything that escapes it.

    Checks the REAL path, so a symlink planted inside .claude/ that points at
    ~/.ssh or at the repo's own hooks cannot be used as an exit.

    ONE file outside .claude/ is reachable, and only in lockstep: repo-root
    settings-template.json. kipi update rebuilds every instance's settings.json
    from the template alone, and settings-template-sync-check fails in BOTH
    directions -- a hook in only one of the two files is a red gate either way.
    So the pair cannot be landed in two steps by two actors; it has to move in
    one transaction or the repo is broken in between. It is permitted only when
    the same proposal also edits .claude/settings.json (see PAIRED_OUTSIDE use in
    main). Nothing else outside .claude/ is reachable by any path or flag.
    """
    if os.path.isabs(rel):
        raise Refusal("edit path must be relative, got %s" % rel)
    norm = os.path.normpath(rel)
    if norm.startswith("..") or os.path.isabs(norm):
        raise Refusal("edit path escapes the repo: %s" % rel)
    if norm in PAIRED_OUTSIDE:
        if not paired_ok:
            raise Refusal("%s may only be edited together with .claude/settings.json" % norm)
        return os.path.join(root, norm)
    if not (norm == ".claude" or norm.startswith(".claude" + os.sep)):
        raise Refusal("edit path is outside .claude/: %s" % rel)

    # settings.local.json is REFUSED, not merely unchecked.
    #
    # It is the whole tool undone by one filename. permission_surface_check and
    # the hook census both key off ".claude/settings.json"; the local override
    # carries its own permissions.allow and hooks, so a proposal aimed here would
    # widen permissions while the ratchet, the additive-only vocabulary and the
    # census all inspected a file the proposal never touched, and reported clean.
    # sp-f434981b already noted this file is excluded from the tripwire as too
    # noisy while still carrying permissions.allow; this is the same file biting
    # from the other side.
    #
    # Refused rather than checked: it is untracked and machine-local, so a change
    # here leaves no reviewable trace, and a tool whose purpose is AUDITABLE
    # config changes has no business writing it.
    # Lowercased: on a case-insensitive filesystem .claude/Settings.Local.json is
    # the SAME file, and an exact-case check would wave it through. On a
    # case-sensitive filesystem that name is a different file that does not
    # exist, so refusing it costs nothing and fails closed either way.
    if os.path.basename(norm).lower() in REFUSED_BASENAMES:
        raise Refusal("%s may not be edited through this path (untracked local override)"
                      % os.path.basename(norm))

    claude_dir = os.path.realpath(os.path.join(root, ".claude"))
    full = os.path.join(root, norm)
    probe = full
    while not os.path.exists(probe) and os.path.dirname(probe) != probe:
        probe = os.path.dirname(probe)
    real_existing = os.path.realpath(probe)
    if not (real_existing == claude_dir or real_existing.startswith(claude_dir + os.sep)):
        raise Refusal("edit path resolves outside .claude/: %s" % rel)
    return full


# ------------------------------------------------------------------- editing

def _unique_anchor_hits(content, anchor, rel):
    """Anchor arithmetic, shared by every anchored op.

    One copy on purpose: when `replace` arrived it grew a second ambiguity check
    beside this one, and the mutation case that proves the check is load-bearing
    then matched two lines and aborted the suite. Two copies of a guard is also
    two chances for them to drift apart -- the same two-readers defect round 2
    found in the path normalization.
    """
    hits = content.count(anchor)
    if hits > 1:
        raise Refusal("anchor matches %d times (must be exactly 1) in %s: %r" % (hits, rel, _snip(anchor)))
    return hits


def _guard_frontmatter(rel, before, after):
    """A rule's frontmatter block may not move, whatever op moved it.

    Compared before/after rather than "is the anchor inside the block": that
    also catches an insert that ADDS or CLOSES a --- fence, which moves the
    frontmatter boundary without the anchor ever sitting in it. Equality is
    transitive, so checking each edit holds across a whole proposal.

    Called for EVERY op with prior content, not just `replace`. The round-3 fix
    lived inside the replace branch, which left insert_before free to wedge a
    never-matching paths: block above the H1 of a rule that had no frontmatter
    yet -- additive text, dead rule, rc=0 (PR #70 round 4, major).
    """
    if not is_rule_text(rel):
        return
    if _frontmatter(after) != _frontmatter(before):
        raise Refusal(
            "edit may not change the frontmatter of %s; the scoping keys "
            "decide whether the rule loads at all" % rel)


def apply_edit(content, edit, rel):
    """Return (new_content, already_satisfied). Pure; never touches disk.

    Every op that has prior content leaves through the single _guard_frontmatter
    call at the bottom. One exit on purpose: a per-branch guard is what round 4
    found missing on three of the four branches.
    """
    op = edit["op"]
    ins = edit["insert"]

    if op in REPIN_OPS:
        hp = _hook_pin()
        if hp is None:
            raise Refusal("%s: hook_pin.py is not beside the engine" % op)
        try:
            fn = hp.repin_text if op == "repin_hooks" else hp.unpin_text
            new, _counts = fn(content, ins.split(), hp.load_registry())
        except (hp.PinError, OSError, ValueError) as exc:
            raise Refusal("%s in %s: %s" % (op, rel, exc))
        return new, new == content

    if op == "create_file":
        # No prior content, so there is no frontmatter to preserve. A brand-new
        # rule declaring its own scope is an addition, not a narrowing.
        if content is None:
            return ins, False
        if content == ins:
            return content, True
        raise Refusal("create_file target already exists with different content: %s" % rel)

    if op == "append":
        if content.endswith(ins):
            return content, True
        new = content + ins

    elif op == "rescope":
        old_paths, span = _paths_block(content, rel)
        new_paths = _rescope_globs(ins, rel)
        if new_paths == old_paths:
            return content, True
        block = "paths:\n" + "".join('  - "%s"\n' % p for p in new_paths)
        # The one exit that is NOT _guard_frontmatter. Only the block's own span
        # is rebuilt, so every byte outside it, body included, is the old text.
        return content[:span[0]] + block + content[span[1]:], False

    elif op == "replace":
        anchor = edit["anchor"]
        # An anchor that survives into its own replacement never converges: the
        # next run finds it again, inserts again, and the file grows forever
        # while "already applied" stays undetectable. Refused, not tolerated --
        # extending text is what the additive ops are for.
        if anchor in ins:
            raise Refusal(
                "replace anchor is contained in the insert, so it never converges in %s; "
                "use insert_after/insert_before to extend text" % rel)
        if _unique_anchor_hits(content, anchor, rel) == 0:
            # Anchor gone AND the replacement sitting there exactly once is the
            # signature of a completed earlier run, not of a bad proposal. Same
            # already-satisfied contract the insert ops report.
            if content.count(ins) == 1:
                return content, True
            raise Refusal("anchor not found in %s: %r" % (rel, _snip(anchor)))
        new = content.replace(anchor, ins, 1)

    else:
        anchor = edit["anchor"]
        if _unique_anchor_hits(content, anchor, rel) == 0:
            raise Refusal("anchor not found in %s: %r" % (rel, _snip(anchor)))
        pos = content.index(anchor)
        if op == "insert_after":
            cut = pos + len(anchor)
            if content[cut:cut + len(ins)] == ins:
                return content, True
            new = content[:cut] + ins + content[cut:]
        else:  # insert_before
            if content[max(0, pos - len(ins)):pos] == ins:
                return content, True
            new = content[:pos] + ins + content[pos:]

    _guard_frontmatter(rel, content, new)
    return new, False


def _snip(text, n=60):
    flat = " ".join(text.split())
    return flat if len(flat) <= n else flat[:n] + "..."


# ------------------------------------------------------------------- census

def _hook_entries(settings):
    out = set()
    hp = _hook_pin()
    for event, groups in (settings.get("hooks") or {}).items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            matcher = group.get("matcher", "")
            for hook in group.get("hooks") or []:
                if isinstance(hook, dict) and "command" in hook:
                    # The exact command string is the census member. Inserting
                    # " || true" after it makes the OLD string vanish, which the
                    # ratchet reports as a removal. That is the point. A pinned
                    # command (ASK-7106) counts as the instance form it inverts to.
                    command = hook["command"]
                    if hp is not None:
                        command = hp.unpin(command)
                    out.add("%s|%s|%s" % (event, matcher, command))
    return out


def _dir_names(path):
    if not os.path.isdir(path):
        return set()
    return {n for n in os.listdir(path) if not n.startswith(".")}


def _frontmatter(text):
    """The leading --- block, or "" when the file has none. See _FRONTMATTER."""
    match = _FRONTMATTER.match(text or "")
    return match.group(0) if match else ""


# A top-level paths: key followed by its quoted list items, inside the frontmatter.
# Only this one shape is read; any other spelling is refused rather than parsed,
# so the rescope and the loader never disagree about what the list was.
_PATHS_BLOCK = re.compile(r'^paths:\n((?:  - "[^"\n]*"\n)+)', re.M)
_PATHS_ITEM = re.compile(r'^  - "([^"\n]*)"$', re.M)
# Glob text only. A quote, backslash or newline would leave its YAML string.
_SCOPE_GLOB = re.compile(r'\A[A-Za-z0-9_.*?\[\]!/@+-]+\Z')


def _paths_block(content, rel):
    """(old_paths, (start, end)) of the paths: block, offsets into content."""
    front = _frontmatter(content)
    match = _PATHS_BLOCK.search(front) if front else None
    if not match:
        raise Refusal("rescope needs a paths: list in the frontmatter of %s" % rel)
    return _PATHS_ITEM.findall(match.group(1)), (match.start(), match.end())


def _rescope_globs(ins, rel):
    globs = [line.strip() for line in ins.splitlines() if line.strip()]
    # A leading ! is a gitignore negation: it cancels earlier globs, and
    # scope_matches does not model it, so a witness check would read it as a
    # literal name and pass a scope that drops a governed path (PR #960 review).
    negated = [g for g in globs if g.startswith("!")]
    if negated:
        raise Refusal("rescope glob is a negation in %s: %r" % (rel, negated[0]))
    bad = [g for g in globs if not _SCOPE_GLOB.match(g)]
    if bad:
        raise Refusal("rescope glob is not plain glob text in %s: %r" % (rel, bad[0]))
    if len(set(globs)) != len(globs):
        raise Refusal("rescope repeats a glob in %s" % rel)
    return globs


def scope_glob_regex(pattern):
    """One paths: glob as a regex, in the loader's semantics.

    Written out, not glob.translate: CI runs Python 3.12 and translate is 3.13+.
    `**/` is zero or more directories, a bare `**` is anything, `*` and `?` stay
    inside one path segment, `[...]` is a class (`[!x]` negates). Whether Claude
    Code agrees is not this function's claim: the receipt is a real run that
    reads a witness path and loads the rule (ASK-6057 PR body).
    """
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        elif pattern[i] == "[" and "]" in pattern[i + 1:]:
            end = pattern.index("]", i + 1)
            body = pattern[i + 1:end]
            if body.startswith("!"):
                body = "^" + body[1:]
            out.append("[" + body.replace("\\", "\\\\") + "]")
            i = end + 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def scope_matches(globs, path):
    """Does a rule with these paths: globs load when `path` is touched?

    Gitignore semantics, which is what the loader showed on a real run: a glob
    that matches a PARENT directory matches every file below it, and a glob with
    no slash matches a name at any depth. Scar, 2026-11-30: `q-system/*` passed
    plain-glob witnesses here, then a real `claude -p` read of
    q-system/output/plans/<x>.md still loaded folder-structure.md (12,957 chars).
    """
    parts = path.strip("/").split("/")
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    for glob in globs:
        glob = glob.strip("/")
        names = parts if "/" not in glob else prefixes
        rx = scope_glob_regex(glob)
        if any(rx.match(name) for name in names):
            return True
    return False


def check_rescope(root, rel, before, after):
    """A rescope lands only when its witnesses say the rule still governs its subject.

    governs : paths the rule is about. Each must match the OLD scope (a witness
              the rule never loaded on is evidence of nothing) and the NEW one
              (dropping it is switching the rule off for its own subject, the
              PR #70 round 3 major this file refuses everywhere else).
    spares  : paths the narrowing is for. Each must match neither.
    """
    path = os.path.join(root, SCOPE_WITNESSES)
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise Refusal("rescope needs witnesses in %s: %s" % (SCOPE_WITNESSES, exc))
    name = os.path.relpath(rel, RULES_DIR)
    entry = ((data or {}).get("rules") or {}).get(name)
    if not isinstance(entry, dict) or not entry.get("governs"):
        raise Refusal("rescope of %s has no governs witness in %s" % (name, SCOPE_WITNESSES))
    old, _ = _paths_block(before, rel)
    new, _ = _paths_block(after, rel)
    for witness in entry["governs"]:
        if not scope_matches(old, witness):
            raise Refusal("governs witness %s is outside the old scope of %s" % (witness, name))
        if not scope_matches(new, witness):
            raise Refusal("rescope of %s drops governed path %s" % (name, witness))
    for spare in entry.get("spares") or []:
        if scope_matches(new, spare):
            raise Refusal("rescope of %s still matches spared path %s" % (name, spare))
    # Narrowing only. Witnesses bound the downward direction; without this a
    # proposal put morning-pipeline.md on every .py/.sh/.ts/.yml at exit 0 with
    # every gate green (PR #960 review round 1, major). Checked over the real
    # files, not the globs: glob containment is undecidable in general, a file
    # list is not.
    # Layer 1, on the globs themselves (review round 2, major): a candidate file
    # list cannot see an ignored or not-yet-created subtree, so a widening onto
    # q-system/output/analyses/** applied at exit 0. Every new glob must be
    # PROVABLY inside an old one; anything the check cannot prove is refused.
    for glob in new:
        if not any(_glob_covered(o, glob) for o in old):
            raise Refusal("rescope of %s widens: %s is not provably inside the old scope"
                          % (name, glob))
    # Layer 2, cheap: the real files and witnesses, in the loader's semantics.
    for candidate in _scope_candidates(root, entry):
        if scope_matches(new, candidate) and not scope_matches(old, candidate):
            raise Refusal("rescope of %s widens onto %s, which the old scope did not load on"
                          % (name, candidate))


_GLOB_META = re.compile(r"[*?\[\]]")


def _norm_glob(glob):
    """A slashless glob matches a name at any depth: spell that out as **/glob."""
    glob = glob.strip("/")
    return glob if "/" in glob else "**/" + glob


def _segment_inside(new_seg, old_seg):
    """Conservative: True only when every name new_seg matches, old_seg matches."""
    if new_seg == old_seg or old_seg == "*":
        return True
    if old_seg.startswith("*") and not _GLOB_META.search(old_seg[1:]):
        tail = old_seg[1:]
        return new_seg.endswith(tail) and not _GLOB_META.search(new_seg[-len(tail):])
    if old_seg.endswith("*") and not _GLOB_META.search(old_seg[:-1]):
        head = old_seg[:-1]
        return new_seg.startswith(head) and not _GLOB_META.search(new_seg[:len(head)])
    return False


def _glob_covered(old, new):
    """Is every path `new` loads on also loaded by `old`? Syntactic, never a file list.

    Proves three shapes and refuses the rest:
      equal          : the same glob after slashless normalisation.
      D/** or D/**/* : D all literal; covers a new glob whose leading segments
                       are D, literally, with at least one segment after.
      **/S           : S one segment; covers a new glob whose LAST segment is
                       provably inside S (exact, `*`, `*literal`, `literal*`).
                       Loader semantics make this sound: a new match is a path
                       with some component matching that last segment, and old
                       matches any path with a component matching S.
    """
    old, new = _norm_glob(old), _norm_glob(new)
    if old == new:
        return True
    o, n = old.split("/"), new.split("/")
    for tail in (["**"], ["**", "*"]):
        d = o[:-len(tail)]
        if o[-len(tail):] == tail and d and not any(_GLOB_META.search(s) for s in d):
            if len(n) > len(d) and n[:len(d)] == d:
                return True
    if len(o) == 2 and o[0] == "**" and "**" not in o[1]:
        return _segment_inside(n[-1], o[1])
    return False


def _scope_candidates(root, entry):
    """Every path a widening could reach: the tracked files of root, or a walk of
    root when it is not a git checkout, plus the witnesses themselves."""
    paths = []
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True,
                             text=True, timeout=60)
        if out.returncode == 0:
            paths = [p for p in out.stdout.split("\0") if p]
    except (OSError, subprocess.SubprocessError):
        paths = []
    if not paths:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != ".git"]
            paths.extend(os.path.relpath(os.path.join(dirpath, f), root) for f in filenames)
    return paths + list(entry.get("governs") or []) + list(entry.get("spares") or [])


def _rule_marks(rules_dir):
    """Read every rule ONCE and return (token_marks, line_marks).

    One walk and one read per file on purpose. Two functions each opening the
    same rules is two readers free to drift -- the defect class round 2 found in
    the path normalization and round 3 found again between the token census and
    the frontmatter it never looked at.

    The rules census used to be _dir_names -- a directory listing, which is
    blind to everything that happens inside a file. That was fine while every op
    was additive. It is not fine now that `replace` exists: a replace keeps the
    filename and can gut what the file says, and the listing would report clean.

    Two token classes are countable without judgement, which is the bar for a
    ratchet member:

      enforced : the file claims (ENFORCED anywhere. Demoting a rule to advisory
                 is enforcement-weakening whether or not the prose is honest. If
                 the claim is genuinely false, the fix is to correct the SCOPE
                 (which replace now allows) or to take the marker off through a
                 different tool and a real conversation -- same standing as
                 removing a hook.
      exec     : a named .py/.sh the rule routes a reader to. A rule whose
                 pointer to its enforcer vanishes is a rule nobody can act on.

    Deliberately NOT counted: prose meaning and tone. A ratchet that tried to
    judge those would refuse the honest corrections this op exists to enable.

    LINE MARKS are the second half, and they exist because tokens alone are not
    enough: 5 of this repo's 34 rules carry NEITHER token class (security.md has
    no (ENFORCED marker and names no script), so a replace swapped the whole
    475-char body of one for a single sentence while the token census reported
    rule_marks 113 -> 113 and the tool exited OK applied. Measured 2026-08-02,
    PR #70 round 3 major.

    A count only becomes visible to ratchet_check's set-difference when it is
    encoded as a SET, hence one mark per substantive line INDEX. Dropping a line
    drops the highest index, which is exactly the refusal wanted.

    Lines, not words or characters: rewording a line has to stay free, because
    that IS the correction this op exists for, while deleting lines must not. So
    a replace may reword a rule and may grow it; it may never shorten it. The
    residue is named in the module docstring rather than papered over: a rewrite
    that keeps the shape and hollows out the meaning still passes.
    """
    token_marks = set()
    line_marks = set()
    if not os.path.isdir(rules_dir):
        return token_marks, line_marks
    # os.walk, not os.listdir. rule_text_only permits a rule at any depth under
    # rules/, so a one-level census left a subdirectory rule inside replace's
    # reach and outside every content check at once (PR #70 round 4, minor). The
    # mark key is the path relative to rules/, which is identical to the old
    # filename for every top-level rule, so nothing that was censused stops being.
    for dirpath, dirnames, filenames in os.walk(rules_dir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for filename in sorted(filenames):
            if filename.startswith(".") or not filename.endswith(".md"):
                continue
            full = os.path.join(dirpath, filename)
            name = os.path.relpath(full, rules_dir)
            try:
                with open(full) as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
            for ref in set(_EXEC_REF.findall(text)):
                token_marks.add("%s|exec|%s" % (name, ref))
            # (ENFORCED is counted twice, and the second count is the one that
            # closes the hole. A whole-file presence boolean let a replace lift
            # the marker off the heading that DECLARES the rule enforced and park
            # the token in a sentence saying the rule is advisory -- the token was
            # still in the file, so the census reported clean (PR #70 round 4).
            #   occurrences      : total, so losing one anywhere is visible.
            #   enforced-heading : how many HEADING lines carry it, so moving it
            #                      out of a heading and into prose drops a mark.
            # Counts encoded as sets, never positions: rewording a heading and
            # adding a section above it both have to stay free, and only a count
            # survives both. Same encode-a-count-as-a-set trick as line marks,
            # for the same reason -- ratchet_check compares sets.
            for index in range(text.count("(ENFORCED")):
                token_marks.add("%s|enforced|%d" % (name, index))
            lines = text.splitlines()
            headings = sum(1 for line in lines
                           if _HEADING.match(line) and "(ENFORCED" in line)
            for index in range(headings):
                token_marks.add("%s|enforced-heading|%d" % (name, index))
            # The paths: glob lines are scope, not rule text: only rescope can move
            # them, bounded by witnesses both ways. Counting them refused every
            # pure narrowing as "rule_lines would disappear" (PR #960 review).
            front = _frontmatter(text)
            scope = _PATHS_BLOCK.search(front) if front else None
            scope_lines = scope.group(0).count("\n") if scope else 0
            substantive = sum(1 for line in lines if line.strip()) - scope_lines
            for index in range(substantive):
                line_marks.add("%s|line|%d" % (name, index))
    return token_marks, line_marks


# The `.claude/` entries census() reads. The staging copy carries these and
# nothing else.
#
# WHY THIS IS AN ALLOWLIST AND NOT AN IGNORE LIST (ASK-1118). The staging copy
# used to be a full `copytree` of `.claude/`, which is fine for a repo's config
# tree and makes the tool unusable on the tree that matters most: `~/.claude` is
# 3.8G on this machine (`projects/` alone is 2.4G of transcripts) against 3.5Gi
# free on the only volume, so `--root $HOME` died with 128 x [Errno 28] before it
# read a single line. The one gate an agent must never hand-edit --
# `~/.claude/hooks/destructive-op-deny.sh` -- therefore had no sanctioned repair
# path at all, which is the failure this repo is least able to afford: it means
# the repo cannot fix its own guards.
#
# An ignore list fails OPEN. A future census member reading something inside a
# newly-ignored directory would read as ABSENT in the copy, the ratchet would
# count zero and wave a removal through. An allowlist fails the same way on its
# own, which is why it is not on its own: `main` proves the copy census-EQUAL to
# the live tree on every run before trusting a census taken on it, so a member
# this tuple does not carry becomes a refusal instead of a blind spot.
CENSUS_CLAUDE_INPUTS = ("settings.json", "rules", "agents", "output-styles")


def stage_census_copy(root, copy_root):
    """Copy the `.claude/` entries census() reads into copy_root. Nothing else.

    Symlinks are copied AS links, never followed, for the same reason
    claude-integrity-tripwire.py measures a watched symlink by where it points:
    following one turns a copy into an arbitrary-read primitive.
    """
    src_base = os.path.join(root, ".claude")
    dst_base = os.path.join(copy_root, ".claude")
    os.makedirs(dst_base)
    for name in CENSUS_CLAUDE_INPUTS:
        src = os.path.join(src_base, name)
        dst = os.path.join(dst_base, name)
        if os.path.islink(src):
            os.symlink(os.readlink(src), dst)
        elif os.path.isdir(src):
            shutil.copytree(src, dst, symlinks=True)
        elif os.path.isfile(src):
            shutil.copy2(src, dst)


def census(root):
    """Count the live enforcement points. Enforcement may only grow."""
    c = {}
    settings_path = os.path.join(root, ".claude", "settings.json")
    settings = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path) as fh:
                settings = json.load(fh)
        except ValueError:
            settings = {}
    c["hooks"] = _hook_entries(settings)
    perms = settings.get("permissions") or {}
    c["deny"] = set(perms.get("deny") or [])
    c["rules"] = _dir_names(os.path.join(root, ".claude", "rules"))
    c["rule_marks"], c["rule_lines"] = _rule_marks(os.path.join(root, ".claude", "rules"))
    c["agents"] = _dir_names(os.path.join(root, ".claude", "agents"))
    c["output_styles"] = _dir_names(os.path.join(root, ".claude", "output-styles"))

    # The manifest is assembled from q-system/.q-system/capability/ -- one JSON
    # fragment per declaration, so two branches declaring two tests write two
    # files instead of colliding on one array. `load` records problems into the
    # list it is handed and never raises: this census is a ratchet input, and a
    # single malformed fragment must not crash the tool that would let you fix
    # it (the file read it replaced swallowed ValueError for the same reason).
    tests = set()
    capmod = _capability_manifest()
    data = (capmod.load(root, []) if capmod else None) or {}
    for entry in data.get("expected_tests") or []:
        if isinstance(entry, dict) and "path" in entry:
            tests.add(entry["path"])
    c["manifest_tests"] = tests
    return c


def ratchet_check(before, after):
    for key in sorted(before):
        gone = before[key] - after.get(key, set())
        if gone:
            raise Refusal(
                "enforcement ratchet: %d %s entr(ies) would disappear, first: %s"
                % (len(gone), key, _snip(sorted(gone)[0]))
            )
        if len(after.get(key, set())) < len(before[key]):
            raise Refusal(
                "enforcement ratchet: %s count would drop %d -> %d"
                % (key, len(before[key]), len(after.get(key, set())))
            )


def permission_surface_check(root, staged_settings_text):
    """permissions.allow / defaultMode may not move; deny may only grow."""
    live_path = os.path.join(root, ".claude", "settings.json")
    if not os.path.isfile(live_path):
        return
    with open(live_path) as fh:
        live = json.load(fh)
    try:
        staged = json.loads(staged_settings_text)
    except ValueError as exc:
        raise Refusal("settings.json would no longer be valid JSON: %s" % exc)

    for section, key in REFUSED_SURFACES:
        a = (live.get(section) or {}).get(key)
        b = (staged.get(section) or {}).get(key)
        if a != b:
            raise Refusal("%s.%s may not be changed through this path" % (section, key))

    live_deny = set((live.get("permissions") or {}).get("deny") or [])
    staged_deny = set((staged.get("permissions") or {}).get("deny") or [])
    missing = live_deny - staged_deny
    if missing:
        raise Refusal("permissions.deny would lose: %s" % _snip(sorted(missing)[0]))


# -------------------------------------------------------------------- gates

def _hook_script_paths(settings):
    """Every $CLAUDE_PROJECT_DIR-relative script a hook command references."""
    found = set()
    pat = re.compile(r'\$CLAUDE_PROJECT_DIR/([A-Za-z0-9_./-]+\.(?:py|sh))')
    for entry in _hook_entries(settings):
        command = entry.split("|", 2)[2]
        # A `test -f X && ...` guard makes a missing script a deliberate no-op,
        # so those are not a broken-wiring finding.
        if "test -f" in command:
            continue
        for m in pat.finditer(command):
            found.add(m.group(1))
    return found


def gate_settings_parses(root):
    p = os.path.join(root, ".claude", "settings.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p) as fh:
            json.load(fh)
        return True
    except ValueError:
        return False


def gate_hook_scripts_exist(root):
    p = os.path.join(root, ".claude", "settings.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p) as fh:
            settings = json.load(fh)
    except ValueError:
        return False
    for rel in _hook_script_paths(settings):
        if not os.path.exists(os.path.join(root, rel)):
            return False
    return True


def _external_gate(root, rel, args):
    script = os.path.join(root, rel)
    if not os.path.isfile(script):
        return None
    env = dict(os.environ)
    env["KIPI_NOTIFY"] = "/usr/bin/true"
    try:
        proc = subprocess.run(
            [sys.executable, script] + args,
            cwd=root, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except OSError:
        return None
    return proc.returncode == 0


def gate_template_parses(root):
    """settings-template.json must still parse.

    This gate was missing on the first real run and the tool happily reported
    "gates held" after writing a template that no longer parsed -- the anchor had
    ended on an opening brace. Every file this tool can write needs a validity
    gate, not just the ones under .claude/.
    """
    p = os.path.join(root, "settings-template.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p) as fh:
            json.load(fh)
        return True
    except ValueError:
        return False


GATES = (
    ("settings-json-parses", gate_settings_parses),
    ("settings-template-parses", gate_template_parses),
    ("hook-scripts-exist", gate_hook_scripts_exist),
    ("settings-template-sync",
     lambda root: _external_gate(root, "q-system/.q-system/scripts/settings-template-sync-check.py", ["--check"])),
    ("validate-separation",
     lambda root: _external_gate(root, "validate-separation.py", [])),
)


def run_gates(root):
    """None means not-applicable in this tree; it never counts as a regression."""
    return {name: fn(root) for name, fn in GATES}


def gate_regression(before, after):
    for name in before:
        if before.get(name) is True and after.get(name) is not True:
            return name
    return None


# -------------------------------------------------------- preconditions

def check_requires(root, prop, log):
    req = prop.get("requires") or {}
    for rel in req.get("files_present") or []:
        if not os.path.exists(os.path.join(root, rel)):
            raise Refusal("required file missing: %s" % rel)
        log.append("require ok: %s present" % rel)

def is_templateless_instance(root):
    """True for an instance tree: no settings-template.json and not the skeleton.

    The pair rule below exists because kipi update rebuilds settings.json from
    the SKELETON's template. That is a skeleton concern. An instance carries no
    template of its own (measured 2026-11-06: 0 of 21 registered instances), and
    kipi-settings-merge.py unions instance-added hooks into the rebuilt file, so
    an instance hook wired only in .claude/settings.json survives every update.
    Before this existed the pair rule refused EVERY instance settings.json edit,
    and two ready gates (consulting gate-draft, [client] case gate) had no lawful
    way in (ASK-3685).

    The skeleton is told apart by instance-registry.json at its root, the marker
    instance-automation-guard.py already reads. A skeleton whose template went
    missing is broken, not an instance, so it keeps the refusal.

    lexists, not exists: a DANGLING settings-template.json symlink reads as
    absent to exists(), so the tree looked like an instance and an edit creating
    the symlink's target under .claude/ bootstrapped a template by another name
    (codex review of PR #615). Any directory entry by that name, live or
    dangling, means this is not a template-less instance. The registry marker
    gets the same rule: with exists() a dangling instance-registry.json symlink
    flipped a skeleton missing its template into instance mode (fleet reviewer,
    PR #615).
    """
    return (not os.path.lexists(os.path.join(root, "settings-template.json"))
            and not os.path.lexists(os.path.join(root, "instance-registry.json")))


def check_template_pairs(root, prop, staged, template_key, log):
    """settings.json and settings-template.json are both-or-neither.

    kipi update rebuilds every instance's settings.json from the TEMPLATE only,
    so a hook wired in one and not the other runs dead somewhere, and
    settings-template-sync-check fails in BOTH directions.

    Checked against the STAGED template, not the on-disk one: the proposal that
    arms a hook is usually the same proposal that adds it to the template, so an
    on-disk-only check refused the very shape this exists to support. Caught by
    running the first real proposal against a copy of the live tree.
    """
    req = prop.get("requires") or {}
    commands = req.get("template_pairs") or []
    if not commands:
        return
    if template_key is not None:
        content = staged[template_key]
        origin = "this proposal"
    else:
        tpl = os.path.join(root, "settings-template.json")
        if not os.path.isfile(tpl):
            raise Refusal("settings-template.json missing; cannot verify the pair")
        with open(tpl) as fh:
            content = fh.read()
        origin = "the existing template"
    for command in commands:
        if command not in content:
            raise Refusal("settings-template.json does not carry: %s" % _snip(command))
        log.append("pair ok: %s carries %s" % (origin, _snip(command)))


# ----------------------------------------------------------- login mirror
#
# ASK-6125. The backup Claude logins (the dirs in claude-accounts.json) are a
# user settings layer like ~/.claude, and claude_failover.may_switch refuses to
# move a tool-using run onto a login that lacks a gate hook of the current one
# (RULE-2026-11-30-S). Measured 2026-11-30: each backup carried 1 hook to the
# default's 37, and the proposal path could not fix it, because scoped_path
# refuses anything outside .claude/ and the default's hook commands carry
# machine paths, so no static proposal can live in this public repo. So the
# edit is GENERATED at apply time from the default login, and it is
# deliberately narrower than a proposal: it can add a hook the default already
# runs to a dir the accounts list names, and nothing else. No removal, no
# rewrite, no other key, no dir the list does not name, never the default.


def _failover_module():
    """claude_failover owns the login list, the default dir and what a hook is.
    Imported, not copied, so the mirror and the parity check it must satisfy
    cannot disagree about any of the three."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude_failover.py")
    spec = importlib.util.spec_from_file_location("_kipi_claude_failover", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read_login_settings(cf, account):
    p = os.path.join(account, "settings.json")
    if not os.path.isfile(p):
        raise Refusal("%s: settings.json missing; nothing was written" % cf.label(account))
    try:
        with open(p, encoding="utf-8") as fh:
            settings = json.load(fh)
    except (OSError, ValueError):
        settings = None
    hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
    if not isinstance(hooks, dict) or not all(
            isinstance(g, list) and all(isinstance(x, dict) for x in g) for g in hooks.values()):
        # Wrong shape is refused, never repaired: guessing where a hook goes in a
        # file we cannot parse is how a mirror would drop the one already there.
        raise Refusal("%s: settings.json unreadable as settings; nothing was written"
                      % cf.label(account))
    return settings


def _group_keys(group):
    return {k: v for k, v in group.items() if k != "hooks"}


def _wired(settings):
    """Every (event, group keys, command) a settings object wires, as tuples.

    Tuples, never "event|matcher|command" split back on "|" (PR #1183 round 1:
    the matcher "Edit|Write" made the split read "Write|<cmd>" as the command).
    Keyed by event and matcher, not command alone (same round: a gate the default
    runs on PreToolUse and PostToolUse landed on one event, and command-only
    parity read ok while the blocking PreToolUse copy was missing)."""
    out = set()
    unpin = _unpin_fn()
    for event, groups in (settings.get("hooks") or {}).items():
        for group in groups or []:
            keys = json.dumps(_group_keys(group), sort_keys=True)
            for hook in group.get("hooks") or []:
                if isinstance(hook, dict) and hook.get("command"):
                    out.add((event, keys, unpin(hook["command"])))
    return out


def _unpin_fn():
    """hook_pin.unpin, else identity. ASK-7106 (PR #1227 review, major): the mirror
    keyed a hook by raw text, so a default hook pinned to the dispatch copy read as
    missing from a backup carrying the instance form, and was added beside it: the
    backup ran the gate twice while the mirror reported parity ok."""
    hp = _hook_pin()
    return hp.unpin if hp is not None else (lambda c: c)


def _mirrored(default_settings, settings, enable=()):
    """`settings` plus every default hook it lacks on that event and matcher, and
    the count added. Hook dict copied whole (timeout and all). Each key in `enable`
    is set true in enabledPlugins (created only when there is one to set)."""
    out = json.loads(json.dumps(settings))
    for key in enable:
        out.setdefault("enabledPlugins", {})[key] = True
    hooks = out.setdefault("hooks", {})
    have = _wired(out)
    unpin = _unpin_fn()
    added = 0
    for event, groups in (default_settings.get("hooks") or {}).items():
        for group in groups:
            keys = _group_keys(group)
            for hook in group.get("hooks") or []:
                cmd = hook.get("command") if isinstance(hook, dict) else None
                slot = (event, json.dumps(keys, sort_keys=True), unpin(cmd) if cmd else cmd)
                if not cmd or slot in have:
                    continue
                target = next((g for g in hooks.setdefault(event, [])
                               if _group_keys(g) == keys), None)
                if target is None:
                    target = dict(keys, hooks=[])
                    hooks[event].append(target)
                target.setdefault("hooks", []).append(json.loads(json.dumps(hook)))
                have.add(slot)
                added += 1
    return out, added


# The only settings.json keys the mirror may change in a backup, and only by adding.
# hooks: the default's explicit gate commands (ASK-6125). enabledPlugins and
# extraKnownMarketplaces (sp-5494c1e2): after the hooks mirror, --parity still read
# "bots lacks 9 gate hook(s) of default", because no backup enabled a plugin, so the
# kipi-dsse, kipi-design, prd-os and kipi-core plugin gates never ran on a failover.
# Every other key (env, permissions, mcpServers, model, any oauth or token field) is
# refused, so this path can never carry a credential from one login to another.
MIRROR_KEYS = ("hooks", "enabledPlugins", "extraKnownMarketplaces")
# A marketplace declaration may say only where the marketplace lives. A `headers`
# block (or any field not listed) can hold a token, so it is refused, never copied.
SAFE_SOURCE_KEYS = frozenset(("source", "repo", "url", "path", "ref", "sparsePaths"))
_MISSING = object()


def _default_enabled(default_settings):
    """plugin@marketplace keys the default login turns on (a value of exactly true,
    the same reading claude_failover._plugin_hooks uses)."""
    on = default_settings.get("enabledPlugins")
    return sorted(k for k, v in (on if isinstance(on, dict) else {}).items()
                  if v is True and "@" in k)


def _addition_refused(key, name, value, default_settings):
    """Why adding `name: value` under settings[key] is not the mirror's to add, or None."""
    enabled = _default_enabled(default_settings)
    if key == "enabledPlugins":
        if name not in enabled or value is not True:
            return "enabledPlugins %s is not a plugin the default enables" % name
        return None
    if name not in {k.rsplit("@", 1)[1] for k in enabled}:
        return "extraKnownMarketplaces %s is no marketplace of a default plugin" % name
    src = value.get("source") if isinstance(value, dict) else None
    if set(value or {}) != {"source"} or not isinstance(src, dict) \
            or not set(src) <= SAFE_SOURCE_KEYS:
        return "extraKnownMarketplaces %s carries more than a source location" % name
    return None


def _mirror_ratchet(cf, account, before, after, default_settings):
    """Why the written file is not the additive mirror, or None. Run on the staged
    text and again on what landed: the second read is the one that catches a
    torn or raced write, and it is what triggers the revert. Also run after the
    claude CLI installed plugins, against the file as it was BEFORE the run, so a
    CLI write outside MIRROR_KEYS is reverted the same way."""
    name = cf.label(account)
    gone = _hook_entries(before) - _hook_entries(after)
    if gone:
        return "%s would lose hook %s" % (name, _snip(sorted(gone)[0]))
    if {k: v for k, v in before.items() if k not in MIRROR_KEYS} != \
            {k: v for k, v in after.items() if k not in MIRROR_KEYS}:
        return "%s: a key other than %s would change" % (name, ", ".join(MIRROR_KEYS))
    for key in MIRROR_KEYS[1:]:
        old, new = before.get(key, {}), after.get(key, {})
        if old == new:
            continue
        if not isinstance(old, dict) or not isinstance(new, dict):
            return "%s: %s is not a mapping" % (name, key)
        changed = sorted(k for k in old if new.get(k, _MISSING) != old[k])
        if changed:
            # Additive only: a backup's own false, or its own marketplace, stays.
            return "%s: %s %s would change" % (name, key, changed[0])
        for k in sorted(set(new) - set(old)):
            why = _addition_refused(key, k, new[k], default_settings)
            if why:
                return "%s: %s" % (name, why)
    lacking = _wired(default_settings) - _wired(after)
    if lacking:
        return "%s still lacks %d gate hook(s) of default" % (name, len(lacking))
    return None


# ------------------------------------------------- plugins a backup must carry
#
# sp-5494c1e2. Why the claude CLI installs, and the mirror never writes plugins/:
# measured 2026-12-15, ~/.claude-routines had no plugin installed at all, and
# ~/.claude-bots had its own installs but a stale kipi-core (1.13.42) one gate short,
# plus two plugins with no install record. So enabling alone leaves gaps, and
# claude_failover._plugin_hooks reads only THIS login's installed_plugins.json, so
# borrowing the default's install dirs would mean hand-writing Claude Code's own
# registry file next to Claude Code (two writers), and pointing at a cache dir the
# default prunes on its next update. `CLAUDE_CONFIG_DIR=<backup> claude plugin
# install --scope user` is that file's own writer; on a scratch config dir it wrote
# only enabledPlugins and extraKnownMarketplaces into settings.json, in about 4s,
# with no model call. The ratchet above still reads what it wrote.

_SOURCE_ARG = {"github": "repo", "git": "url", "url": "url", "directory": "path"}
MIRROR_SNAPSHOTS = ("settings.json", os.path.join("plugins", "installed_plugins.json"),
                    os.path.join("plugins", "known_marketplaces.json"))


def _read_json_or(path, empty):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        raise Refusal("%s unreadable; nothing was written" % os.path.basename(path))
    return data if isinstance(data, dict) else empty


def _plugin_gates(cf, config_dir, key):
    """Gate ids `key` runs from this login's own user-scope install, None if unknown."""
    try:
        return cf._plugin_hooks(config_dir, {key: True})
    except (OSError, ValueError, AttributeError, TypeError, KeyError, StopIteration):
        return None


def _marketplace_arg(default, mkt):
    """(the location to `marketplace add`, why not). Only the repo, url or path is
    passed, never the source object, so no header or token rides along."""
    known = _read_json_or(os.path.join(default, "plugins", "known_marketplaces.json"), {})
    src = (known.get(mkt) or {}).get("source") if isinstance(known.get(mkt), dict) else None
    field = _SOURCE_ARG.get(src.get("source")) if isinstance(src, dict) else None
    if not field or not isinstance(src.get(field), str):
        return None, "marketplace %s: default has no github, git, url or directory source" % mkt
    return src[field], None


def _plugin_plan(cf, default, account, settings, default_settings):
    """(claude plugin steps, keys to enable, notes) that make `account` run every
    plugin the default enables. Read only; the steps run later, under the lock."""
    steps, enable, notes = [], [], []
    own = settings.get("enabledPlugins")
    own = own if isinstance(own, dict) else {}
    known = _read_json_or(os.path.join(account, "plugins", "known_marketplaces.json"), {})
    refreshed = set()
    for key in _default_enabled(default_settings):
        if key in own and own[key] is not True:
            notes.append("%s: %s is off on this login, left as it is" % (cf.label(account), key))
            continue
        mkt = key.rsplit("@", 1)[1]
        want = _plugin_gates(cf, default, key)
        have = _plugin_gates(cf, account, key)
        if have is None or (want is not None and not want <= have):
            if mkt not in refreshed:
                if mkt in known:
                    steps.append(["marketplace", "update", mkt])
                else:
                    arg, why = _marketplace_arg(default, mkt)
                    if why:
                        notes.append("%s: %s not mirrored, %s" % (cf.label(account), key, why))
                        continue
                    steps.append(["marketplace", "add", "--scope", "user", arg])
                refreshed.add(mkt)
            # update, not install, over an existing user install: a stale version is
            # the bots kipi-core case, and install would refuse it as already there.
            installed = _read_json_or(
                os.path.join(account, "plugins", "installed_plugins.json"), {})
            has_user = any(isinstance(e, dict) and e.get("scope") == "user"
                           for e in (installed.get("plugins") or {}).get(key) or [])
            steps.append(["update" if has_user else "install", "--scope", "user", key])
        if own.get(key) is not True:
            enable.append(key)
    return steps, enable, notes


def _claude_plugin(account, args, log):
    """Run one `claude plugin` step against a backup; None on success, else why.

    The child gets CLAUDE_CONFIG_DIR and a bare PATH/HOME env, nothing else from
    ours, so no API key or token in this shell reaches it. Never -y: a plugin whose
    marketplace declares a command fails here instead of running it unread.
    KIPI_MIRROR_CLAUDE_BIN is the test seam (CI has no claude and no network)."""
    exe = os.environ.get("KIPI_MIRROR_CLAUDE_BIN") or shutil.which("claude")
    if not exe:
        return "claude CLI not found on PATH"
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "USER")
           if k in os.environ}
    env["CLAUDE_CONFIG_DIR"] = account
    what = "claude plugin %s %s" % (" ".join(args[:-1]), args[-1].rsplit("/", 1)[-1])
    try:
        p = subprocess.run([exe, "plugin"] + list(args), cwd=account, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "%s: %s" % (what, type(exc).__name__)
    log.append("%s -> %d %s" % (what, p.returncode, _snip((p.stdout + p.stderr).strip(), 200)))
    return None if p.returncode == 0 else "%s exited %d" % (what, p.returncode)


# ------------------------------------------------- agents a backup must carry
#
# ASK-7398. Measured 2026-12-19: usage-pacer moved runs onto ~/.claude-routines
# because ~/.claude hit 100% weekly, and no backup login had an agents/ dir. The
# consulting reply lane runs `claude --agent ryan`; on the backup the CLI listed the
# agents it had, without ryan, and exited 1, so 162 chief comment drafts failed with
# "no draft survived". The hooks and plugins mirror above never looked at agents/.
# Copied, not linked: a symlink into ~/.claude is the write claude-path-write-guard
# refused (ASK-282), and a copy keeps each login readable on its own. Additive only:
# a backup's own agent, even one that differs from the default, is left as it is.


def _agent_files(config_dir):
    """{file name: bytes} of the user agents a login carries (agents/*.md files)."""
    d = os.path.join(config_dir, "agents")
    try:
        names = sorted(os.listdir(d))
    except FileNotFoundError:
        return {}
    except OSError:
        raise Refusal("%s agents/ unreadable; nothing was written" % os.path.basename(config_dir))
    out = {}
    for n in names:
        p = os.path.join(d, n)
        if n.endswith(".md") and not n.startswith(".") and os.path.isfile(p):
            try:
                with open(p, "rb") as fh:
                    out[n] = fh.read()
            except OSError:
                raise Refusal("agent %s unreadable; nothing was written" % n)
    return out


def _agent_plan(cf, default_agents, account):
    """(agent file names to copy into `account`, notes). Read only."""
    d = os.path.join(account, "agents")
    try:
        present = set(os.listdir(d))
    except FileNotFoundError:
        present = set()
    except OSError:
        raise Refusal("%s agents/ unreadable; nothing was written" % cf.label(account))
    own = _agent_files(account)
    add = sorted(n for n in default_agents if n not in present)
    notes = ["%s: agent %s differs from default, left as it is" % (cf.label(account), n)
             for n in sorted(default_agents) if n in own and own[n] != default_agents[n]]
    return add, notes


def _write_agent(path, data):
    """Create one agent file. "x": never overwrites a file that appeared after staging."""
    with open(path, "xb") as fh:
        fh.write(data)


def _write_atomic(path, text):
    tmp_path = path + ".claude-changes.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp_path, path)


def mirror_logins(root):
    """--mirror-logins: stage every backup, write all or none, verify, revert.

    Exit 0 mirrored or already mirrored, 2 refused (nothing written), 3 written
    then restored. One line out, naming logins by label, never by path."""
    import fcntl
    cf = _failover_module()
    log = ["mirror-logins: add the default login's hooks, enabled plugins and user "
           "agents to every listed backup"]
    default = cf.default_dir()
    default_settings = _read_login_settings(cf, default)
    backups = [a for a in cf.accounts() if not cf._same(a, default)]
    if not backups:
        raise Refusal("no backup login listed in claude-accounts.json exists on this machine")

    # The repo's apply lock excludes a second mirror run; a flock on each login
    # dir is the same directory-lock convention kipi-settings-merge.py uses, so a
    # concurrent run on the same login refuses instead of losing a write.
    lock_dir = os.path.join(root, "q-system", "output", "claude-changes")
    os.makedirs(lock_dir, exist_ok=True)
    held = [open(os.path.join(lock_dir, ".apply.lock"), "w")]
    try:
        fcntl.flock(held[0].fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        for a in backups:
            fd = os.open(a, os.O_RDONLY)
            held.append(fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        _release(held)
        raise Refusal("another apply or mirror is running (lock held); nothing was written")
    try:
        return _mirror_locked(cf, root, log, default, default_settings, backups, lock_dir)
    finally:
        _release(held)


def _release(held):
    for h in held:
        if isinstance(h, int):
            os.close(h)
        else:
            h.close()


def _mirror_locked(cf, root, log, default, default_settings, backups, lock_dir):
    # Stage ALL before writing ANY: one unreadable backup refuses the run, so the
    # logins are never left half mirrored.
    staged = []
    notes = []
    agent_notes = []
    default_agents = _agent_files(default)
    agents_for = {}
    for a in backups:
        before = _read_login_settings(cf, a)
        steps, enable, why = _plugin_plan(cf, default, a, before, default_settings)
        after, added = _mirrored(default_settings, before, enable)
        bad = _mirror_ratchet(cf, a, before, after, default_settings)
        if bad:
            raise Refusal("mirror ratchet: %s; nothing was written" % bad)
        agents_for[a], differ = _agent_plan(cf, default_agents, a)
        staged.append((a, before, steps, enable, added))
        notes.extend(why)
        agent_notes.extend(differ)
        log.append("staged %s: +%d hook(s), +%d plugin(s), %d plugin step(s), +%d agent(s)"
                   % (cf.label(a), added, len(enable), len(steps), len(agents_for[a])))
    log.extend(notes + agent_notes)

    todo = [s for s in staged if s[2] or s[3] or s[4] or agents_for[s[0]]]
    if todo:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        backup_dir = os.path.join(lock_dir, ".backups", "mirror-logins-%s" % stamp)
        os.makedirs(backup_dir, exist_ok=True)
        # The CLI writes plugins/ too, so its two registry files are restored with
        # settings.json. Indexed, not by label alone: two dirs can share a label.
        snaps = {}
        for i, (a, _, _, _, _) in enumerate(todo):
            for rel in MIRROR_SNAPSHOTS:
                src = os.path.join(a, rel)
                keep = os.path.join(backup_dir, "%d-%s.%s" % (i, cf.label(a), os.path.basename(rel)))
                if os.path.isfile(src):
                    shutil.copy2(src, keep)
                    snaps[(a, rel)] = keep
                else:
                    snaps[(a, rel)] = None
        log.append("backup: %s" % backup_dir)
        written = []
        agents_made, dirs_made = [], []
        failed = None
        try:
            for a, before, steps, enable, _ in todo:
                path = os.path.join(a, "settings.json")
                written.append(a)
                for step in steps:
                    failed = _claude_plugin(a, step, log)
                    if failed:
                        break
                if failed:
                    break
                try:
                    mid = _read_login_settings(cf, a) if steps else before
                except Refusal:
                    failed = "%s: settings.json unreadable after claude plugin" % cf.label(a)
                    break
                after, _ = _mirrored(default_settings, mid, enable)
                failed = _mirror_ratchet(cf, a, before, after, default_settings)
                if failed:
                    break
                if after != mid:
                    _write_atomic(path, json.dumps(after, indent=2) + "\n")
                try:
                    with open(path, encoding="utf-8") as fh:
                        landed = json.load(fh)
                except ValueError:
                    landed = {}
                failed = _mirror_ratchet(cf, a, before, landed, default_settings) \
                    if isinstance(landed, dict) else "%s: not a settings object" % cf.label(a)
                if failed:
                    break
                adir = os.path.join(a, "agents")
                if agents_for[a] and not os.path.isdir(adir):
                    os.mkdir(adir)
                    dirs_made.append(adir)
                for n in agents_for[a]:
                    dst = os.path.join(adir, n)
                    if os.path.lexists(dst):
                        failed = "%s: agent %s appeared during the run" % (cf.label(a), n)
                        break
                    agents_made.append(dst)
                    _write_agent(dst, default_agents[n])
                    # Read back, byte for byte: the run that breaks is the one that
                    # trusts its own write (same rule as the settings ratchet above).
                    with open(dst, "rb") as fh:
                        if fh.read() != default_agents[n]:
                            failed = "%s: agent %s landed different from default" % (
                                cf.label(a), n)
                            break
                if failed:
                    break
        except OSError as exc:
            failed = "write failed: %s" % _snip(str(exc))
        if failed:
            for a in written:
                leftover = os.path.join(a, "settings.json") + ".claude-changes.tmp"
                if os.path.isfile(leftover):
                    os.remove(leftover)
                for rel in MIRROR_SNAPSHOTS:
                    path, keep = os.path.join(a, rel), snaps[(a, rel)]
                    if keep:
                        shutil.copy2(keep, path)
                    elif os.path.isfile(path):
                        os.remove(path)   # one registry file the CLI created, not a tree
            for path in agents_made:       # only files this run created
                if os.path.isfile(path):
                    os.remove(path)
            for d in dirs_made:            # rmdir: removes only an empty dir we made
                with contextlib.suppress(OSError):
                    os.rmdir(d)
            log.append("AUTO-REVERTED from %s (plugin cache dirs the CLI fetched are left, "
                       "unregistered)" % backup_dir)
            return emit("REVERTED mirror-logins: %s, %d login(s) restored"
                        % (failed, len(written)), log, root, 3)

    # Additive into backups only, so a hook that lives only on a backup still
    # leaves a gap. Said on the line instead of a bare OK the parity check denies.
    gaps = cf.parity(default=default, listed=backups)
    tail = "parity ok" if not gaps else "%d parity gap(s) remain: %s" % (len(gaps), gaps[0])
    if notes:
        tail += "; %d plugin(s) left: %s" % (len(notes), notes[0])
    if agent_notes:
        tail += "; %d agent(s) differ: %s" % (len(agent_notes), agent_notes[0])
    if not todo:
        return emit("OK already-applied mirror-logins: no hook, plugin or agent to add, %s"
                    % tail, log, root, 0)
    return emit("OK mirrored %s; %s" % (", ".join(
        "%s +%d hook(s) +%d plugin(s) +%d agent(s)" % (cf.label(a), n, len(en),
                                                       len(agents_for[a]))
        for a, _, _, en, n in todo), tail), log, root, 0)


# ----------------------------------------------------------------- the run

def main(argv):
    global _ROOT
    root = None
    proposal_path = None
    mirror = False
    rest = list(argv)
    while rest:
        arg = rest.pop(0)
        if arg == "--mirror-logins":
            mirror = True
        elif arg == "--root":
            if not rest:
                raise Refusal("--root needs a value")
            root = rest.pop(0)
            # Assigned HERE, not after the loop. A later arg-parse refusal
            # (e.g. --force) used to fall back to repo_root_from_script() and
            # append apply.log to the LIVE repo even when --root aimed the run
            # at a temp tree. A refusal path must never write to a tree the run
            # was not pointed at.
            _ROOT = os.path.abspath(root)
        elif arg.startswith("--"):
            # No --force exists. An unknown flag is refused, never ignored.
            raise Refusal("unknown option %s" % arg)
        elif proposal_path is None:
            proposal_path = arg
        else:
            raise Refusal("unexpected argument %s" % arg)

    if mirror:
        if proposal_path is not None:
            raise Refusal("--mirror-logins takes no proposal")
        root = os.path.abspath(root or repo_root_from_script())
        _ROOT = root
        refuse_outside_a_build(root)
        return mirror_logins(root)
    if proposal_path is None:
        raise Refusal("usage: apply-claude-changes.sh <proposal.json> [--root DIR]")
    root = os.path.abspath(root or repo_root_from_script())
    _ROOT = root
    refuse_outside_a_build(root)
    if not os.path.isdir(os.path.join(root, ".claude")):
        raise Refusal("no .claude/ directory under %s" % root)

    # Held for the rest of the process. Acquired BEFORE the proposal is read so
    # the base content every decision rests on cannot move under us.
    lock = acquire_lock(root)
    assert lock is not None  # keep a reference; releasing early reopens the race

    log = []
    prop = load_proposal(proposal_path)
    slug = prop["slug"]
    log.append("proposal %s: %s" % (slug, prop["reason"]))
    log.append("root: %s" % root)

    check_requires(root, prop, log)

    # ---- stage every edit against an in-memory COPY. Nothing on disk yet.
    # One name per file FIRST: every check below assumes a key it resolves is the
    # key whose content lands, and that is only true when no second spelling of
    # the same file is still in the proposal (round 5).
    refuse_duplicate_spellings(root, prop)
    # Resolved ONCE by inode; every check below reads these, never a string.
    settings_key, template_key = resolve_special_keys(root, prop)
    touches_settings = settings_key is not None
    touches_template = template_key is not None
    # Both-or-neither, enforced in both directions so the repo is never left in
    # the state sync-check calls red.
    if touches_template and not touches_settings:
        raise Refusal("settings-template.json edited without .claude/settings.json")
    instance_mode = is_templateless_instance(root)
    if instance_mode:
        # resolve_special_keys matches by inode, so a template that does not
        # exist yet is invisible to touches_template. Check by name instead: a
        # create_file here would bootstrap a template in a tree whose
        # settings.json kipi update owns, and turn sync-check on against it.
        # Lowercased because macOS is case-insensitive: Settings-Template.json
        # is the same file (the round-1 second-name class).
        for edit in prop["edits"]:
            if os.path.normpath(edit["file"]).lower() in {p.lower() for p in PAIRED_OUTSIDE}:
                raise Refusal("an instance carries no settings-template.json; "
                              "fleet hooks are wired in the kipi-system skeleton")
        if touches_settings:
            # The fleet merge keys an instance script by its path only in the
            # canonical spelling; any other spelling is keyed by basename and is
            # dropped, with a line on the merge's output, when an earlier hook in
            # the same event and matcher runs a script of that name (fleet
            # reviewer, PR #615). It is no longer retired by name alone
            # (ASK-3876). Say so where the operator reads it.
            log.append("instance mode: no settings-template.json and no "
                       "instance-registry.json; the fleet merge keys a hook by its "
                       "path only when written as \"$CLAUDE_PROJECT_DIR/<path>\" "
                       "with <path> outside q-system/ and no source, . or eval in "
                       "the command; it keys anything else, including any script "
                       "under q-system/, by its basename, and names on its output "
                       "any such hook it drops as a duplicate")
    elif touches_settings and not touches_template and not (prop.get("requires") or {}).get("template_pairs"):
        raise Refusal(".claude/settings.json edited without the settings-template.json pair")

    staged = {}
    satisfied = []
    for idx, edit in enumerate(prop["edits"]):
        rel = edit["file"]
        full = scoped_path(root, rel, paired_ok=touches_settings)
        if edit["op"] in REPLACE_OPS + RESCOPE_OPS:
            rule_text_only(root, rel, settings_key, template_key, edit["op"])
        if edit["op"] in REPIN_OPS and rel not in (settings_key, template_key):
            raise Refusal("%s may only target .claude/settings.json or "
                          "settings-template.json, got %s" % (edit["op"], rel))
        if rel in staged:
            current = staged[rel]
        elif os.path.isfile(full):
            with open(full) as fh:
                current = fh.read()
        elif edit["op"] == "create_file":
            current = None
        else:
            raise Refusal("target file does not exist: %s" % rel)
        new, already = apply_edit(current, edit, rel)
        if edit["op"] in RESCOPE_OPS and not already:
            check_rescope(root, rel, current, new)
        staged[rel] = new
        satisfied.append(already)
        log.append("edit %d %s %s: %s (%s)" % (
            idx, edit["op"], rel, "already-applied" if already else "staged", edit["reason"]))

    check_template_pairs(root, prop, staged, template_key, log)

    # ---- idempotency. All satisfied = nothing to do. Mixed = a half-applied
    # tree from some earlier run; refuse rather than guess which half is right.
    if all(satisfied):
        return emit("OK already-applied %s: no changes needed" % slug, log, root, 0)
    if any(satisfied):
        raise Refusal("proposal is partially applied (%d of %d edits already present); refusing"
                      % (sum(satisfied), len(satisfied)))

    # ---- L2 ratchet, computed against a real copy tree on disk.
    tmp = tempfile.mkdtemp(prefix="claude-changes-")
    try:
        copy_root = os.path.join(tmp, "root")
        os.makedirs(copy_root)
        stage_census_copy(root, copy_root)

        # The manifest is a DIRECTORY now, not a file -- one JSON fragment per
        # declaration (#263). Copying only the old single file left the copy
        # tree with an empty manifest census, so every declared test read as
        # "would disappear" and the ratchet refused every proposal.
        manifest_rel = CAPABILITY_FRAGMENT_DIR
        src_manifest = os.path.join(root, manifest_rel)
        if os.path.isdir(src_manifest):
            shutil.copytree(src_manifest, os.path.join(copy_root, manifest_rel))

        # The scoped copy is PROVEN census-equal to the live tree, never assumed
        # (ASK-1118). Taken BEFORE the staged content lands, because after that
        # the two trees are SUPPOSED to differ and the comparison would say
        # nothing. If CENSUS_CLAUDE_INPUTS ever stops carrying something census()
        # reads, that member reads as absent on the copy side, the two censuses
        # disagree here, and the run refuses -- instead of the ratchet counting
        # zero for a category and waving a removal through. This is the check
        # that makes an allowlist safe; deleting it re-opens the hole.
        before_census = census(root)
        if census(copy_root) != before_census:
            raise Refusal(
                "staging copy is not census-equivalent to the live tree: "
                "CENSUS_CLAUDE_INPUTS does not carry everything census() reads")

        for rel, content in staged.items():
            dest = os.path.join(copy_root, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w") as fh:
                fh.write(content)

        after_census = census(copy_root)
        ratchet_check(before_census, after_census)
        log.append("ratchet ok: hooks %d->%d, rules %d->%d, rule-marks %d->%d, deny %d->%d" % (
            len(before_census["hooks"]), len(after_census["hooks"]),
            len(before_census["rules"]), len(after_census["rules"]),
            len(before_census["rule_marks"]), len(after_census["rule_marks"]),
            len(before_census["deny"]), len(after_census["deny"])))

        if settings_key is not None:
            permission_surface_check(root, staged[settings_key])
            log.append("permission surfaces unchanged")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- gates BEFORE. A gate already failing is not a regression; only
    # pass -> fail is. gates run is RED today (384 open spillover items), so a
    # "must be green" rule would make this tool permanently unusable.
    gates_before = run_gates(root)
    log.append("gates before: %s" % _fmt_gates(gates_before))

    # ---- backup, then write.
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup_dir = os.path.join(root, "q-system", "output", "claude-changes", ".backups",
                              "%s-%s" % (slug, stamp))
    os.makedirs(backup_dir, exist_ok=True)
    written = []
    for rel in sorted(staged):
        full = os.path.join(root, rel)
        if os.path.isfile(full):
            dest = os.path.join(backup_dir, rel.replace(os.sep, "__"))
            shutil.copy2(full, dest)
        else:
            with open(os.path.join(backup_dir, rel.replace(os.sep, "__") + ".ABSENT"), "w") as fh:
                fh.write("")
    log.append("backup: %s" % backup_dir)

    # A write failure on the SECOND file used to escape uncaught and leave a
    # PARTIALLY APPLIED config -- worse than a refusal, because everything
    # downstream believes the change landed. Two defences:
    #   per-file: write a sibling temp then os.replace, so a single file is never
    #             observed half-written (replace is atomic within a filesystem).
    #   per-run:  ANY exception restores every target that has a backup, not just
    #             the ones already written, since the in-flight file may be torn.
    # THE WHOLE WRITE->REGISTER SEQUENCE HOLDS THE TRIPWIRE'S BASELINE LOCK
    # (review finding, PR #85 round 3). Writing and registering are two steps, so
    # a PostToolUse `--enforce` firing between them saw this applier's write as
    # unsanctioned drift and reverted it -- while this function went on to print
    # OK. The sanctioned write path silently losing its own change is the same
    # outage class as the round-1 scar below, one race narrower. Measured 3/3
    # losses before this lock, 0/3 after (probe_round4_findings phase 3).
    # Resolved ONCE, before any file lands, from the wiring this run will LEAVE
    # BEHIND rather than the one it started with. See wired_hook_commands.
    wired_commands = wired_hook_commands(
        root, staged[settings_key] if settings_key is not None else None)

    with tripwire_lock(root, log):
        try:
            for rel in sorted(staged):
                full = os.path.join(root, rel)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                # Read BEFORE the replace: os.replace swaps the inode, so the
                # old file's mode is gone the moment it lands (ASK-1118).
                prior_mode = (stat.S_IMODE(os.stat(full).st_mode)
                              if os.path.isfile(full) else None)
                tmp_path = full + ".claude-changes.tmp"
                with open(tmp_path, "w") as fh:
                    fh.write(staged[rel])
                os.replace(tmp_path, full)
                restore_exec_wiring(wired_commands, rel, full, prior_mode, log)
                written.append(rel)
        except (OSError, IOError) as exc:
            for rel in sorted(staged):
                leftover = os.path.join(root, rel) + ".claude-changes.tmp"
                if os.path.isfile(leftover):
                    os.remove(leftover)
            restore(root, backup_dir, sorted(staged))
            log.append("write failed after %d of %d file(s): %s" % (len(written), len(staged), exc))
            log.append("AUTO-REVERTED from %s" % backup_dir)
            return emit("REVERTED %s: write failed on %s, %d file(s) restored, no partial apply"
                        % (slug, _snip(str(exc)), len(staged)), log, root, 3)
        log.append("wrote: %s" % ", ".join(written))

        # ---- L3 gates AFTER, auto-revert on any regression.
        gates_after = run_gates(root)
        log.append("gates after: %s" % _fmt_gates(gates_after))
        bad = gate_regression(gates_before, gates_after)
        if bad:
            restore(root, backup_dir, written)
            log.append("AUTO-REVERTED from %s" % backup_dir)
            return emit("REVERTED %s: gate %r regressed pass->fail, %d file(s) restored"
                        % (slug, bad, len(written)), log, root, 3)

        registered = register_with_tripwire(root, written, log)

    return emit("OK applied %s: %d edit(s), %d file(s), hooks %d->%d, gates held%s"
                % (slug, len(prop["edits"]), len(written),
                   len(before_census["hooks"]), len(after_census["hooks"]), registered),
                log, root, 0)


def _tripwire_module(root):
    """Import the tripwire as a module so the lock has exactly ONE definition.
    A second copy of the flock dance here would drift from the original, and two
    locks that disagree about their file name are no lock at all."""
    path = os.path.join(root, "q-system", ".q-system", "scripts",
                        "claude-integrity-tripwire.py")
    if not os.path.isfile(path):
        return None
    try:
        spec = importlib.util.spec_from_file_location("claude_integrity_tripwire", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod if hasattr(mod, "baseline_lock") else None
    except Exception:
        return None


@contextlib.contextmanager
def tripwire_lock(root, log):
    """Hold the tripwire's baseline lock across this apply's write AND register.

    Without it the two steps are separately serialized and the gap between them
    is the race: a PostToolUse `--enforce` firing there reverts the write this
    applier is about to sanction, and the applier still reports OK.

    The child `--register` process cannot inherit a flock (it is per open file
    description), so it would block forever on a lock its own parent owns. The
    handoff is therefore explicit: set the tripwire's own LOCK_HELD_ENV for the
    duration, restore the prior value after. A tree with no tripwire adopted
    proceeds unserialized rather than refusing to apply.
    """
    mod = _tripwire_module(root)
    if mod is None:
        log.append("tripwire lock unavailable; apply proceeds unserialized")
        yield
        return
    prior = os.environ.get(mod.LOCK_HELD_ENV)
    with mod.baseline_lock(root):
        os.environ[mod.LOCK_HELD_ENV] = "1"
        try:
            yield
        finally:
            if prior is None:
                os.environ.pop(mod.LOCK_HELD_ENV, None)
            else:
                os.environ[mod.LOCK_HELD_ENV] = prior


def register_with_tripwire(root, written, log):
    """Record this apply's .claude/ writes as sanctioned content (ASK-291).

    SCAR, observed live 2026-08-03 15:22Z, one tool call after the tripwire was
    armed: this applier wrote .claude/settings.json, exited OK, and the very next
    PostToolUse hook run saw the arming itself as unsanctioned drift and reverted
    it --

        SECURITY: unsanctioned .claude/ change -- 1 modified ... | reverted 1

    -- leaving the runtime unarmed while settings-template.json (unwatched) kept
    the change, i.e. exactly the split state settings-template-sync-check calls
    red. This applier IS the sanctioned write path; a Layer 2 that reverts it
    turns the one legitimate route into an outage, and an outage on the safe
    route is how a gate gets switched off.

    The tripwire already exposed the fix (`--register PATH...`, its own docstring
    calls it "the sanctioned-apply hook"). Nothing called it. Same defect as
    kipi update's, fixed the same way: whoever writes .claude/ through a reviewed
    path re-records what it wrote.

    Scoped to what THIS run wrote, never a blanket --baseline: a full re-baseline
    would also absorb any unrelated drift sitting in the tree at that moment,
    which is the blinding version of this fix.
    """
    claude_paths = [rel for rel in written
                    if canonical_rel(rel).startswith(".claude" + os.sep)]
    if not claude_paths:
        return ""
    tripwire = os.path.join(root, "q-system", ".q-system", "scripts",
                            "claude-integrity-tripwire.py")
    if not os.path.isfile(tripwire):
        return ""  # tripwire not adopted here; nothing to keep in sync
    try:
        out = subprocess.run(
            # --register is nargs="*", so it MUST come last: any flag placed
            # after it terminates the path list and argparse then rejects the
            # paths as unrecognized positionals. Caught by phase 5 of
            # probe_apply_on_copy.sh, which reported the register as FAILED.
            [sys.executable, tripwire, "--root", root, "--quiet", "--register"]
            + claude_paths,
            capture_output=True, text=True, timeout=60,
            env=dict(os.environ, KIPI_NOTIFY="/usr/bin/true"))
        if out.returncode != 0:
            log.append("tripwire register FAILED rc=%d: %s" % (out.returncode, out.stderr.strip()))
            return ", tripwire register FAILED (next tool call may revert this)"
    except (OSError, subprocess.SubprocessError) as exc:
        log.append("tripwire register error: %s" % exc)
        return ", tripwire register FAILED (next tool call may revert this)"
    log.append("tripwire: registered %d sanctioned path(s)" % len(claude_paths))
    return ", tripwire updated"


def _hook_commands_from_text(text):
    """Every hook command string in a settings.json BODY."""
    try:
        settings = json.loads(text)
    except ValueError:
        return []
    return [entry.split("|", 2)[2] for entry in _hook_entries(settings)]


def wired_hook_commands(root, staged_settings_text=None):
    """The hook commands this run's wiring will end up with.

    STAGED settings win when the proposal edits them (Codex major, PR #270).
    Files are written in sorted order, so a proposal that CREATES a hook and
    wires it in the same transaction writes `.claude/hooks/x.sh` before
    `.claude/settings.json`. Reading the live file at that moment finds the new
    hook UNWIRED and ships it 0644 -- the same silent disarm restore_exec_wiring
    exists to prevent, one step over, and on a brand-new gate rather than an
    existing one.
    """
    if staged_settings_text is not None:
        return _hook_commands_from_text(staged_settings_text)
    p = os.path.join(root, ".claude", "settings.json")
    if not os.path.isfile(p):
        return []
    try:
        with open(p) as fh:
            return _hook_commands_from_text(fh.read())
    except OSError:
        return []


_PATH_TAIL = re.compile(r"[A-Za-z0-9_.\-/]")


def _names_path(command, path):
    """True when `command` runs exactly `path`, not a longer path starting with it."""
    start = 0
    while True:
        i = command.find(path, start)
        if i < 0:
            return False
        end = i + len(path)
        if end >= len(command) or not _PATH_TAIL.match(command[end]):
            return True
        start = i + 1


def _is_wired_hook_script(wired_commands, full):
    """True when `full` is the script a wired hook command actually runs.

    Substring match against the path as written and with $HOME collapsed,
    because a hook is wired as a literal path. This only ever recognises a file
    the tree ALREADY runs as a hook, and this tool cannot add one (settings.json
    needs the settings-template pair, which does not exist outside a repo), so
    the reachable set is exactly the hooks wired today.
    """
    home = os.path.expanduser("~")
    spellings = {full, os.path.realpath(full)}
    for spelling in list(spellings):
        if spelling.startswith(home + os.sep):
            spellings.add("~" + spelling[len(home):])
            spellings.add("$HOME" + spelling[len(home):])
    # Bounded, not a bare `in` (Codex minor, PR #274). A hook wired as
    # `.../a-gate.sh.disabled` CONTAINS `.../a-gate.sh`, so an unbounded
    # substring match would call the shorter path wired and grant it +x on the
    # strength of a command that never runs it. The character after the match
    # has to end the token: a path continues through [A-Za-z0-9_.-] and through
    # a separator, so anything else (space, quote, end of string) is the end of
    # the executed path.
    return any(_names_path(command, s) for command in wired_commands
               for s in spellings)


def restore_exec_wiring(wired_commands, rel, full, prior_mode, log):
    """Put back the mode os.replace dropped, and never leave a wired hook
    non-executable.

    SCAR (ASK-1118, 2026-08-29). This tool wrote
    ~/.claude/hooks/destructive-op-deny.sh through the atomic temp-then-replace
    path above. The temp file is created at the default 0644, so the replace
    landed a file that had LOST its execute bit -- and a hook is wired in
    settings.json as a BARE PATH, so a non-executable script simply does not
    run. The one gate an agent must never be able to disarm was off, on the
    whole machine, and nothing said so: no hook error, no audit line, no gate
    went red. It was found by a canary file that got deleted AFTER the content
    fix was already correct in the file.

    Mode is wiring, not metadata. Two rules, in order:
      1. restore whatever mode the file carried before this run touched it;
      2. if the tree's settings.json wires this exact path as a hook, it ends
         the run executable whatever rule 1 restored.
    Rule 2 is scoped to files the tree already runs, so it grants nothing new,
    and the execute bit is only added where the matching read bit is set.
    """
    if prior_mode is not None:
        os.chmod(full, prior_mode)
    if not _is_wired_hook_script(wired_commands, full):
        return
    mode = stat.S_IMODE(os.stat(full).st_mode)
    wanted = mode | stat.S_IXUSR
    for read_bit, exec_bit in ((stat.S_IRGRP, stat.S_IXGRP),
                               (stat.S_IROTH, stat.S_IXOTH)):
        if mode & read_bit:
            wanted |= exec_bit
    if wanted != mode:
        os.chmod(full, wanted)
        log.append("restored the execute bit on wired hook %s" % rel)


def restore(root, backup_dir, written):
    for rel in written:
        src = os.path.join(backup_dir, rel.replace(os.sep, "__"))
        full = os.path.join(root, rel)
        if os.path.isfile(src):
            shutil.copy2(src, full)
        elif os.path.isfile(src + ".ABSENT") and os.path.isfile(full):
            os.remove(full)


def _fmt_gates(g):
    return ", ".join("%s=%s" % (k, {True: "pass", False: "FAIL", None: "n/a"}[v])
                     for k, v in sorted(g.items()))


def emit(line, log, root, code):
    """One line to stdout. Everything else to the log file."""
    log_path = os.path.join(root, "q-system", "output", "claude-changes", "apply.log")
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a") as fh:
            fh.write("=== %s\n" % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            for entry in log:
                fh.write("  %s\n" % entry)
            fh.write("  RESULT: %s\n" % line)
    except OSError:
        log_path = "(log unavailable)"
    print("%s (log: %s)" % (line, log_path))
    return code


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Refusal as exc:
        sys.exit(emit("REFUSED: %s" % exc, ["refusal: %s" % exc],
                      _ROOT or repo_root_from_script(), 2))

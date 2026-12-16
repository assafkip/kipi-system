#!/usr/bin/env python3
"""enforced-claim-lint: make (ENFORCED) a claim a machine substantiates (ASK-965).

Pairs with the enforcement-disposition convention in `.claude/rules/*.md`.

THE PROBLEM, MEASURED 2026-08-21 (not reasoned about):
38 rule files in this repo, 29 of them carrying 35 ENFORCED markers across 32
headings. Exactly 2 had a test pinning the claim itself. So the word was a string
an author typed, and `prompt-only-enforcement-guard.py` -- which IS wired and DOES
fire -- matches enforcement VOCABULARY, not existence: the sentence "enforced by
the `totally-imaginary-lint.py` hook, a PostToolUse validator" exits 0 there, and
a bare `# Foo (ENFORCED)` heading never trips it at all.

The scar this re-proves is already written into `wiring-check.py` lines 20-33:
"A claim stronger than the code behind it is worse than no claim, because people
trust the claim and stop checking."

THE VOCABULARY (three values, one meaning each):
  ENFORCED  an executable that EXISTS at a resolved path, is REFERENCED in the
            config the entry names, is not neutered there, has a non-zero exit
            path, and has a named test file pinning the claim
  DETECTED  wired and runs, surfaces only (exit 0 / `|| true`), never blocks
  ADVISORY  no executable, and the file says so out loud

PER-CLAUSE POSTURE (`event`, optional, ASK-3872): an ENFORCED or DETECTED entry
may name the hook event (or lefthook stage) whose invocation carries its clause.
Wiring, neutering and blocking are then judged on that event's commands alone,
so one script that denies under PreToolUse and only reports at SessionStart can
carry ENFORCED on one clause and DETECTED on another. Without the key every
invocation counts, as before. See NON_BLOCKING_EVENTS.

WHY THE DISPOSITION IS A BODY BLOCK AND NOT FRONTMATTER OR THE HEADING:
Both alternatives are mechanically REFUSED by the sanctioned write path, which is
the only way an agent may edit `.claude/`:
  - frontmatter: `apply_claude_changes.py::_guard_frontmatter` (line 562) refuses
    ANY frontmatter change by ANY op, including additive ones.
  - the heading marker: `_rule_marks` (line 682) censuses both total marker
    occurrences and how many HEADING lines carry one, as ratchet members that may
    only GROW. Its own docstring names this case: "Demoting a rule to advisory is
    enforcement-weakening whether or not the prose is honest."
A fenced block in the body is additive, so `insert_after`/`append` reach it, and
it is the shape four rules in this repo already use honestly (`coding-audhd.md`,
`token-discipline.md`, `automated-filer-marking.md`, `design-auto-invoke.md`).

WHY JSON AND NOT `key: value` LINES (codex-adversarial finding-2, blocker):
The first draft used a flat mapping, which has no record delimiter. Two entries
would repeat `clause:`/`status:` keys with undefined parser behaviour. A JSON
array has one obvious answer for "where does entry 2 begin".

EXIT CONTRACT:
  hook mode (default) : 2 = block, 0 = pass. stderr is fed back to Claude.
  --all               : 1 = violations found, 0 = clean. For lefthook/CI, where
                        2 carries no special meaning and 1 is the ordinary fail.
Anything unexpected still exits 0 in hook mode: a lint that crashes must not wedge
every rule-file write in the fleet.

STATED RESIDUE, because this file does not get to make a claim stronger than its
code (that is the whole point of it):
  - It proves a named script exists, is referenced in a named config unneutered,
    has a non-zero exit path, and that a named test FILE exists. It does NOT prove
    that script enforces THIS clause, nor that the named test actually goes red.
    A rule can name a real, wired, blocking, tested script that gates something
    else entirely and pass here.
  - `exec` VALUES CANNOT BE SWAPPED through the sanctioned path once written, and
    this is the residue most likely to bite whoever maintains a disposition next.

    `_rule_marks` in apply_claude_changes.py ratchets each DISTINCT `.py`/`.sh`
    token a rule contains, once per exact spelling and file-wide -- not per field
    and not per occurrence -- and `ratchet_check` refuses any mark that
    disappears. So editing an entry from `exec: old-lint.py` to
    `exec: new-lint.py` is REFUSED WHEN that was the file's only occurrence of the
    old spelling: the mark vanishes, and the ratchet cannot tell a legitimate
    replacement from someone quietly cutting a reader's route to the enforcer.

    Read that as narrowly as it is written (codex review of 279f7f5f). If the old
    token still appears ANYWHERE else in the rule -- prose, a table, another entry
    -- the swap is fine, because the mark survives. And a full path yields only a
    full-path mark; the bare basename is a separate mark ONLY if it independently
    appears somewhere too. That asymmetry is why the token-discipline correction
    below had to name the full test PATH and not just the filename.

    THE WORKING FORM, used in this repo on 2026-08-21 when token-discipline.md's
    two false ENFORCED entries had to become honest ADVISORY ones: keep every
    retired reference NAMED in the entry, in `superseded_by`.

        "superseded_by": "was ENFORCED naming q-system/.q-system/token-guard.py,
                          which does not implement this clause"

    Preserve every EXACT SPELLING that would otherwise disappear -- the full path
    if that is what the entry carried, the bare name if that is -- and it is
    better documentation than a silent swap, because it records what was claimed
    and why it stopped being true.

    `superseded_by` alone does NOT satisfy the whole ratchet, only its exec-mark
    half. Marker counts and substantive-LINE counts are separate members, so a
    replacement that is shorter than the text it replaces is still refused however
    carefully its references are preserved. Landing the token-discipline
    correction took three refusals for three different reasons -- dropped rule
    lines, then a dropped exec mark, then a dropped test-PATH mark -- and each was
    the tool working: a path that made this edit easy would make gutting a rule
    easy.

    An earlier draft of the PRD promised entries could be "reworded freely". That
    was false, it was corrected in the PRD's Risks section, and this comment is
    where a maintainer will actually find it.

prompt-only-enforcement-skip: THIS FILE IS THE DETERMINISTIC BLOCKER, so the
guard that looks for one is reading its own reflection. It fired here (2026-08-21)
on the operator-facing violation messages -- strings like "nothing ties the
receipt to the enforcer it claims to pin" -- which are enforcement vocabulary
sitting next to no nearby executable NOUN, because the executable is the file
they live in. That is the same VOCABULARY-vs-EXISTENCE gap this lint exists to
close and which the module docstring above documents: the guard matched words,
not the thing. Marker used rather than reworded, because contorting a gate's own
error text to satisfy a string search would make the messages worse for the human
who has to act on them.
"""
import ast
import json
import os
import re
import shlex
import sys
from pathlib import Path

# The three legal statuses. A value outside this set is a schema violation, never
# a silently-ignored entry: an unknown status is how a typo becomes a free pass.
VALID_STATUS = ("ENFORCED", "DETECTED", "ADVISORY")

# Keys the schema knows. Unknown keys are REFUSED rather than ignored, for the
# same reason apply_claude_changes refuses unknown proposal keys: a tolerated
# key is where a future `skip: true` arrives wearing a permitted name.
KNOWN_KEYS = {"clause", "status", "exec", "config", "test", "directives",
              "note", "marker_removal_ref", "superseded_by", "event"}
REQUIRED_KEYS = {"clause", "status"}

# Hook events whose exit status refuses nothing: Claude Code shows the hook's stderr
# to the user (or ignores it) and carries on. An entry that names one of these as
# its `event` is therefore report-only by construction.
#
# Why `event` exists (ASK-3872, sp-0319b513): posture used to be judged per
# EXECUTABLE. [client] case-gate.py denies under PreToolUse (Gates 1 and 3) and
# only reports in its SessionStart banner (Gate 2), so the Gate 2 clause could not
# say DETECTED and was written ADVISORY with a note explaining the lint. Naming
# the event lets each clause state the invocation that carries it.
#
# An event NOT listed here is treated as able to block, which is the old judgment.
# Omission fails BOTH ways, not only toward a visible red: it keeps an honest
# DETECTED red (C10), and it also lets an ENFORCED claim on that event pass (C8).
# PostCompact was missing, so ENFORCED on it passed (PR #619 last review round);
# a three-name set from memory also missed SubagentStart, InstructionsLoaded and
# StopFailure (codex, PR #623 round 1). So the set is now COPIED from the table
# "Exit code 2 behavior per event" at code.claude.com/docs/en/hooks (read
# 2026-11-07): every row whose "Can block?" is no. Re-copy it when Claude Code adds
# a hook event; do not add one name at a time.
#
# Listing an event that CAN block would let an understated gate pass. PreCompact
# is NOT here: its exit 2 blocks compaction. PermissionRequest is NOT here either,
# although its exit 2 is not honored: its JSON `decision.behavior: "deny"` refuses
# the permission (codex, PR #623 round 2). Every other "no" row has no decision
# control at all per the same page. This lint reads wiring and exit paths, not a
# hook's JSON, so an exit-code-only PermissionRequest hook that claims ENFORCED
# still passes. That is the pre-#619 default for every event, and it never refuses
# an honest JSON-deny gate.
#
# TWO "no" ROWS ARE LEFT OUT ON PURPOSE: PostToolUse and PostToolUseFailure. The
# table says they cannot block because the tool already ran, but their exit 2 feeds
# stderr back to Claude, and the fleet's ENFORCED contract counts exactly that as
# a block (skill-hook-pairing.md: "exit 2 = block (stderr fed to Claude)"). Every
# PostToolUse lint in the fleet rests on it. Reclassifying them is a fleet decision,
# not a table copy.
NON_BLOCKING_EVENTS = frozenset({
    "StopFailure", "PermissionDenied", "Notification",
    "SubagentStart", "SessionStart", "Setup", "SessionEnd", "CwdChanged",
    "DirectoryAdded", "FileChanged", "PostCompact", "PostModelSwitch",
    "InstructionsLoaded", "MessageDisplay",
})
# Every event the same table says CAN block, plus PermissionRequest (JSON deny),
# kept so a test can prove the sets partition the table.
BLOCKING_EVENTS = frozenset({
    "PreToolUse", "PermissionRequest", "UserPromptSubmit", "UserPromptExpansion", "Stop", "SubagentStop",
    "TeammateIdle", "TaskCreated", "TaskCompleted", "ConfigChange", "PostToolBatch",
    "PreCompact", "PreModelSwitch", "Elicitation", "ElicitationResult",
    "WorktreeCreate", "WorktreeRemove",
})

# The block is introduced by an HTML comment so the fence itself stays ordinary
# ```json -- markdown renderers, and the rules' own readers, treat it as a normal
# code block rather than a custom dialect nothing else can parse.
BLOCK_MARKER = "<!-- enforcement -->"
# A fence opener: 3+ backticks or 3+ tildes, optionally indented up to 3, with an
# optional info string. Tracked with its own character and length because a fence
# is closed only by the SAME character at the SAME length or longer -- which is
# exactly how a ````-fenced markdown example can contain ```json without ending.
_FENCE_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})[ \t]*([^`~\s]*)")

# DELIBERATELY IDENTICAL to `_HEADING` in apply_claude_changes.py line 182
# (`[ ]{0,3}#{1,6}[ \t]`). That script's census decides which markers sit on
# headings; this lint decides which headings need a disposition. Two readers of
# the same thing are two readers free to drift -- the defect class that script
# hit in rounds 2 and 3 -- and the drift here is silent and exploitable: an
# earlier version anchored at column 0, so `   # Foo (ENFORCED)` (legal markdown,
# and a heading to the census) was invisible to coverage and kept a bare claim.
# Found by codex standard review of 461bd3ac. If that regex changes, change this
# one in the same commit; test_heading_matches_producer_regex fails otherwise.
_HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,6})[ \t]+(.*)$")
MARKER = "(ENFORCED"

# W8, ASK-3859 (case-055 RCA root cause #10): the investigation rules marked
# their gates "(NON-NEGOTIABLE)", "(MANDATORY)" and "BLOCKING", never
# "(ENFORCED)", so this lint never asked those gates for an executable and none
# existed. A heading carrying a synonym is a claim and needs a disposition.
#
# The synonyms are NOT the ratcheted marker. apply_claude_changes._rule_marks
# counts "(ENFORCED" only and must keep doing so, so a synonym stays removable by
# the sanctioned write path. That is also why C11 (ADVISORY needs a removal
# ticket) applies to MARKER alone: its whole reason is that the marker cannot be
# removed, and a synonym can.
#
# BLOCKING is upper case and a whole word, with a hyphen counted as part of the
# word. A negation right before it (NON, NOT, NEVER, any case, joined by a space
# or a hyphen) says the opposite and is not a claim (reviewer minor, PR #616).
SYNONYM_MARKERS = ("(NON-NEGOTIABLE", "(MANDATORY")
_BLOCKING_RE = re.compile(r"(?<![\w-])BLOCKING(?![\w-])")
_NEGATED_RE = re.compile(r"\b(?:non|not|never)[ -]$", re.I)
_PAREN_MARKERS = (MARKER,) + SYNONYM_MARKERS


def carries_claim(line):
    """True when a heading line carries MARKER or one of its synonyms."""
    if any(m in line for m in _PAREN_MARKERS):
        return True
    return any(not _NEGATED_RE.search(line[:m.start()])
               for m in _BLOCKING_RE.finditer(line))



# THE CONDITION REGISTRY: the single machine-readable list of what this lint can
# refuse, and the authority the mutation matrix derives its cases from.
#
# It exists because scraping `Violation(N, ...)` out of the source with a regex is
# NOT a derivation (codex-adversarial review of 1bbfe1c2, blocker): a condition
# passed as a variable, by keyword, through a helper, or via an alias is invisible
# to the scrape, so a new refusal could ship with no fixture and the matrix would
# stay green. Comments and dead code containing the same text invent conditions
# that do not exist. Both directions are wrong.
#
# Violation() VALIDATES against this table, so an unregistered code raises where it
# is constructed rather than sliding into stderr.
CONDITIONS = {
    0: "structural: the baseline or the file itself could not be trusted",
    1: "an ENFORCED-marked (or synonym-marked) heading has no disposition entry",
    2: "clause keys collide, or normalize to empty",
    3: "a disposition entry matches no marked heading",
    4: "the enforcement block violates the schema",
    5: "the named executable is missing, not a path, or wrongly named",
    6: "the executable is not invoked by the config the entry names",
    7: "ENFORCED, but the wired command swallows the failure",
    8: "ENFORCED, but the executable has no non-zero exit path",
    9: "ENFORCED, but the named test receipt is missing or unrelated",
    10: "DETECTED, but the executable can actually block",
    11: "ADVISORY under a live marker without an open removal ticket",
    12: "the declared directive count does not match the section",
}

class Violation:
    """One blocking finding. Carries the condition number so the mutation matrix
    can assert on a stable id rather than on message wording, which drifts."""

    def __init__(self, condition, path, detail, clause=None):
        if condition not in CONDITIONS:
            raise ValueError(
                "condition %r is not in CONDITIONS. Register it: the mutation "
                "matrix derives its cases from that table, so an unregistered "
                "refusal would ship with no fixture." % (condition,))
        self.condition = condition
        self.path = path
        self.detail = detail
        # The heading text this violation is about, when there is one. --all uses
        # it to build a stable baseline key; without it the baseline would have to
        # key on the message string, which drifts on every reword.
        self.clause = clause

    def __str__(self):
        return "[C%d] %s: %s" % (self.condition, self.path, self.detail)


def scan_blocks(text):
    """Return (marker_count, [block_body, ...]), counting only REAL markers.

    A line scanner rather than a regex, because a regex is not markdown-aware and
    that gap was exploitable (codex-adversarial review of 461bd3ac, major): a rule
    can wrap a marker plus a ```json block inside a LARGER ````-fenced example --
    documentation showing what a disposition looks like -- and the inert example
    would satisfy a live ENFORCED heading sitting outside the fence. A fence is
    closed only by the same character at the same length or longer, so tracking
    the open fence is what tells a real block from a quoted one.

    Markers found at fence depth > 0 are IGNORED entirely rather than counted as
    malformed: text inside an example fence is prose about the convention, not a
    claim under it. Only markers at depth 0 are the file's own disposition.
    """
    lines = text.splitlines()
    markers = 0
    blocks = []
    open_fence = None  # (char, length)
    i = 0
    while i < len(lines):
        line = lines[i]
        m = _FENCE_RE.match(line)
        if m:
            char, length = m.group(1)[0], len(m.group(1))
            if open_fence is None:
                open_fence = (char, length)
            elif char == open_fence[0] and length >= open_fence[1]:
                open_fence = None
            i += 1
            continue
        if open_fence is None and line.strip() == BLOCK_MARKER:
            markers += 1
            body, i = _read_fenced_json(lines, i + 1)
            if body is not None:
                blocks.append(body)
            continue
        i += 1
    return markers, blocks


def _read_fenced_json(lines, i):
    """Read a ```json fence starting at or after `i`. Returns (body|None, next_i).

    Only a bare `json` info string on a 3-backtick fence counts, and only after
    blank lines. Anything else means the marker has no parseable fence, which
    parse_block reports rather than passing over in silence.
    """
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines):
        return None, i
    m = _FENCE_RE.match(lines[i])
    if not m or m.group(1) != "```" or m.group(2) != "json":
        return None, i
    i += 1
    body = []
    while i < len(lines):
        closer = _FENCE_RE.match(lines[i])
        if closer and closer.group(1)[0] == "`" and len(closer.group(1)) >= 3:
            return "\n".join(body), i + 1
        body.append(lines[i])
        i += 1
    return None, i  # unterminated fence: no parseable block


def _no_duplicate_keys(pairs):
    """json.loads hook: a repeated key inside one entry is a refusal, not a merge.

    Python's default keeps the LAST value silently, so
    `{"status": "ADVISORY", "status": "ENFORCED"}` parses clean and presents one
    disposition to the machine and a different one to anyone reading the file.
    A disposition whose meaning depends on which reader you are is exactly the
    ambiguity this lint exists to remove (codex standard review of 461bd3ac).
    """
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("duplicate key %r in enforcement entry" % key)
        seen[key] = value
    return seen


def clause_key(text):
    """Normalize a heading or a `clause` value to a comparable key.

    Defined exactly, because "normalising case and punctuation" was not
    implementable as written (codex-adversarial finding-7).

      1. Drop a trailing parenthetical ONLY IF IT OPENS WITH THE MARKER or a
         parenthesised synonym, (NON-NEGOTIABLE or (MANDATORY (W8). Two
         narrower rules were tried and both alias distinct claims:
           - dropping EVERY parenthetical made `# Delete (local)` and
             `# Delete (prod)` both "delete", so one entry covered both headings
             (codex-adversarial review of 461bd3ac);
           - dropping any TRAILING parenthetical has the same effect on those two
             headings, because there the trailing parenthetical IS the claim.
         A trailing parenthetical is ambiguous on its own; carrying the marker is
         what identifies it as the marker. Everything else is claim identity and
         is kept.
      2. lowercase.
      3. Keep only [a-z0-9 ]; everything else becomes a space. Non-ASCII headings
         therefore collapse toward the empty string, which is why the empty key is
         a REFUSAL rather than a value (see check_clause_keys) -- otherwise a
         punctuation-only clause would cover every non-ASCII heading in the file.
      4. Collapse whitespace, strip.

    Collisions are reported, never silently merged. This function only computes;
    check_clause_keys is the one place that judges.
    """
    text = (text or "").strip()
    tail = re.search(r"\s*\(([^)]*)\)\s*$", text)
    # MARKER, not the bare word. Testing for the substring "ENFORCED" stripped
    # the parenthetical off "Cleanup Rule (UNENFORCED)" too, so it collided with
    # "Cleanup Rule (ENFORCED)" -- while marked_headings, which tests `MARKER in
    # line`, correctly does NOT treat "(UNENFORCED)" as a marker. Two functions in
    # one file disagreeing about what the marker is, is the same drift class as
    # two files disagreeing about what a heading is (codex standard review of
    # 6fdca4bf). One definition, used by both.
    if tail and ("(" + tail.group(1)).startswith(_PAREN_MARKERS):
        text = text[:tail.start()]
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def check_clause_keys(entries, text, path):
    """C2 and C3: keys must be unique, non-empty, and must land on a real heading.

    Three distinct failures, all of which used to pass silently:

      C2 duplicate keys  two entries normalizing to one key means the second
                         silently shadows the first and one heading's disposition
                         is unreadable.
      C2 empty key       a clause of "..." normalizes to "" and would match every
                         heading that also normalizes to "" -- coverage by
                         accident, which is worse than no coverage.
      C3 orphan entry    a clause matching NO heading in the file is a disposition
                         for something that no longer exists. It is not harmless:
                         it reads as coverage to anyone auditing the file, and it
                         is the residue left behind when a heading is reworded.
    """
    violations = []
    headings = marked_headings(text)

    # HEADING collisions, not just entry collisions. Deduplicating headings into a
    # set hid the mirror-image of the bug this function exists to catch: two
    # distinct marked headings normalizing to one key (`Delete-local` and
    # `Delete local`) meant ONE entry covered BOTH, and coverage returned clean --
    # the same accidental coverage, arriving from the heading side (codex standard
    # review of 6fdca4bf). Checked before entries, because while two headings share
    # a key no entry can unambiguously cover either.
    heading_seen = {}
    for raw, key in headings:
        if key in heading_seen:
            violations.append(Violation(
                2, path,
                "headings %r and %r both normalize to clause key %r, so one "
                "disposition would cover both. Reword one heading."
                % (heading_seen[key], raw, key)))
        else:
            heading_seen[key] = raw

    heading_keys = set(heading_seen)
    seen = {}
    for idx, entry in enumerate(entries):
        key = clause_key(entry["clause"])
        if not key:
            violations.append(Violation(
                2, path,
                "entry %d clause %r normalizes to an empty key; it would match "
                "any heading that also normalizes to empty, which is coverage by "
                "accident" % (idx, entry["clause"])))
            continue
        if key in seen:
            violations.append(Violation(
                2, path,
                "entries %d and %d both normalize to clause key %r (%r vs %r); "
                "one silently shadows the other"
                % (seen[key], idx, key, entries[seen[key]]["clause"], entry["clause"])))
            continue
        seen[key] = idx
        if key not in heading_keys:
            violations.append(Violation(
                3, path,
                "entry %d clause %r matches no ENFORCED-marked heading (or "
                "synonym-marked one) in this "
                "file. Either the heading was reworded and this disposition is "
                "stale, or the clause is misspelled." % (idx, entry["clause"])))
    return violations


def parse_block(text, path):
    """Extract the enforcement entries from a rule's body.

    Returns (entries, violations). `entries` is a list of dicts; a file with no
    block at all yields ([], []) -- absence is not a schema error, it is a
    coverage question answered by check_coverage.

    This is THE single parser. One reader, so a second one cannot drift from it
    (the defect class apply_claude_changes hit twice, rounds 2 and 3).
    """
    markers, matches = scan_blocks(text)
    # Count MARKERS, not well-formed blocks. Matching only well-formed fences let
    # a file carry one valid covering block plus a second MALFORMED one and pass
    # on the valid half, defeating both the malformed-block refusal and the
    # one-block invariant at once (codex standard review of 461bd3ac, major).
    if markers == 0:
        return [], []
    if markers > 1:
        return [], [Violation(4, path,
                              "%d enforcement markers in one file; exactly one is "
                              "allowed so there is one source of truth" % markers)]
    if not matches:
        return [], [Violation(
            4, path,
            "an enforcement marker is present but no parseable json fence "
            "follows it. The marker must be followed immediately by a fenced "
            "json block containing a JSON array.")]
    try:
        data = json.loads(matches[0], object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        return [], [Violation(4, path, "enforcement block is not valid JSON: %s" % exc)]
    if not isinstance(data, list):
        return [], [Violation(4, path,
                              "enforcement block must be a JSON array of entries, got %s"
                              % type(data).__name__)]

    violations = []
    entries = []
    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            violations.append(Violation(4, path, "entry %d is not an object" % idx))
            continue
        unknown = set(entry) - KNOWN_KEYS
        if unknown:
            violations.append(Violation(
                4, path, "entry %d has unknown key(s): %s (known: %s)"
                % (idx, ", ".join(sorted(unknown)), ", ".join(sorted(KNOWN_KEYS)))))
            continue
        missing = REQUIRED_KEYS - set(entry)
        if missing:
            violations.append(Violation(
                4, path, "entry %d is missing required key(s): %s"
                % (idx, ", ".join(sorted(missing)))))
            continue
        if entry["status"] not in VALID_STATUS:
            violations.append(Violation(
                4, path, "entry %d has status %r; must be one of %s"
                % (idx, entry["status"], ", ".join(VALID_STATUS))))
            continue
        if not isinstance(entry["clause"], str) or not entry["clause"].strip():
            violations.append(Violation(
                4, path, "entry %d clause must be a non-empty string" % idx))
            continue
        # Type-check the OPTIONAL fields here too. Downstream checks do path
        # arithmetic on `exec` and `config`; an int or a list reached `"/" not in
        # exec_rel` and raised TypeError, turning a schema violation into a
        # traceback that could break both hook and --all mode (codex standard
        # review of 9ea17813). A validator that crashes on bad input is not a
        # validator.
        bad_type = False
        for key in ("exec", "config", "test", "note", "marker_removal_ref",
                    "superseded_by", "event"):
            if key in entry and not isinstance(entry[key], str):
                violations.append(Violation(
                    4, path, "entry %d %s must be a string, got %s"
                    % (idx, key, type(entry[key]).__name__)))
                bad_type = True
        # `not isinstance(x, bool)` first: in Python a bool IS an int, so
        # `"directives": true` passed the type check and then compared equal to an
        # actual count of 1 (codex-adversarial review of 08f8aab0, minor). A
        # declaration that is accidentally correct for one value is a worse failure
        # than a rejected one.
        if "directives" in entry and (isinstance(entry["directives"], bool)
                                      or not isinstance(entry["directives"], int)):
            violations.append(Violation(
                4, path, "entry %d directives must be an integer, got %s"
                % (idx, type(entry["directives"]).__name__)))
            bad_type = True
        if bad_type:
            continue
        entries.append(entry)
    return entries, violations


def marked_headings(text):
    """Every heading line carrying the ENFORCED marker or a synonym of it
    (carries_claim), as (raw_text, key).

    Headings only, deliberately. `_rule_marks` counts marker occurrences ANYWHERE
    and separately counts marker-carrying HEADINGS, because a marker parked in
    prose is a different (weaker) claim than one on the heading that declares the
    rule. This lint takes coverage from the headings for the same reason.
    """
    out = []
    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m and carries_claim(line):
            out.append((m.group(2).strip(), clause_key(m.group(2))))
    return out


def resolve_root(path):
    """Repo root that this RULE's exec/config values are relative to, or None.

    Derived from the RULE PATH, not from the environment. CLAUDE_PROJECT_DIR was
    preferred blindly before, so editing `/other-project/.claude/rules/foo.md`
    from this project validated that rule's claims against THIS project's scripts
    and configs and returned clean (codex-adversarial review of 9ea17813). A claim
    has to be substantiated inside the tree that makes it.

    Returns None when no rules tree can be found above the file, and callers turn
    that into a violation. The old `here.parent` fallback invented a root and then
    reported whatever that arbitrary directory happened to contain.
    """
    here = Path(path).resolve()
    for parent in here.parents:
        if (parent / ".claude" / "rules").is_dir():
            return parent
    return None


def contained(root, rel):
    """Resolve `rel` under `root` and return it only if it stays inside.

    Absolute values, `..` components and symlinks out of the tree are all
    rejected: without this an entry could substantiate an ENFORCED claim with
    files outside the repository entirely (both reviews of 9ea17813). pathlib
    silently DISCARDS root when the right-hand side is absolute, which is what
    makes the naive join dangerous rather than merely wrong.
    """
    if os.path.isabs(rel):
        return None
    try:
        target = (root / rel).resolve()
        target.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return target


_PROJECT_VAR = re.compile(r"^\$\{?CLAUDE_PROJECT_DIR\}?/")
_PLUGIN_VAR = re.compile(r"^\$\{?CLAUDE_PLUGIN_ROOT\}?/")
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Splitting on shell operators so each segment has ONE program in position 0.
_SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
# A program that RUNS its script argument. Anything else (test, echo, cat, [)
# merely mentions the path, and mentioning is what this whole check refuses.
INTERPRETERS = frozenset({"python", "python2", "python3", "bash", "sh", "zsh",
                          "node", "ruby", "perl", "uv", "uvx"})
_SHELL_KEYWORDS = frozenset({"if", "then", "else", "elif", "do", "!", "{"})

# The only files whose `hooks` object actually wires anything in this fleet.
# Without this allowlist ANY in-repo JSON carrying a hooks-shaped object -- a
# fabricated docs/fake-hooks.json, a copied template -- satisfied the check while
# never running (codex review of 386bfedd, blocker).
_PLUGIN_HOOKS_RE = re.compile(r"^plugins/[^/]+/hooks/hooks\.json$")
_SETTINGS_CONFIGS = (".claude/settings.json", "settings-template.json")
# Git hooks. THIS REPO ENFORCES THROUGH THREE MECHANISMS, NOT ONE, and an earlier
# version of this allowlist knew only the first (sp-3dc0b094, measured on the real
# tree): hook configs, lefthook git hooks, and validators invoked by `kipi check`.
# linear-first.md blocks commits via lefthook's commit-msg stage and is genuinely
# ENFORCED; without lefthook here it would have been forced to declare ADVISORY.
# A gate red on rules that are honestly enforced is the unsatisfiable-population
# failure automated-filer-marking.md warns about -- it gets switched off, and a
# switched-off gate protects nothing.
_LEFTHOOK_CONFIGS = ("lefthook.yml", "lefthook.yaml", ".lefthook.yml")
# Git stages whose non-zero exit actually STOPS the operation. post-commit,
# post-merge and friends run after the fact and cannot refuse anything, so an
# invocation there substantiates nothing.
LEFTHOOK_BLOCKING_STAGES = frozenset({
    "pre-commit", "commit-msg", "prepare-commit-msg", "pre-push",
    "pre-rebase", "pre-merge-commit", "pre-applypatch",
})


def is_wiring_config(config_rel):
    """Is this path a file that actually wires an enforcement point?

    `.claude/settings.json` is what Claude Code loads. `settings-template.json` is
    the fleet ship path -- the skeleton updater rebuilds every instance's
    settings.json from it, and `skill-hook-pairing.md` requires a hook in BOTH, so
    a rule may honestly name either. Plugin `hooks/hooks.json` files are loaded per
    plugin. `lefthook.yml` wires git hooks, which is how the commit-time gates in
    this repo actually block.

    STILL NOT COMPLETE, and saying so is the point of this file: a validator
    invoked by `kipi check` (validate-separation.py, and the model-allocation rule
    that depends on it) is a real enforcement path with no config to name here. A
    rule enforced that way cannot yet declare ENFORCED honestly and must use
    DETECTED with a note. That is a known gap, not a claim of coverage.
    """
    return (config_rel in _SETTINGS_CONFIGS
            or config_rel in _LEFTHOOK_CONFIGS
            or bool(_PLUGIN_HOOKS_RE.match(config_rel)))


def _lefthook_commands(config_path, only_stage=None):
    """Every `run:` command in a lefthook config, including block scalars.

    `only_stage` is an entry's `event` for a lefthook config: the stage is the
    lefthook spelling of an event, so the same per-clause narrowing applies.

    ONLY BLOCKING STAGES COUNT. A `run:` under `post-commit` cannot prevent the
    commit that already happened, and an earlier version counted every `run:` line
    in the file regardless of which top-level stage owned it (codex-adversarial
    review of 536ab18f, blocker). A rule could then substantiate ENFORCED with an
    invocation that structurally cannot block.

    A deliberately small YAML reader rather than a dependency: this needs two keys,
    and adding a package to a hook that runs on every rule-file write fleet-wide
    would be a much larger change than the question deserves. Both the inline form
    (`run: cmd`, quoted or bare) and the block form (`run: |`) are read; a block
    ends at the first line indented no further than the `run:` key itself.

    KNOWN GAPS, named rather than implied away: YAML flow mappings, aliases and
    anchors, lefthook's `scripts:`/`runner:` form, and true folded-scalar (`>`)
    joining are not handled. A folded block is read line-per-command, which can
    turn an argument into an apparent target. Each of those can produce a false
    REJECTION of real wiring (visible, someone complains) rather than a silent
    false pass, except the folded case, which is why `>` blocks are refused
    outright below instead of guessed at.
    """
    try:
        text = config_path.read_text()
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    lines = text.splitlines()
    i = 0
    stage = None
    for_blocking_stage = False
    while i < len(lines):
        line = lines[i]
        top = re.match(r"^([A-Za-z][A-Za-z0-9_-]*):\s*$", line)
        if top:
            stage = top.group(1)
            for_blocking_stage = (stage in LEFTHOOK_BLOCKING_STAGES
                                  and only_stage in (None, stage))
            i += 1
            continue
        m = re.match(r"^(\s*)run:\s*(\S.*)?$", line)
        if not m or not for_blocking_stage:
            i += 1
            continue
        indent, inline = len(m.group(1)), m.group(2)
        if inline in (">", ">-"):
            # Folded scalars join lines; reading them line-per-command could turn
            # an argument into an apparent invocation. Skipped rather than guessed.
            i += 1
            continue
        if inline and inline not in ("|", "|-"):
            out.append(inline.strip().strip('"').strip("'"))
            i += 1
            continue
        i += 1
        body = []
        while i < len(lines):
            nxt = lines[i]
            if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
                break
            body.append(nxt)
            i += 1
        out.append("\n".join(body))
    return out


def plugin_root_for(config_rel):
    """Repo-relative dir that ${CLAUDE_PLUGIN_ROOT} means inside this config."""
    if _PLUGIN_HOOKS_RE.match(config_rel):
        return config_rel[:-len("/hooks/hooks.json")]
    return None


def command_targets(command, plugin_root=None):
    """Repo-relative script paths a hook command actually INVOKES.

    Two rounds of review pushed this from "any substring of the file" to "any
    token of a command" to what it is now: the token in COMMAND POSITION.

    Treating every token as a target was still wrong (codex review of 386bfedd,
    blocker), because all three of these mention the script and none of them runs
    it:
        test -f "$CLAUDE_PROJECT_DIR/.../lint.py" && python3 other.py
        echo "$CLAUDE_PROJECT_DIR/.../lint.py"
        cat < "$CLAUDE_PROJECT_DIR/.../lint.py"
    So the command is split on shell operators, each segment's program is read
    from position 0, and a path counts only if that program is an INTERPRETER
    running it, or if the path IS the program. `test -f X && python3 X` -- the
    real shape in this repo -- still matches, via its second segment.

    Both documented placeholders are resolved: ${CLAUDE_PROJECT_DIR} against the
    repo root, and ${CLAUDE_PLUGIN_ROOT} against the plugin that owns the config.
    Without the second, no plugin-wired script could ever be substantiated, and
    every plugin hook in this repo uses it (verified by reading them).
    """
    out = set()
    # A pinned hook (ASK-7106) runs "$KIPI_HOOK"; its instance form names the script.
    command = _unpin(command)
    for segment in _SEGMENT_SPLIT.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        # Drop leading `VAR=value` env assignments; the program follows them.
        while tokens and _ASSIGNMENT.match(tokens[0]):
            tokens = tokens[1:]
        # Shell keywords in front of the program: the fleet's guarded form is
        # `if test -f X; then python3 X; fi`, and reading `then` as the program
        # gave every rule naming such a hook a false C6 (found landing the
        # [client] case gate, 2026-11-06).
        while tokens and tokens[0] in _SHELL_KEYWORDS:
            tokens = tokens[1:]
        if not tokens:
            continue
        program = _normalize_token(tokens[0], plugin_root)
        if os.path.basename(program) in INTERPRETERS:
            for token in tokens[1:]:
                if token.startswith("-"):
                    continue
                out.add(_normalize_token(token, plugin_root))
                break
        else:
            out.add(program)
    return out


def _unpin(command):
    """hook_pin.unpin, or the command unchanged when hook_pin.py is not beside this
    file (an instance copy older than ASK-7106 reads only unpinned settings)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook_pin.py")
    if not os.path.isfile(path):
        return command
    import importlib.util
    spec = importlib.util.spec_from_file_location("hook_pin", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return command
    return mod.unpin(command)


def _normalize_token(token, plugin_root):
    token = _PROJECT_VAR.sub("", token)
    if plugin_root:
        token = _PLUGIN_VAR.sub(plugin_root + "/", token)
    if token.startswith("./"):
        token = token[2:]
    return token


def wired_commands(config_path, event=None):
    """Every hook invocation in a config, as argv-ish strings, read structurally.

    `event` (an entry's optional key, ASK-3872) keeps only the invocations wired
    under that one event, so posture is judged for the clause that event carries.
    None keeps every event, which is the per-executable judgment entries without
    the key have always had.

    Only `hooks.<Event>[].hooks[]` entries with `type == "command"` count, and the
    exec form (`command` plus an `args` list) is joined so a legitimate handler
    written that way is not rejected (codex review of 386bfedd, major). Requiring
    the type means a non-command handler carrying a stray `command` field does not
    read as wiring.

    Reading the file as TEXT is what this replaced: a path in a description, a
    note, or any unrelated JSON value counted as wiring. A malformed config yields
    no commands, so a claim resting on one fails rather than passing on a parse
    error.
    """
    if config_path.name in _LEFTHOOK_CONFIGS:
        return _lefthook_commands(config_path, event)
    try:
        data = json.loads(config_path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return []
    out = []
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return out
    for name, matchers in hooks.items():
        if event is not None and name != event:
            continue
        if not isinstance(matchers, list):
            continue
        for matcher in matchers:
            if not isinstance(matcher, dict):
                continue
            for hook in matcher.get("hooks") or []:
                if not isinstance(hook, dict) or hook.get("type") != "command":
                    continue
                command = hook.get("command")
                if not isinstance(command, str):
                    continue
                args = hook.get("args")
                if isinstance(args, list) and all(isinstance(a, str) for a in args):
                    command = " ".join([command] + [shlex.quote(a) for a in args])
                out.append(command)
    return out


def wired_events(config_path, exec_rel, plugin_root=None):
    """The hook events under which `exec_rel` is wired in a JSON hook config.

    For an entry with no `event` key. Without this, such an entry was never judged
    quiet, so a script wired ONLY under PostCompact passed C8 as ENFORCED and an
    honest DETECTED on it failed C10 (fleet review of PR #623, minor 1). A lefthook
    config returns nothing: its stages are not hook events and none is quiet, which
    keeps the judgment those entries always had.
    """
    if config_path.name in _LEFTHOOK_CONFIGS:
        return set()
    try:
        hooks = json.loads(config_path.read_text()).get("hooks")
    except (OSError, ValueError, UnicodeDecodeError, AttributeError):
        return set()
    if not isinstance(hooks, dict):
        return set()
    return {name for name in hooks
            if any(exec_rel in command_targets(cmd, plugin_root)
                   for cmd in wired_commands(config_path, name))}


SPILLOVER_REL = os.path.join(".prd-os", "spillover.jsonl")
_SPILLOVER_ID_RE = re.compile(r"^sp-[0-9a-f]{6,}$")

# The TRACKED half of the ticket check. `.gitignore` carries `*.jsonl`, so
# spillover.jsonl exists only in a working copy that has run prd-os -- never in a
# fresh clone, never in CI, never on a new instance.
#
# That mattered because the openness check fails CLOSED (deliberately: review of
# 53a10d54 measured that failing open meant it never fired anywhere, since the
# ledger is absent from HEAD). Fail-closed plus an always-absent input made the
# whole-tree pass exit 1 in EVERY clean checkout: `kipi check` red, and the
# lefthook pre-commit gate red, so a fresh clone of this public repo could not
# commit at all. Measured 2026-08-21 by cloning to a scratch dir and running
# `--all` -- rc=1 without the ledger, rc=0 with it, nothing else changed.
#
# So the ref resolves against a SMALL TRACKED PROJECTION when the ledger is
# absent: ids and statuses only, no descriptions, because this repo is public and
# spillover rows carry free-text `description`. Same reasoning that made
# `.prd-os/receipts.jsonl` a tracked by-path exception in lefthook.yml.
#
# Scoped to refs a rule actually names (currently one), NOT all ~936 open items:
# a projection that churned on every spillover add would go stale constantly, and
# a drift gate that is always red is a gate someone switches off.
MARKER_REFS_REL = os.path.join(".prd-os", "marker-removal-refs.json")


def _tracked_marker_refs(root):
    """The committed ref -> status projection, or None when unreadable.

    None and {} are different answers and the caller depends on the difference:
    None means "no projection to check against" (refuse), {} means "a projection
    exists and does not list this ref" (also refuse, but for a nameable reason).
    """
    if root is None:
        return None
    try:
        with open(os.path.join(str(root), MARKER_REFS_REL)) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    refs = data.get("refs")
    if not isinstance(refs, dict):
        return None
    return {k: v for k, v in refs.items() if isinstance(v, str)}


# The SKELETON's projection, shipped to every instance (ASK-3885, sp-6f827f8d).
#
# The skeleton updater copies each skeleton .claude/rules/*.md into every
# instance, ledger ids included, and the ids belong to the SKELETON's ledger. The
# instance ledger has no row for them, so the generator used to write them as
# 'closed' and --all reported a C11 per entry ([client] PR #23: token-discipline.md
# names sp-45473673, open in kipi-system, absent in [client]). `.prd-os/` never
# reaches an instance and `q-system/` is rsynced into every one, so the skeleton's
# answer for its own ids lives here. `rules` names the rule path that carries each
# ref, so an instance-authored rule cannot cite a skeleton id and borrow its status.
SKELETON_REFS_REL = os.path.join("q-system", ".q-system", "skeleton-marker-refs.json")


def is_skeleton(root):
    """The skeleton is the tree with instance-registry.json at its root, the same
    marker apply_claude_changes.py and instance-automation-guard.py read. lexists
    for the reason apply_claude_changes.py gives: a dangling symlink by that name
    still means this is not an instance."""
    return os.path.lexists(os.path.join(str(root), "instance-registry.json"))


def _skeleton_marker_refs(root):
    """(refs, rules) from the shipped skeleton projection, or None if unreadable.

    refs maps id -> status; rules maps a repo-relative rule path -> the ids it
    names. A malformed file reads as None, so nothing is borrowed from it.
    """
    if root is None:
        return None
    try:
        with open(os.path.join(str(root), SKELETON_REFS_REL)) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    refs, rules = data.get("refs"), data.get("rules")
    if not isinstance(refs, dict) or not isinstance(rules, dict):
        return None
    return ({k: v for k, v in refs.items() if isinstance(v, str)},
            {k: [r for r in v if isinstance(r, str)]
             for k, v in rules.items() if isinstance(v, list)})


def spillover_ledger_present(root):
    """Whether the live ledger is readable at all.

    Separate from open_spillover_ids() on purpose: that function returns an empty
    set both for "no ledger" and for "a ledger with nothing open", and the ticket
    check has to tell those apart.
    """
    if root is None:
        return False
    return os.path.isfile(os.path.join(str(root), SPILLOVER_REL))


def _all_mode():
    """True when running the whole-tree pass. Kept as a function so the split
    between per-file and whole-tree checks is testable rather than implicit."""
    return "--all" in sys.argv


def spillover_statuses(root):
    """id -> 'open' | 'closed' for every id the local ledger has a row for.

    The last row for an id wins. An id with no row is ABSENT, which is a third
    answer and not 'closed': it means the id belongs to another ledger (ASK-3885).
    Local by construction: no network call from a hook that fires on every
    rule-file write.
    """
    out = {}
    path = os.path.join(str(root), SPILLOVER_REL)
    try:
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("id"):
                    out[row["id"]] = "open" if row.get("status") == "open" else "closed"
    except OSError:
        return {}
    return out


def open_spillover_ids(root):
    """Ids of spillover items that are still OPEN, read locally."""
    return {k for k, v in spillover_statuses(root).items() if v == "open"}


def _advisory_under_marker(entry, idx, path, root):
    """C11: ADVISORY under a heading that still carries the marker must be TICKETED.

    finding-4 was the sharpest of the PRD review, and it was right: the first
    design let an author satisfy a missing disposition by declaring ADVISORY while
    the heading kept its ENFORCED marker. The false claim stayed visible to every
    reader and was now mechanically blessed, which is worse than the bare claim it
    replaced.

    But a hard block here would be UNSATISFIABLE, and that is not a guess: the
    sanctioned write path REFUSES to remove the marker (`_rule_marks` censuses
    marker occurrences and marker-carrying headings as ratchet members that may
    only grow), so an author told "remove the marker or else" has no way to comply.
    A gate red on files nobody can fix is the failure `automated-filer-marking.md`
    measured before shipping and refused.

    So the honest label is allowed, and the DISCREPANCY IS RECORDED: the entry must
    carry `marker_removal_ref` naming an OPEN spillover item. The rule reads
    honestly today, the gap is countable, and `gates run` stays red until a
    founder-authorised marker removal closes it. Nothing is silently absorbed and
    nothing is unfixably red.
    """
    ref = entry.get("marker_removal_ref")
    if not ref:
        return [Violation(
            11, path,
            "entry %d is ADVISORY but its heading still carries the ENFORCED "
            "marker, so the file goes on claiming enforcement it does not have. "
            "Add `marker_removal_ref` naming an OPEN spillover item, so the "
            "discrepancy is counted until a founder removes the marker (the "
            "sanctioned write path cannot remove it, which is why this is "
            "ticketed rather than blocked)." % idx)]
    if not _SPILLOVER_ID_RE.match(ref):
        return [Violation(
            11, path,
            "entry %d marker_removal_ref %r is not a spillover id (expected "
            "sp-<hex>). The reference has to point at the ledger, or it records "
            "nothing." % (idx, ref))]
    # WELL-FORMEDNESS here, OPENNESS in --all. Split deliberately: this runs
    # PostToolUse on every rule-file write, and making a single-file lint depend
    # on live ledger state couples every write to another file's contents. The
    # whole-tree pass is where cross-file consistency belongs, and it is the mode
    # that gates the commit anyway.
    if root is None or not _all_mode():
        return []
    tracked = _tracked_marker_refs(root)
    skeleton = _skeleton_marker_refs(root)
    try:
        rule_rel = os.path.relpath(str(Path(path).resolve()), str(root)).replace(os.sep, "/")
    except ValueError:
        rule_rel = None
    # SKELETON-OWNED: the shipped skeleton projection names THIS rule as carrying
    # THIS ref. Only then may an id the local ledger never saw be judged by the
    # skeleton's answer (ASK-3885).
    #
    # NEVER IN THE SKELETON ITSELF. There the local ledger IS the owning ledger,
    # so an id it has no row for is invented, not foreign. The first cut honoured
    # the shipped file there too, and a fabricated ref listed in it passed --all on
    # the machine that authors commits (PR #619 review round 1, major, repro'd).
    skeleton_owned = (skeleton is not None and rule_rel is not None
                      and not is_skeleton(root)
                      and ref in skeleton[1].get(rule_rel, []))
    if spillover_ledger_present(root):
        live = spillover_statuses(root).get(ref, "absent")
        # DRIFT, checked only where the live ledger exists -- which is the machine
        # that authors commits, so the projection cannot be hand-edited into
        # agreement and then committed. A fresh clone has no ledger and therefore
        # cannot make this comparison; that is the honest boundary of the
        # projection, stated rather than papered over.
        if tracked is not None and ref in tracked and tracked[ref] != live:
            return [Violation(
                11, path,
                "entry %d names marker_removal_ref %r, which the ledger reports "
                "as %s while %s records %r. The tracked projection is stale; "
                "re-sync it (--sync-marker-refs) so a fresh clone checks the "
                "same fact this one does."
                % (idx, ref, live, MARKER_REFS_REL, tracked[ref]))]
        local, source = live, "the ledger"
    else:
        # No live ledger: this is a clean checkout / CI / a fresh instance. Fall
        # back to the tracked projection rather than refusing outright, because
        # refusing here is what made every clean checkout red.
        if tracked is None and not skeleton_owned:
            # FAIL CLOSED. This branch used to ACCEPT, on the reasoning that
            # refusing would be unsatisfiable in a repo that never ran prd-os
            # init. Measured after the fact (codex-adversarial review of
            # 53a10d54, blocker): the ledger is GITIGNORED (`*.jsonl`) and absent
            # from HEAD, so EVERY clean checkout hits this branch and accepted any
            # fabricated `sp-deadbeef`. The escape hatch was not a corner case, it
            # was the only case, and the check never fired anywhere.
            #
            # An unverifiable ticket is not a ticket. With NEITHER the ledger nor
            # a projection readable there is nothing to substantiate the claim
            # against, so it is refused, the same polarity as every other
            # condition here.
            return [Violation(
                11, path,
                "entry %d names marker_removal_ref %r but neither the spillover ledger "
                "(%s) nor the tracked projection (%s) is readable, so the ticket cannot "
                "be verified. An unverifiable reference records nothing."
                % (idx, ref, SPILLOVER_REL, MARKER_REFS_REL))]
        local = tracked.get(ref) if tracked is not None else None
        source = MARKER_REFS_REL
    if local == "open":
        return []
    # A ref the local side has no row for (absent, or not projected) belongs to
    # another ledger. For a skeleton-owned rule that ledger is the skeleton's.
    if skeleton_owned and local in ("absent", None):
        if skeleton[0].get(ref) == "open":
            return []
        return [Violation(
            11, path,
            "entry %d names marker_removal_ref %r, which the local ledger has no row "
            "for, and the skeleton projection (%s) records %r, not open. A closed or "
            "invented reference records nothing."
            % (idx, ref, SKELETON_REFS_REL, skeleton[0].get(ref)))]
    if source == "the ledger":
        return [Violation(
            11, path,
            "entry %d names marker_removal_ref %r, which is not an OPEN spillover "
            "item (the local ledger reports %s). A closed or invented reference "
            "records nothing." % (idx, ref, local))]
    return [Violation(
        11, path,
        "entry %d names marker_removal_ref %r, which %s does not record as an "
        "OPEN spillover item (it records %r). A closed or invented reference "
        "records nothing." % (idx, ref, MARKER_REFS_REL, local))]


def check_exec(entries, path, ratcheted_keys=None):
    """C5 and C6: the named executable exists, and is wired in the config named.

    C5 exec is a PATH, not a basename. `skill-hook-audit.py` matches hook scripts
       by basename (its lines 58-75) and that can pair one wired command with a
       different same-named file elsewhere in the tree. This schema does not
       inherit that: a repo-relative path has exactly one referent or it does not
       exist, and a bare basename is REFUSED rather than resolved by search --
       resolving it would reintroduce the ambiguity by the back door (finding-9).

    C6 the exec must appear in the config THIS ENTRY NAMES. Asking only whether it
       appears in ANY wired config let a false `config` value pass as long as some
       other config referenced the script (finding-8). The entry names one file;
       that file is what gets read.

    ADVISORY entries name no executable by definition, so they are not checked
    here -- what makes an ADVISORY entry legal is handled separately.
    """
    root = resolve_root(path)
    violations = []
    for idx, entry in enumerate(entries):
        if entry["status"] == "ADVISORY":
            # ADVISORY means "no executable", so NAMING one contradicts the label.
            # Skipping the entry entirely let an ADVISORY entry carry exec/config
            # silently, against the one-meaning-per-status contract (codex
            # standard review of 9ea17813).
            named = sorted(k for k in ("exec", "config", "test", "event") if k in entry)
            if named:
                violations.append(Violation(
                    5, path,
                    "entry %d is ADVISORY, which means no executable, but it names "
                    "%s. Use DETECTED (wired, surfaces only) or ENFORCED if there "
                    "really is one." % (idx, ", ".join(named))))
            # C11 only under the ratcheted marker (see SYNONYM_MARKERS). None
            # means "unknown", and unknown keeps the old, stricter behaviour.
            if ratcheted_keys is None or clause_key(entry["clause"]) in ratcheted_keys:
                violations += _advisory_under_marker(entry, idx, path, root)
            continue
        if root is None:
            violations.append(Violation(
                5, path,
                "entry %d claims %s but no .claude/rules tree was found above this "
                "file, so its exec and config cannot be resolved"
                % (idx, entry["status"])))
            continue
        exec_rel = entry.get("exec")
        config_rel = entry.get("config")
        if not exec_rel or not config_rel:
            violations.append(Violation(
                5, path,
                "entry %d has status %s, which requires both `exec` (a "
                "repo-relative path) and `config` (the hook config wiring it)"
                % (idx, entry["status"])))
            continue
        if "/" not in exec_rel:
            violations.append(Violation(
                5, path,
                "entry %d exec %r is a bare basename. Give the repo-relative "
                "PATH: a basename can name two different files and silently pair "
                "the wrong one with the wired command." % (idx, exec_rel)))
            continue
        exec_path = contained(root, exec_rel)
        if exec_path is None:
            violations.append(Violation(
                5, path,
                "entry %d exec %r is absolute or escapes the repo. exec must be a "
                "repo-relative path INSIDE the tree that makes the claim."
                % (idx, exec_rel)))
            continue
        if not exec_path.is_file():
            violations.append(Violation(
                5, path,
                "entry %d exec %r does not exist at that path" % (idx, exec_rel)))
            continue
        if not is_wiring_config(config_rel):
            violations.append(Violation(
                6, path,
                "entry %d config %r is not a file that wires hooks. Naming any "
                "JSON with a hooks-shaped object let a fabricated or copied file "
                "substantiate a claim it never runs. Use .claude/settings.json, "
                "settings-template.json, or plugins/<name>/hooks/hooks.json."
                % (idx, config_rel)))
            continue
        config_path = contained(root, config_rel)
        if config_path is None:
            violations.append(Violation(
                6, path,
                "entry %d config %r is absolute or escapes the repo" % (idx, config_rel)))
            continue
        if not config_path.is_file():
            violations.append(Violation(
                6, path,
                "entry %d config %r does not exist" % (idx, config_rel)))
            continue
        # Narrowed to the entry's `event` when it names one. Checking every event
        # here would let an entry name a quiet event the script never runs under
        # and slip past C10 on a claim nothing substantiates (ASK-3872).
        event = entry.get("event")
        commands = wired_commands(config_path, event)
        plugin_root = plugin_root_for(config_rel)
        if not any(exec_rel in command_targets(cmd, plugin_root) for cmd in commands):
            where = config_rel if event is None else "%s under %s" % (config_rel, event)
            violations.append(Violation(
                6, path,
                "entry %d claims %s but no hook command in %s INVOKES %r -- it is "
                "an ORPHAN, it never fires. (A path appearing in the file's text "
                "is not wiring: it must be the target of a hook command.)"
                % (idx, entry["status"], where, exec_rel)))
    return violations


# A command whose failure is swallowed, so the hook cannot block.
#
# READ THIS LIST AS A FLOOR, NOT A PROOF (codex-adversarial review of eafadb8f,
# blocker). An earlier version matched only `|| true` and `|| exit 0` and called
# itself exact; it was not. `script.py; true`, `script.py || :`,
# `script.py || /bin/true` and `script.py || echo ignored` all return success and
# all passed as unneutered. Those are covered now. What is STILL not covered, and
# is named here rather than implied away: a wrapper script that runs the enforcer
# and swallows its child's status is invisible to any inspection of this command
# string. C7 catches the inline forms; it does not prove blocking.
#
# `2>/dev/null` is deliberately NOT neutering: redirecting stderr preserves the
# exit status. An earlier comment implied otherwise.
_NEUTERED = re.compile(
    r"(?:\|\||;)\s*(?:true\b|:\s*(?:$|;|\|)|/bin/true\b|/usr/bin/true\b"
    r"|exit\s+0\b|echo\b)")
_SH_EXIT = re.compile(r"\bexit\s+(\d+)")


def _strip_sh_comments(source):
    """Drop `#` comments from shell source, keeping `#` inside quotes.

    Crude but sufficient for the one question asked of it: does a real `exit N`
    appear. A commented-out `# exit 2` used to make a never-blocking script read
    as blocking.
    """
    out = []
    for line in source.splitlines():
        quote = None
        cut = len(line)
        for i, ch in enumerate(line):
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "'\"":
                quote = ch
            elif ch == "#" and (i == 0 or line[i - 1].isspace()):
                cut = i
                break
        out.append(line[:cut])
    return "\n".join(out)


def can_exit_nonzero(source, suffix):
    """Could this script hand back a non-zero status?

    UNPROVABLE MEANS YES, and that asymmetry is deliberate. A literal-only check
    says "no" for `sys.exit(main())` -- which is how this very lint exits, and how
    most non-trivial hooks in this repo exit -- and misclassifying the common case
    as advisory would push authors to label real gates DETECTED. For a fleet gate
    the direction matters: wrongly saying "yes" lets a claim reach a human reader,
    wrongly saying "no" blocks an honest rule and gets the gate switched off.

    PARSED, NOT PATTERN-MATCHED (codex-adversarial review of eafadb8f, blocker).
    Scanning raw text meant a script containing only `print("sys.exit(2)")` or
    `# sys.exit(2)` was classified as blocking while it always exits zero -- a
    false ENFORCED claim handed out by the checker meant to prevent them. Python
    goes through `ast`, so comments and string literals cannot contribute; shell
    has its comments stripped first.

    An unparseable Python file returns True, consistent with unprovable-means-yes.
    """
    if suffix == ".sh":
        return any(int(code) != 0
                   for code in _SH_EXIT.findall(_strip_sh_comments(source)))
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return True  # unparseable: unprovable, so treated as possible
    for node in ast.walk(tree):
        call = None
        if isinstance(node, ast.Call):
            call = node
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            call = node.exc
        if call is None or not _is_exit_call(call.func):
            continue
        if not call.args:
            continue  # sys.exit() == 0
        arg = call.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, int):
            if arg.value != 0:
                return True
        elif isinstance(arg, ast.Constant) and arg.value is None:
            continue  # sys.exit(None) == 0
        else:
            return True  # computed: unprovable, so treated as possible
    return False


def _is_exit_call(func):
    if isinstance(func, ast.Name):
        return func.id in ("exit", "SystemExit")
    if isinstance(func, ast.Attribute):
        return func.attr in ("exit", "_exit")
    return False


def check_posture(entries, path):
    """C7, C8, C9, C10: does the claimed posture match what the wiring can do?

    finding-5 said the exit posture was "not implementably specified", and it was
    right that source containing a non-zero exit does not PROVE that path is
    reachable for the wired invocation. So this checks the parts that ARE
    decidable and stops there, and the docstring says which is which:

      C7 the wired command is not neutered with `|| true` / `|| exit 0`. Decidable
         and exact: the fleet has 9 such commands out of 46, and a rule calling one
         of them ENFORCED is simply wrong.
      C8 the script has some non-zero exit path at all. Necessary, not sufficient.
      C9 ENFORCED names a `test` file THAT EXISTS. This is the load-bearing one and
         it is modelled on the only two rules in this repo that were already
         honest: voice-enforcement.md and token-discipline.md each name a test that
         pins the claim. It does NOT prove the test goes red; it proves someone
         wrote the receipt down and it is still there.
      C10 a DETECTED entry whose exec can exit non-zero AND is wired unneutered is
         understating a real gate. Understating is the safe direction, so this
         reports rather than being silently tolerated -- a reader trusting
         DETECTED would not expect their write to be blocked.
    """
    root = resolve_root(path)
    if root is None:
        return []
    violations = []
    for idx, entry in enumerate(entries):
        status = entry["status"]
        if status == "ADVISORY":
            continue
        exec_rel, config_rel = entry.get("exec"), entry.get("config")
        if not exec_rel or not config_rel or not is_wiring_config(config_rel):
            continue  # already reported by check_exec; do not pile on
        exec_path = contained(root, exec_rel)
        config_path = contained(root, config_rel)
        if exec_path is None or config_path is None or not exec_path.is_file():
            continue
        if status == "ENFORCED":
            test_rel = entry.get("test")
            if not test_rel:
                violations.append(Violation(
                    9, path,
                    "entry %d claims ENFORCED but names no `test`. The two rules in "
                    "this repo that were already honest each name a test pinning "
                    "the claim; that receipt is what ENFORCED means here."
                    % idx))
            else:
                test_path = contained(root, test_rel)
                if test_path is None or not test_path.is_file():
                    violations.append(Violation(
                        9, path,
                        "entry %d names test %r, which does not exist at that path"
                        % (idx, test_rel)))
                else:
                    # is_file() alone was trivially satisfiable: an empty file, an
                    # unrelated file, or the enforcer itself passed (codex-
                    # adversarial review of eafadb8f, major). Requiring the test to
                    # MENTION the executable is a weak but real tie between the two,
                    # and it is the strongest link available without running
                    # anything -- which this lint deliberately never does, since
                    # executing hook scripts from inside a lint is the live-data
                    # path fable-discipline exists to stop.
                    #
                    # STILL NOT PROOF, and the docstring says so: a test that
                    # imports the enforcer and asserts nothing about blocking will
                    # pass this. C9 evidences that a receipt was written and is
                    # still there, not that it goes red.
                    try:
                        test_src = test_path.read_text()
                    except (OSError, UnicodeDecodeError):
                        test_src = ""
                    exec_base = os.path.basename(exec_rel)
                    stem = os.path.splitext(exec_base)[0].replace("-", "_")
                    if exec_base not in test_src and stem not in test_src:
                        violations.append(Violation(
                            9, path,
                            "entry %d names test %r, but that file never mentions "
                            "%r, so nothing ties the receipt to the enforcer it "
                            "claims to pin." % (idx, test_rel, exec_base)))
        if not config_path.is_file():
            continue
        plugin_root = plugin_root_for(config_rel)
        event = entry.get("event")
        matched = [cmd for cmd in wired_commands(config_path, event)
                   if exec_rel in command_targets(cmd, plugin_root)]
        if not matched:
            continue  # orphan, already reported by check_exec
        # ANY, not ALL (codex-adversarial review of eafadb8f, major). `all` meant
        # one unneutered invocation LAUNDERED every neutered one: a script wired
        # twice, blocking on a rare event and swallowed on the common one, read as
        # a clean ENFORCED claim. An entry without `event` does not say WHICH
        # event enforces the clause, so the only claim its wiring can support is
        # that every invocation blocks. An entry WITH `event` (ASK-3872) is judged
        # on that event's invocations alone; the quantifier is unchanged.
        neutered = any(_NEUTERED.search(cmd) for cmd in matched)
        # No `event`: quiet only when EVERY event the script is wired under is
        # non-blocking. One blocking invocation keeps the old judgment.
        if event is not None:
            quiet = event in NON_BLOCKING_EVENTS
        else:
            events = wired_events(config_path, exec_rel, plugin_root)
            quiet = bool(events) and events <= NON_BLOCKING_EVENTS
        try:
            source = exec_path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        nonzero = can_exit_nonzero(source, exec_path.suffix)
        if status == "ENFORCED":
            if quiet:
                violations.append(Violation(
                    8, path,
                    "entry %d claims ENFORCED on event %s, whose exit status blocks "
                    "nothing, so this invocation of %r cannot block. Name the event "
                    "that can, or label the clause DETECTED."
                    % (idx, event, exec_rel)))
            elif neutered:
                violations.append(Violation(
                    7, path,
                    "entry %d claims ENFORCED but every wired command for %r "
                    "swallows its failure (`|| true` / `|| exit 0`), so it can "
                    "never block. The honest label is DETECTED."
                    % (idx, exec_rel)))
            elif not nonzero:
                violations.append(Violation(
                    8, path,
                    "entry %d claims ENFORCED but %r has no non-zero exit path, "
                    "so it cannot block. The honest label is DETECTED."
                    % (idx, exec_rel)))
        elif status == "DETECTED" and nonzero and not neutered and not quiet:
            violations.append(Violation(
                10, path,
                "entry %d says DETECTED, but %r can exit non-zero and its wired "
                "command does not swallow failure -- it can BLOCK. A reader "
                "trusting DETECTED would not expect their write refused."
                % (idx, exec_rel)))
    return violations


# A normative directive line. CASE-INSENSITIVE, and that was a measurement, not a
# preference (2026-08-21).
#
# The first version matched only the shouty forms (MUST/NEVER/ALWAYS uppercase) on
# the theory that lowercase "must" is usually explanatory prose. Counting the real
# tree settled it: uppercase-only found 15 directives across all 32 marked
# sections, case-insensitive found 88. The forecast for this repo was 118 across
# whole files, so 88-under-markers is the right order and 15 is not.
#
# A ratchet whose population is near zero cannot detect growth in anything. It
# would ship looking like a gate and protect nothing, which is the exact failure
# this whole PRD is about. Over-counting is the acceptable error here: the number
# only has to be DETERMINISTIC and to MOVE when a directive is added. It is not a
# semantic measure of how many rules a section contains, and the rule text says so.
_DIRECTIVE_RE = re.compile(r"\b(?:must|never|always|required|do not|shall)\b", re.I)


def count_directives(section_lines):
    """How many normative directives this section carries.

    PER OCCURRENCE, not per line -- and the per-line version was a real bypass I
    wrote a test to codify (codex-adversarial review of 08f8aab0, blocker).
    Counting lines meant `You MUST do X.` could become
    `You MUST do X and MUST do Y.` with the count unchanged, so a directive could
    be added under a dispositioned heading without the ratchet noticing. That
    directly contradicts the guarantee the ratchet exists to make, and a test
    asserting the bypass is worse than no test.

    The original rationale was that rewording should not move the number. That
    trade was wrong: forcing a re-read when a directive is REWORDED is a cost
    worth paying, while letting one be ADDED silently defeats the mechanism.
    Measured on the real tree, the population barely moves either way (88 lines
    vs 95 occurrences), so the bypass bought nothing.

    Fenced code is excluded -- a directive quoted inside an example is not an
    instruction the rule is issuing -- and that also excludes the enforcement
    block's own JSON, which is pinned by
    test_directive_count_excludes_the_enforcement_block_itself.
    """
    count = 0
    open_fence = None
    for line in section_lines:
        m = _FENCE_RE.match(line)
        if m:
            char, length = m.group(1)[0], len(m.group(1))
            if open_fence is None:
                open_fence = (char, length)
            elif char == open_fence[0] and length >= open_fence[1]:
                open_fence = None
            continue
        if open_fence is not None:
            continue
        count += len(_DIRECTIVE_RE.findall(line))
    return count


def sections(text):
    """Split a rule into (heading_line, [body lines]) with LEVEL-AWARE nesting.

    A section runs until the next heading of the SAME OR HIGHER level, so an H1
    owns its subsections and an H2 owns its H3s. That is how a reader understands
    "this rule (ENFORCED)" -- the marker on the H1 governs the document, not the
    two lines before the first H2.

    MEASURED, because the first version got this wrong and the number said so
    (2026-08-21). Splitting at EVERY heading gave 3 directives across all 32
    marked sections, against a forecast of 118 across the tree. A ratchet whose
    population is near zero cannot detect growth in anything, so it would have
    shipped looking like a gate and protecting nothing.
    """
    lines = text.splitlines()
    heads = []
    open_fence = None
    in_frontmatter = False
    for i, line in enumerate(lines):
        # Frontmatter first. `# comment` inside a YAML block is not a heading, and
        # treating it as one invented fake sections and could invent a fake marked
        # clause (codex-adversarial review of 08f8aab0, major).
        if i == 0 and line.strip() == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if line.strip() == "---":
                in_frontmatter = False
            continue
        # A heading inside a fenced example is an example, not a boundary. Without
        # this, a same-or-higher-level heading inside a fence TRUNCATED the
        # dispositioned section, so directives after that example were omitted and
        # a stale count stayed valid (same review, blocker). scan_blocks already
        # tracked fences; this reader did not, and count_directives receives an
        # already-sliced body so its own tracking cannot recover the loss.
        m = _FENCE_RE.match(line)
        if m:
            char, length = m.group(1)[0], len(m.group(1))
            if open_fence is None:
                open_fence = (char, length)
            elif char == open_fence[0] and length >= open_fence[1]:
                open_fence = None
            continue
        if open_fence is not None:
            continue
        m = _HEADING_RE.match(line)
        if m:
            heads.append((i, len(m.group(1)), line))
    out = []
    for n, (start, level, line) in enumerate(heads):
        end = len(lines)
        for later_start, later_level, _ in heads[n + 1:]:
            if later_level <= level:
                end = later_start
                break
        out.append((line, lines[start + 1:end]))
    return out


def check_directive_counts(entries, text, path):
    """C12: the declared directive count must match the section as it stands.

    THE POINT (finding-3, blocker): coverage keyed to a heading is heading-level
    wearing a clause-level label. One disposition greens every directive beneath a
    broad heading -- which is the file-level hole this lint replaced, one notch
    narrower. Keying entries to individual directives was rejected instead: the key
    would be directive line TEXT, which changes on every editorial pass, so
    dispositions would orphan constantly and the gate would become noise.

    So the population is ratcheted rather than enumerated. Adding a MUST under a
    dispositioned heading changes the count, the recount disagrees with the
    declaration, and the author has to re-examine the disposition instead of
    inheriting it silently.

    THIS IS A GROWTH DETECTOR, NOT A PER-DIRECTIVE PROOF, and the rule text says
    so. A disposition still covers a whole section. What it can no longer do is
    absorb a NEW directive without anyone looking.

    `directives` is optional: a rule may omit it, and then no ratchet applies to
    that clause. Omission is visible in the block, which is the honest form of
    "not ratcheted" -- unlike a default that would look like a count.
    """
    by_key = {}
    for heading_line, body in sections(text):
        m = _HEADING_RE.match(heading_line)
        if m and carries_claim(heading_line):
            by_key[clause_key(m.group(2))] = (m.group(2).strip(), body)
    violations = []
    for idx, entry in enumerate(entries):
        if "directives" not in entry:
            continue
        found = by_key.get(clause_key(entry["clause"]))
        if found is None:
            continue  # orphan clause, already reported by check_clause_keys
        raw, body = found
        actual = count_directives(body)
        declared = entry["directives"]
        if actual != declared:
            violations.append(Violation(
                12, path,
                "entry %d declares directives: %d for %r, but the section now "
                "carries %d. Re-read the disposition against what the section "
                "actually says, then update the count -- a new directive must not "
                "inherit an old disposition."
                % (idx, declared, raw, actual)))
    return violations


def check_coverage(entries, text, path):
    """C1: a marker-carrying heading with no entry covering it is a bare claim."""
    covered = {clause_key(e["clause"]) for e in entries}
    violations = []
    for raw, key in marked_headings(text):
        if key not in covered:
            violations.append(Violation(
                1, path, clause=raw, detail=
                "heading %r carries an enforcement claim (ENFORCED, NON-NEGOTIABLE, "
                "MANDATORY or BLOCKING) but no enforcement entry "
                "covers it. Declare one: status ENFORCED (names a wired, blocking, "
                "tested executable), DETECTED (wired, surfaces only), or ADVISORY "
                "(no executable, said out loud)." % raw))
    return violations


def lint_text(text, path):
    """Run every implemented condition over one rule's content.

    Returns ALL violations rather than the first, because 14 files need
    dispositions and a one-error-at-a-time lint turns that into 14 sequential
    runs (codex-adversarial, on the same reasoning as the mutation matrix).
    """
    entries, violations = parse_block(text, path)
    violations = list(violations)
    violations += check_clause_keys(entries, text, path)
    ratcheted = {key for raw, key in marked_headings(text) if MARKER in raw}
    violations += check_exec(entries, path, ratcheted)
    violations += check_posture(entries, path)
    violations += check_directive_counts(entries, text, path)
    violations += check_coverage(entries, text, path)
    return violations


BASELINE_REL = os.path.join("q-system", ".q-system", "enforced-claim-baseline.json")


def load_baseline(root):
    """Markers that predate this gate, as `<rule path>::<clause key>` strings.

    WHY A BASELINE AT ALL. Measured 2026-08-21, before any of this shipped: 29
    rule files carry 35 markers across 32 headings, and NONE had a disposition.
    A gate that goes red on 32 markers the day it lands is unsatisfiable for its
    own population -- the exact shape `automated-filer-marking.md` measured before
    shipping (8 files constructed the Linear create-issue mutation, 1 carried the
    label) and refused to ship. An unsatisfiable gate gets switched off, and a
    switched-off gate protects nothing at all.

    So the debt is RATCHETED rather than forgiven. Every entry is a marker someone
    still has to disposition; the file may only shrink; and `--all` prints the
    remaining count on every run so it stays visible instead of becoming furniture.

    It lives OUTSIDE `.claude/` deliberately. A JSON config the sanctioned write
    path creates is create-once, correct-never -- `create_file` refuses a target
    that exists with different content and `replace` is pinned to rule text
    (sp-fea73326) -- so a baseline under `.claude/` could never shrink, which is
    the one thing it has to be able to do.
    """
    return _read_baseline(root)[0]


def _read_baseline(root):
    """(entries, initial_count). Split out so --all can enforce the shrink rule."""
    path = os.path.join(str(root), BASELINE_REL)
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return set(), 0
    entries = data.get("uncovered_markers")
    entries = set(entries) if isinstance(entries, list) else set()
    initial = data.get("initial_count")
    return entries, initial if isinstance(initial, int) else len(entries)


def _baseline_at_head(root):
    """The PREDECESSOR baseline's entry set, or None when there is none to read.

    Named for HEAD historically; the comparison point is whatever commit actually
    precedes the candidate. Comparing to HEAD is only correct at PRE-COMMIT time.
    Once the commit exists -- in CI, or any post-commit run -- HEAD IS the
    candidate, so `baseline - previous` is empty by construction and the shrink
    check silently never fires (codex-adversarial review of eb923991, major).

    Proven end-to-end 2026-08-22, not reasoned: commit A shrinks the baseline
    27->26, commit B re-adds the removed exception. The identical tree with the
    identical code PASSES when HEAD is B and REFUSES with C0 naming the re-added
    key when HEAD is A. A guard that reads as enforcing and does not fire where it
    runs is this lint's own defect class, arriving inside the lint.

    None still means "no predecessor to compare against" and the caller falls back
    to the in-file count. That is a stated limit, not a silent pass.
    """
    import subprocess

    def _git(*args):
        try:
            proc = subprocess.run(["git", "-C", str(root)] + list(args),
                                  capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout.decode("utf-8", "replace").strip()

    def _baseline_at(rev):
        blob = _git("show", rev + ":" + BASELINE_REL.replace(os.sep, "/"))
        if blob is None:
            return None
        try:
            data = json.loads(blob)
        except ValueError:
            return None
        entries = data.get("uncovered_markers")
        return set(entries) if isinstance(entries, list) else None

    # IS HEAD THE CANDIDATE? Decided by CONTENT, never by guessing the context.
    # If the committed baseline already equals the one on disk, this run is
    # validating HEAD itself, and HEAD cannot be its own predecessor.
    head_set = _baseline_at("HEAD")
    if head_set is None:
        return None
    try:
        with open(os.path.join(str(root), BASELINE_REL)) as fh:
            disk_set = set(json.load(fh).get("uncovered_markers") or [])
    except (OSError, ValueError):
        return head_set
    if disk_set != head_set:
        return head_set  # pre-commit: HEAD really is the predecessor

    # Post-commit / CI: walk to the nearest ancestor that HAS a baseline. The
    # merge base with the base branch is preferred -- it forbids growth across the
    # WHOLE branch rather than just since the last commit. But the branch that
    # INTRODUCES this file has no baseline at its merge base: the first attempt at
    # this fix used merge-base alone, got None, and the caller skipped the check,
    # so the exploit still passed. Measured, not assumed. Hence HEAD~1 in the chain.
    cands = []
    for b in ("origin/main", "origin/master"):
        if _git("rev-parse", "--verify", "--quiet", b):
            mb = _git("merge-base", "HEAD", b)
            if mb:
                cands.append(mb)
            break
    cands.append("HEAD~1")
    head_sha = _git("rev-parse", "HEAD")
    for rev in cands:
        sha = _git("rev-parse", "--verify", "--quiet", rev)
        if not sha or sha == head_sha:
            continue
        prev = _baseline_at(rev)
        if prev is not None:
            return prev
    return None

def baseline_key(root, file_path, clause_key_value):
    try:
        rel = os.path.relpath(str(file_path), str(root))
    except ValueError:
        rel = str(file_path)
    return "%s::%s" % (rel.replace(os.sep, "/"), clause_key_value)


def lint_file(path, strict=False):
    """Lint one rule file.

    `strict` decides what an UNREADABLE file means, and the two answers are
    different on purpose (codex standard review of 461bd3ac, major):

      hook mode (strict=False): a read error is a silence. The hook fires on
        every rule-file write fleet-wide and must never wedge a write because of
        a transient read problem in the hook itself.

      --all (strict=True): a read error is a VIOLATION. This mode runs in
        lefthook and CI, where the whole point is a verdict over the whole tree.
        Skipping a file it could not read and then printing PASS is a green that
        means "inspected nothing", which is worse than a failure.
    """
    try:
        text = Path(path).read_text()
    except (OSError, UnicodeDecodeError) as exc:
        if strict:
            return [Violation(0, str(path),
                              "unreadable, so its enforcement claims could not be "
                              "checked: %s" % exc)]
        return []
    return lint_text(text, str(path))


def is_rule_file(path):
    """Self-scope. Anything that is not a rule markdown file is not our business.

    Token discipline: this hook is wired PostToolUse fleet-wide, so it must
    fast-exit on the overwhelming majority of writes rather than run logic on
    every Edit.
    """
    p = str(path).replace(os.sep, "/")
    if not p.endswith(".md"):
        return False
    # A RELATIVE path is a real input shape, and requiring the leading slash made
    # the gate's coverage depend on whether the editing tool happened to emit an
    # absolute path -- `.claude/rules/foo.md` bypassed the lint entirely
    # (codex-adversarial review of 461bd3ac, major). A gate whose scope check can
    # be missed by a legal spelling of the same file is not a gate.
    if p.startswith(".claude/rules/") or p.startswith("./.claude/rules/"):
        return True
    return "/.claude/rules/" in p


def marker_refs_by_rule(root):
    """{repo-relative rule path: sorted spillover ids its entries name}.

    The ONE derivation of which rule carries which ref, read by the generator and
    by check_shipped_projection, so the file and its check cannot disagree about
    what the tree says.
    """
    out = {}
    rules = Path(root) / ".claude" / "rules"
    for f in sorted(rules.rglob("*.md")):
        try:
            text = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        for block in scan_blocks(text)[1]:
            try:
                entries = json.loads(block, object_pairs_hook=_no_duplicate_keys)
            except ValueError:
                continue
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                ref = entry.get("marker_removal_ref")
                if isinstance(ref, str) and _SPILLOVER_ID_RE.match(ref):
                    out.setdefault(f.relative_to(root).as_posix(), set()).add(ref)
    return {k: sorted(v) for k, v in out.items()}


def check_shipped_projection(root):
    """In the skeleton, the shipped projection must be what the generator writes.

    Every instance trusts this file for the skeleton's ids, and nothing else
    ratcheted it (PR #619 review round 1). STRUCTURE is checked everywhere the
    skeleton is checked out, CI and fresh clones included, because it needs only
    the rule files: a hand-added row naming an instance-only rule path would
    otherwise ship and let that instance rule borrow the id. STATUSES are checked
    where the live ledger exists, the same boundary as the local projection.
    Instances skip this: their copy is the skeleton's, overwritten every sync.
    """
    if not is_skeleton(root):
        return []
    expected = marker_refs_by_rule(root)
    shipped = _skeleton_marker_refs(root)
    if shipped is None:
        if not expected:
            return []
        return [Violation(
            11, SKELETON_REFS_REL,
            "skeleton rules name %d marker_removal_ref id(s) but %s is missing or "
            "unreadable, so every instance would judge them against a ledger that "
            "never saw them. Run --sync-marker-refs where the ledger is."
            % (sum(len(v) for v in expected.values()), SKELETON_REFS_REL))]
    refs, rules = shipped
    want_ids = {ref for ids in expected.values() for ref in ids}
    if {k: sorted(v) for k, v in rules.items()} != expected or set(refs) != want_ids:
        return [Violation(
            11, SKELETON_REFS_REL,
            "%s does not match the rules in this tree (rule -> ref map or id set "
            "differs). It is GENERATED; re-run --sync-marker-refs instead of editing "
            "it." % SKELETON_REFS_REL)]
    if spillover_ledger_present(root):
        statuses = spillover_statuses(root)
        stale = sorted(r for r, st in refs.items() if st != statuses.get(r, "absent"))
        if stale:
            return [Violation(
                11, SKELETON_REFS_REL,
                "%s is stale for %s: the ledger disagrees. Re-sync it "
                "(--sync-marker-refs) before every instance inherits the wrong fact."
                % (SKELETON_REFS_REL, ", ".join(stale)))]
    return []


def sync_marker_refs(root):
    """Regenerate MARKER_REFS_REL from the live ledger. Requires the ledger.

    A GENERATOR, not a hand-edited file, because the drift check compares the two
    and a projection someone types by hand is a claim about the ledger rather
    than a reading of it. Refuses without the ledger: writing a projection from
    no source would manufacture exactly the fact it is supposed to carry.
    """
    if not spillover_ledger_present(root):
        sys.stderr.write(
            "[enforced-claim-lint] --sync-marker-refs needs %s, which is not "
            "readable here. Run it in a working copy that has the ledger.\n"
            % SPILLOVER_REL)
        return 1
    statuses = spillover_statuses(root)
    by_rule = marker_refs_by_rule(root)
    # 'absent', not 'closed', for an id this ledger has no row for: a skeleton
    # rule carries the skeleton's ids into every instance, and calling them closed
    # there was false (ASK-3885).
    refs = {ref: statuses.get(ref, "absent")
            for ids in by_rule.values() for ref in ids}
    out = {
        "_comment": (
            "GENERATED by enforced-claim-lint.py --sync-marker-refs. Ids and "
            "statuses only -- no descriptions, because this repo is public. "
            "Tracked so the ticket check can run in a fresh clone, where "
            ".prd-os/spillover.jsonl is gitignored and absent."),
        "refs": dict(sorted(refs.items())),
    }
    dest = os.path.join(str(root), MARKER_REFS_REL)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w") as fh:
        fh.write(json.dumps(out, indent=2) + "\n")
    print("[enforced-claim-lint] wrote %s (%d ref(s))" % (MARKER_REFS_REL, len(refs)))
    # Only the skeleton writes the shipped file. In an instance q-system/ is the
    # skeleton's subtree: instance ids written there are wrong for every other
    # instance and are overwritten by the next skeleton sync anyway.
    if is_skeleton(root):
        shipped = {
            "_comment": (
                "GENERATED in the skeleton by enforced-claim-lint.py "
                "--sync-marker-refs and shipped to every instance with q-system/. "
                "Statuses of the skeleton's own spillover ids, and which skeleton "
                "rule names each, so an instance judges those refs by the ledger "
                "that owns them. Ids and statuses only, no descriptions."),
            "refs": dict(sorted(refs.items())),
            "rules": dict(sorted(by_rule.items())),
        }
        dest = os.path.join(str(root), SKELETON_REFS_REL)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w") as fh:
            fh.write(json.dumps(shipped, indent=2) + "\n")
        print("[enforced-claim-lint] wrote %s (skeleton, %d ref(s))"
              % (SKELETON_REFS_REL, len(refs)))
    return 0


def main():
    if "--sync-marker-refs" in sys.argv:
        return sync_marker_refs(
            Path(os.environ.get("CLAUDE_PROJECT_DIR", ".")).resolve())
    if "--all" in sys.argv:
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR", ".")).resolve()
        rules = root / ".claude" / "rules"
        baseline, initial_count = _read_baseline(root)
        violations = []
        # THE SHRINK RULE, ENFORCED rather than asserted (codex-adversarial review
        # of 536ab18f, blocker). The docstring said "may only shrink" and nothing
        # checked it: `initial_count` was written into the file and never read, so
        # a commit could add a new undispositioned marker AND its baseline key and
        # still pass. Saying shrink-only while allowing growth is the exact defect
        # class this lint exists to stop, committed by the lint.
        if len(baseline) > initial_count:
            violations.append(Violation(
                0, BASELINE_REL,
                "baseline holds %d entries but declares initial_count %d. It may "
                "only SHRINK. Raising initial_count is a deliberate act that has "
                "to be justified in review, never a side effect of adding a marker."
                % (len(baseline), initial_count)))
        # AGAINST HEAD, not against a number in the same mutable file
        # (codex-adversarial review of 53a10d54, major). Comparing len(baseline)
        # to an initial_count that lives BESIDE it means one commit can add keys
        # and raise the number together, and the file certifies itself. HEAD is
        # the immutable predecessor: whatever was committed last cannot be edited
        # by the commit under test.
        previous = _baseline_at_head(root)
        if previous is not None:
            grew = baseline - previous
            if grew:
                violations.append(Violation(
                    0, BASELINE_REL,
                    "baseline gained %d entry(ies) since HEAD: %s. It may only "
                    "shrink. A marker that needs excusing is new work, not "
                    "pre-existing debt." % (len(grew), ", ".join(sorted(grew)[:3]))))
        violations += check_shipped_projection(root)
        excused = set()
        for f in sorted(rules.rglob("*.md")):
            for v in lint_file(f, strict=True):
                key = baseline_key(root, v.path, clause_key(v.clause or ""))
                # ONLY C1 (an undispositioned marker) is baselineable. Every other
                # condition means a disposition EXISTS and is wrong, which is new
                # work by definition and never pre-existing debt.
                if v.condition == 1 and key in baseline:
                    excused.add(key)
                    continue
                violations.append(v)
        stale = sorted(baseline - excused)
        for key in stale:
            violations.append(Violation(
                0, BASELINE_REL,
                "baseline lists %r, which is no longer an undispositioned marker. "
                "Remove it: the baseline may only shrink, and a stale entry would "
                "silently re-excuse the marker if it ever came back." % key))
        if violations:
            sys.stderr.write("[enforced-claim-lint] %d violation(s):\n" % len(violations))
            for v in violations:
                sys.stderr.write("  - %s\n" % v)
            return 1
        # Printed on EVERY run, including green ones. Debt that stops being
        # mentioned stops being debt and becomes furniture.
        print("[enforced-claim-lint] PASS -- every ENFORCED marker (or synonym) is dispositioned "
              "or baselined. %d marker(s) still owe a disposition (baseline may only "
              "shrink)." % len(excused))
        return 0

    # Hook mode. A crash here must never wedge rule-file writes fleet-wide.
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    path = (payload.get("tool_input") or {}).get("file_path", "")
    if not path or not is_rule_file(path):
        return 0
    violations = lint_file(path)
    if not violations:
        return 0
    sys.stderr.write("[enforced-claim-lint] %d unsubstantiated enforcement claim(s):\n"
                     % len(violations))
    for v in violations:
        sys.stderr.write("  - %s\n" % v)
    return 2


if __name__ == "__main__":
    sys.exit(main())

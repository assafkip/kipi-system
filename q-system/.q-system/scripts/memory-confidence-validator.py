#!/usr/bin/env python3
"""Confidence/provenance validator for auto-memory files.

PostToolUse(Edit|Write) hook. Pairs with .claude/rules/memory-confidence.md and
PRD prd-memory-confidence-provenance-2026-06-30. Self-scoped: only fires on auto-
memory files (a path under ~/.claude/projects/<slug>/memory/*.md, excluding the
MEMORY.md index); every other path exits 0 fast. One more scope (ASK-4817): an
agent memory index, ~/.claude/agent-memory/<agent>/MEMORY.md, exits 2 when it
is over AGENT_INDEX_CEILING_BYTES.

Reads hook JSON on stdin. Exit 0 (allow) unless the written memory file declares a
`confidence` outside [0.0, 1.0] or a `provenance` outside the fixed enum -> exit 2
(block, stderr fed back to Claude). Absent fields always pass (the fields are
optional, like `decay`). stdlib only.

Scar (why this exists): kipi auto-memory stored facts with no certainty signal, so
a model-inferred guess and a founder-stated fact were byte-indistinguishable at
recall. memanto tags every record with confidence + provenance; kipi did not. This
hook is the deterministic half (no-prompt-only rule) -- the rule file is the spec,
this is the enforcement.

Scope is matched by PATH SUBSTRING (not by resolving an absolute dir) so the check
is unit-testable against a temp path, exactly as lessons-validator.py scopes on
"q-system/lessons/".
"""
import json
import os
import sys
from pathlib import Path

# The enum lives in provenance-vocabulary.json, read at runtime, so this validator
# and handoff-provenance-lint.py cannot drift apart. Scar 2026-07-28: this set was
# hardcoded here, and three days later a second lint shipped a DIFFERENT vocabulary
# for the same idea. Nothing collided, because their file scopes differ, so the
# drift was invisible rather than absent.
# The literal below is the fallback for an instance mid-`kipi update` that has this
# script but not yet the table. It must stay identical to the table's keys; the
# paired test asserts that.
_FALLBACK_PROVENANCE = {
    "explicit_statement",
    "inferred",
    "corrected",
    "validated",
    "observed",
    "imported",
}

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from provenance_vocabulary import PROVENANCE
except Exception:
    PROVENANCE = _FALLBACK_PROVENANCE

# Supersession fields (status / as_of / superseded_by / supersedes) share this
# same one-table-two-readers shape: memory_conventions.py is imported here and by
# memory-lint.py, so the enum cannot drift between the write side and the sweep.
# The literal below is the same mid-`kipi update` fallback the provenance enum
# gets; the paired test asserts it matches the module.
_FALLBACK_STATUS = ("current", "superseded")
try:
    from memory_conventions import STATUS_VALUES, as_of_errors
except Exception:  # module not shipped yet -> fall back to the local literal
    STATUS_VALUES = _FALLBACK_STATUS

    def as_of_errors(fm):
        raw = fm.get("status", "").strip()
        if raw and raw not in STATUS_VALUES:
            return ["status %r not in %s" % (raw, list(STATUS_VALUES))]
        return []


def block(msg):
    sys.stderr.write("memory-confidence-validator: " + msg + "\n")
    sys.exit(2)


def in_scope(file_path):
    """True only for an auto-memory content file (not the MEMORY.md index)."""
    norm = file_path.replace("\\", "/")
    if not norm.endswith(".md"):
        return False
    if "/.claude/projects/" not in norm or "/memory/" not in norm:
        return False
    if norm.rsplit("/", 1)[-1] == "MEMORY.md":
        return False
    return True


# ASK-4817: an agent's memory index loads into every start of that agent and is
# cut at about 24.4 KB on read, so the newest pointers past the cut are silently
# lost. Sana's reached 23,910 bytes on 2026-11-12, one builder note at a time, and
# nothing measured it. The ceiling sits well under the read limit so the agent
# that crosses it still has room to compact. Project indexes
# (~/.claude/projects/*/memory/MEMORY.md) are not in this scope: four were over
# 16 KB when measured, and that compaction is ASK-4822.
AGENT_INDEX_CEILING_BYTES = 16384


def agent_note_in_scope(file_path):
    """True for an agent memory content note: ~/.claude/agent-memory/<agent>/<x>.md,
    never the MEMORY.md index (that one has its own size check)."""
    norm = file_path.replace("\\", "/")
    return ("/.claude/agent-memory/" in norm and norm.endswith(".md")
            and norm.rsplit("/", 1)[-1] != "MEMORY.md")


def agent_index_in_scope(file_path):
    """True only for an agent memory index: ~/.claude/agent-memory/<agent>/MEMORY.md."""
    norm = file_path.replace("\\", "/")
    return "/.claude/agent-memory/" in norm and norm.rsplit("/", 1)[-1] == "MEMORY.md"


def check_agent_index_size(file_path):
    try:
        size = os.path.getsize(file_path)
    except OSError:
        return  # PostToolUse: unreadable -> nothing to measure
    if size > AGENT_INDEX_CEILING_BYTES:
        block(
            f"{file_path} is {size} bytes, over the {AGENT_INDEX_CEILING_BYTES}-byte "
            "ceiling. Nothing is lost yet: the ceiling sits under the read limit "
            "(about 24.4 KB, ASK-4817), past which the newest pointers are cut. "
            "Compact it now, while there is room: move pointer lines into a topic file the "
            "index links (index_topics.md or a topics_*.md), merge duplicates, and "
            "keep every memory file reachable from the index. Supersede, do not "
            "delete (ASK-4817)."
        )


def parse_frontmatter(text):
    """Return dict of top-level frontmatter scalars, or None if no frontmatter."""
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    fm = {}
    for line in text[3:end].strip("\n").splitlines():
        # only top-level keys (no leading whitespace); skip nested (metadata:) and comments
        if not line or line[0].isspace() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        fm[key.strip()] = val.strip().strip('"').strip("'")
    return fm


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    if file_path and agent_index_in_scope(file_path):
        check_agent_index_size(file_path)
        sys.exit(0)
    if file_path and agent_note_in_scope(file_path):
        # sp-8e2df48e (follow-on to ASK-6247): an agent's own memory notes state rules
        # too, and passed unchecked because in_scope() only knows ~/.claude/projects.
        # ONLY the held_by check runs here: agent notes use a different frontmatter
        # (name/description/metadata), so the as_of/provenance checks below would
        # refuse notes that are shaped correctly for their own store.
        try:
            with open(file_path) as fh:
                agent_text = fh.read()
        except Exception:
            sys.exit(0)
        why = _claim_verdict(agent_text, file_path)
        if why:
            block(why + " (ASK-6247). Add held_by to the frontmatter or body.")
        sys.exit(0)
    if not file_path or not in_scope(file_path):
        sys.exit(0)
    try:
        with open(file_path) as fh:
            content = fh.read()
    except Exception:
        sys.exit(0)  # PostToolUse: file is on disk; unreadable -> nothing to validate
    fm = parse_frontmatter(content)
    if not fm:
        sys.exit(0)  # no frontmatter -> nothing to validate (freshness/other hooks own that)

    if "confidence" in fm:
        raw = fm["confidence"]
        try:
            conf = float(raw)
        except (TypeError, ValueError):
            block(f"confidence {raw!r} is not a number (want a float in [0.0, 1.0])")
        # NaN fails both comparisons below, so reject it explicitly. inf is caught
        # by the range check. (degenerate-case guard; fable-discipline)
        if conf != conf:
            block(f"confidence {raw!r} is NaN (want a real number in [0.0, 1.0])")
        if conf < 0.0 or conf > 1.0:
            block(f"confidence {conf} out of range [0.0, 1.0]")

    if "provenance" in fm:
        prov = fm["provenance"]
        if prov not in PROVENANCE:
            block(
                f"provenance {prov!r} not in enum "
                + str(sorted(PROVENANCE))
            )

    # Supersession shape. Absent fields pass: the pre-existing corpus carries
    # none of them and a gate red on its whole population gets switched off.
    # Cross-FILE checks (does superseded_by resolve to a real memory) are NOT
    # here on purpose -- at write time the successor may not exist yet, and a
    # hook that enforced write ordering would refuse a correct pair of edits.
    # memory-lint.py owns the graph; this owns the shape.
    for err in as_of_errors(fm):
        block(err)

    # ASK-3818 (RCA 696): a directive note names what holds it. The check lives in
    # capability-claim-lint.py so the rule-file lint and this hook share one
    # definition of "held"; two copies would drift the way the provenance enum did.
    why = _claim_verdict(content, file_path)
    if why:
        block(why + " (ASK-3818). Add one to the frontmatter or body.")

    sys.exit(0)


def _claim_verdict(content, file_path):
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "capability_claim_lint",
            str(Path(__file__).resolve().parent / "capability-claim-lint.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception:
        return None  # an instance mid-update without the lint: the other checks still ran
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    return mod.memory_note_verdict(content, root, file_path)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
voice-lint.py: the founder's own writing rules, checked by code.

Pairs with the assaf-voice / founder-voice skill.

EVERY RULE HERE IS HIS OR WAS MEASURED ON HIS WRITING (founder ruling 2026-12-24, ASK-6173:
a style rule the system made up is deleted, never turned into a warning). Deleted that day:
the banned-word list, 33 banned phrases, capital letters, contractions, hedges, sentence
length, single-sentence paragraphs, comma triplets, fragment chains, bold restatement,
emphasis openers, rhetorical questions, and the repeated-opener density count.
RULE_OWNERS below names who made each rule that is left; test_voice_lint_owners.py fails on a
rule with no row and on a row with no owner.

Usage:
    python3 voice-lint.py <file_path>

Exit codes:
    0 = clean, OR only heuristic WARN-class rules fired (printed to stderr,
        non-blocking)
    2 = a deterministic BLOCK-class violation found (PostToolUse hook
        contract, Claude must fix). See WARN_RULES for the warn-only set.

Override:
    Add <!-- voice-lint-skip --> anywhere in the file to bypass entirely.

Scope:
    Only fires on files matching published-content paths. See is_published_path().
"""

import json
import re
import sys
from pathlib import Path

PUBLISHED_PATH_PATTERNS = [
    # q-system canonical content paths (original scope)
    r"q-system/output/articles/.*\.md$",
    r"q-system/marketing/.*\.md$",
    r"q-system/output/.*-post-.*\.md$",
    r"q-system/output/.*-draft-.*\.md$",
    r"q-system/output/linkedin-.*\.md$",
    r"q-system/output/medium-.*\.md$",
    r"q-system/output/substack-.*\.md$",
    # Backstop scope for agent-pipeline content.
    r"agent-pipeline/bus/[^/]+/tl-content\.json$",
    r"agent-pipeline/bus/[^/]+/signals\.json$",
    r"agent-pipeline/bus/[^/]+/signal-outreach\.json$",
    r"agent-pipeline/bus/[^/]+/outreach-queue\.json$",
    r"agent-pipeline/bus/[^/]+/hitlist\.json$",
    r"agent-pipeline/bus/[^/]+/pipeline-followup\.json$",
    r"agent-pipeline/bus/[^/]+/dp-pipeline\.json$",
    # Generic published-content paths (any project, any depth).
    # These catch the typical places non-q-system instances publish from.
    r".*/articles/.*\.md$",
    r".*/blog/.*\.md$",
    r".*/posts/.*\.md$",
    r".*/newsletter/.*\.md$",
    r".*/launch/.*\.md$",
    r".*/outreach/.*\.md$",
    r".*/marketing/.*\.md$",
    r".*/social/.*\.md$",
    r".*/linkedin[^/]*\.md$",
    r".*/twitter[^/]*\.md$",
    r".*/x[-_][^/]*\.md$",
    r".*/medium[^/]*\.md$",
    r".*/substack[^/]*\.md$",
    r".*/email[-_][^/]*\.md$",
    r".*/dm[-_][^/]*\.md$",
    r".*/reply[-_][^/]*\.md$",
    r".*/post[-_][^/]*\.md$",
    r".*/draft[-_][^/]*\.md$",
    r".*[-_]post[-_].*\.md$",
    r".*[-_]draft[-_].*\.md$",
    r".*[-_]reply[-_].*\.md$",
]

SKIP_MARKER = "voice-lint-skip"

#: His phrases, in messages and posts. A widening the system added (a list of single words, a
#: list of stock phrases) is gone: he uses those words, and the lists refused his own writing.
BANNED_PHRASES = [
    "circling back", "just checking in", "following up on my last",
    "the real unlock",
]

# The banned form of this one is a PREFIX, so its tail stays open (ASK-4616): the common
# form is 'just checking into'. The left boundary holds on every phrase.
PREFIX_PHRASES = {
    "just checking in",
}

STAT_PATTERNS = [
    (re.compile(r"\b\d+\s*%"), "percentage figure"),
    (re.compile(r"\b\d+\s+percent\b", re.IGNORECASE), "percentage spelled out"),
    (re.compile(r"\b\d+x\s+(more|better|faster|higher)\b", re.IGNORECASE), "Xx multiplier claim"),
    (re.compile(r"according to (research|the survey|the study|a study)", re.IGNORECASE), "vendor-stat citation"),
    (re.compile(r"(survey|study|research) (found|showed|reported|revealed)", re.IGNORECASE), "vendor-stat citation"),
    (re.compile(r"Stack Overflow Developer Survey", re.IGNORECASE), "Stack Overflow citation"),
    (re.compile(r"Pew Research", re.IGNORECASE), "Pew Research citation"),
    (re.compile(r"McKinsey (says|found|reports|estimates)", re.IGNORECASE), "McKinsey citation"),
    (re.compile(r"HCLTech (says|found|reports)", re.IGNORECASE), "HCLTech citation"),
]

SLASH_COMMAND_RE = re.compile(r"`/q-[a-z][a-z0-9-]*`")
EMDASH_RE = re.compile(r"—")

CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
FRONTMATTER_RE = re.compile(r"^---\s*\n.*?\n---\s*\n", re.DOTALL)
BLOCKQUOTE_RE = re.compile(r"^>\s.*$", re.MULTILINE)

#: Rules that report and do not block. Both are his complaints about one post, not a ruling
#: that a draft may not leave (rule ledger, 2026-12-23).
WARN_RULES = frozenset({"rule-of-three", "stats-citation"})

#: Who made each rule this file can emit. No row, no rule.
RULE_OWNERS = {
    "emdash": "his words: no em dash and no double hyphen",
    "banned-phrase": "his words: four phrases he does not use",
    "slash-command": "his words: no slash commands in published text",
    "stats-citation": "his complaint about statistics in posts, a note",
    "rule-of-three": "his complaint about groups of three, a note",
    "read-error": "not a style rule: the file could not be read",
}

#: Working papers, whatever the file is called. A root cause report named "...-reply-..." was
#: graded as a post, and 15 of 16 stops in 14 days were on files like it (ASK-6173).
_INTERNAL_PARTS = frozenset({
    "rca", "plans", "plan", "scratch", "scratchpad", "memory", "agent-memory", "research",
    "reviews", "handoffs", "audits", ".prd-os"})
_INTERNAL_NAME = re.compile(r"^(?:rca|plan|prd|handoff|review|audit|feedback|project|reference)[-_]")


def is_internal_path(file_path):
    path = Path(str(file_path))
    return (any(part.lower() in _INTERNAL_PARTS for part in path.parts[:-1])
            or bool(_INTERNAL_NAME.match(path.name.lower())))


def is_published_path(file_path):
    path_str = str(file_path)
    if is_internal_path(path_str):
        return False
    for pattern in PUBLISHED_PATH_PATTERNS:
        if re.search(pattern, path_str):
            return True
    return False


def strip_code_for_prose_check(text):
    """Remove code fences, inline code, frontmatter, and blockquotes."""
    text = FRONTMATTER_RE.sub("", text)
    text = CODE_FENCE_RE.sub("", text)
    text = INLINE_CODE_RE.sub("__CODE__", text)
    text = BLOCKQUOTE_RE.sub("", text)
    return text


def find_line_number(text, match_start):
    return text[:match_start].count("\n") + 1


def split_sentences(paragraph):
    parts = re.split(r"(?<=[.!?])\s+", paragraph.strip())
    return [p.strip() for p in parts if p.strip()]


def first_word(sentence):
    match = re.search(r"\b([A-Za-z']+)\b", sentence)
    return match.group(1).lower() if match else None


def word_count(sentence):
    return len(re.findall(r"\b[\w'-]+\b", sentence))


def check_banned_phrases(text):
    violations = []
    prose_text = strip_code_for_prose_check(text).lower()
    for phrase in BANNED_PHRASES:
        # Whole words only (ASK-4608): a bare substring find fired inside longer words and
        # blocked a site deploy. The tail allows a plural, and is open for PREFIX_PHRASES.
        if phrase in PREFIX_PHRASES:
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(phrase))
        else:
            pattern = re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?:e?s)?(?![a-z0-9])")
        for match in pattern.finditer(prose_text):
            line = find_line_number(text, match.start())
            violations.append({"rule": "banned-phrase", "line": line, "detail": f"banned phrase: '{phrase}'"})
    return violations


def check_stats(text):
    violations = []
    prose_text = strip_code_for_prose_check(text)
    for pattern, label in STAT_PATTERNS:
        for match in pattern.finditer(prose_text):
            line = find_line_number(text, match.start())
            violations.append({"rule": "stats-citation", "line": line, "detail": f"{label}: '{match.group()}'"})
    return violations


def check_slash_commands(text):
    violations = []
    for match in SLASH_COMMAND_RE.finditer(text):
        line = find_line_number(text, match.start())
        violations.append({"rule": "slash-command", "line": line, "detail": f"slash command in published content: {match.group()} (use prose form like 'the X skill')"})
    return violations


def check_emdash(text):
    violations = []
    for match in EMDASH_RE.finditer(text):
        line = find_line_number(text, match.start())
        violations.append({"rule": "emdash", "line": line, "detail": "em dash (use comma, period, or hyphen instead)"})
    return violations


def check_rule_of_three(text):
    """Three sentences in a row with the same first word, or three one-noun sentences."""
    violations = []
    prose_text = strip_code_for_prose_check(text)
    paragraphs = prose_text.split("\n\n")
    cursor = 0
    for para in paragraphs:
        para_start = prose_text.find(para, cursor) if para else cursor
        if para_start == -1:
            para_start = cursor
        cursor = para_start + len(para)
        sentences = split_sentences(para)
        for i in range(len(sentences) - 2):
            s1, s2, s3 = sentences[i], sentences[i+1], sentences[i+2]
            w1, w2, w3 = first_word(s1), first_word(s2), first_word(s3)
            if w1 and w1 == w2 == w3:
                line = find_line_number(text, para_start)
                violations.append({
                    "rule": "rule-of-three",
                    "line": line,
                    "detail": f"three consecutive sentences start with '{w1}': '{s1[:40]}...' / '{s2[:40]}...' / '{s3[:40]}...'",
                })
                continue
            words = [word_count(s) for s in (s1, s2, s3)]
            if all(w <= 3 for w in words) and all(s.endswith(".") for s in (s1, s2, s3)):
                line = find_line_number(text, para_start)
                violations.append({
                    "rule": "rule-of-three",
                    "line": line,
                    "detail": f"three consecutive single-noun sentences: '{s1}' / '{s2}' / '{s3}'",
                })
    return violations


def _suppression_decision(file_path):
    """K7: voice_suppressions.py decides; this lint never parses the file itself.

    Returns (decision or None, notes). None means the reader did not load: markers
    then behave as before K7, and the lint SAYS so rather than passing quietly.
    """
    try:
        import importlib.util
        name = "_voice_suppressions_k7"
        module = sys.modules.get(name)
        if module is None:
            target = Path(__file__).resolve().parent / "voice_suppressions.py"
            spec = importlib.util.spec_from_file_location(name, target)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            sys.modules[name] = module
        decision = module.check(file_path)
        return decision, list(decision.notes)
    except Exception as exc:
        return None, [f"voice_suppressions.py did not load ({type(exc).__name__}); "
                      "in-file markers behave as before K7."]


def _lint(file_path):
    """(violations, notes, suppressed). The one body behind lint_file and both modes."""
    try:
        text = Path(file_path).read_text(encoding="utf-8")
    except Exception as e:
        return [{"rule": "read-error", "line": 0, "detail": str(e)}], [], False

    decision, notes = _suppression_decision(file_path)
    if decision is not None and decision.skip:
        return [], notes, True
    if SKIP_MARKER in text:
        if decision is None or not decision.present:
            return [], notes, False
        notes.append(decision.marker_ignored(SKIP_MARKER))
    return _run_checks(text, file_path), notes, False


def lint_file(file_path):
    """Violations only, for library callers. Notes still print: every skip is said."""
    violations, notes, _ = _lint(file_path)
    for note in notes:
        print(f"voice-lint: {note}", file=sys.stderr)
    return violations


def _run_checks(text, file_path):
    all_violations = []
    all_violations.extend(check_emdash(text))
    all_violations.extend(check_banned_phrases(text))
    all_violations.extend(check_stats(text))
    all_violations.extend(check_slash_commands(text))
    all_violations.extend(check_rule_of_three(text))
    return all_violations


def _partition(violations):
    blocking = [v for v in violations if v.get("rule") not in WARN_RULES]
    warnings = [v for v in violations if v.get("rule") in WARN_RULES]
    return blocking, warnings


def format_report(file_path, violations):
    if not violations:
        return ""
    lines = [f"voice-lint: {len(violations)} violation(s) in {file_path}:"]
    violations.sort(key=lambda v: (v["line"], v["rule"]))
    for v in violations:
        lines.append(f"  line {v['line']} [{v['rule']}] {v['detail']}")
    lines.append("")
    lines.append("Fix in place, or add <!-- voice-lint-skip --> to bypass (intentional exception only).")
    return "\n".join(lines)


def hook_mode():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tool_name = payload.get("tool_name", "")
    if tool_name not in ("Edit", "Write", "MultiEdit"):
        sys.exit(0)

    file_path = payload.get("tool_input", {}).get("file_path", "")
    if not file_path:
        sys.exit(0)

    if not is_published_path(file_path):
        sys.exit(0)

    violations, notes, _ = _lint(file_path)
    said = [f"voice-lint: {note}" for note in notes]
    blocking, warnings = _partition(violations)
    if blocking:
        print(format_report(file_path, blocking), file=sys.stderr)
        for line in said:
            print(line, file=sys.stderr)
        sys.exit(2)
    if warnings:
        print(
            "voice-lint (warnings, non-blocking):\n"
            + format_report(file_path, warnings),
            file=sys.stderr,
        )
    if said:
        # On exit 0 stderr reaches nobody; a skip that is not said is a silent bypass.
        for line in said:
            print(line, file=sys.stderr)
        print(_hook_context(said))
    sys.exit(0)


def _hook_context(lines):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                               "additionalContext": "\n".join(lines)}})


def cli_mode(file_path):
    violations, notes, suppressed = _lint(file_path)
    for note in notes:
        print(f"voice-lint: {note}")
    blocking, warnings = _partition(violations)
    if not violations:
        print(f"voice-lint: {'suppressed' if suppressed else 'clean'} ({file_path})")
        sys.exit(0)
    if blocking:
        print(format_report(file_path, blocking))
    if warnings:
        print(
            "voice-lint (warnings, non-blocking):\n"
            + format_report(file_path, warnings)
        )
    sys.exit(2 if blocking else 0)


def fix_mode(file_path):
    """0 with the file untouched, 1 when there is no such file.

    It raised capital letters until 2026-12-24. Capitals are not a rule here any more, so there
    is nothing to repair. The mode stays because callers in other repos run `--fix` before the
    lint and read a non-zero exit as a broken repair step (scar 2026-08-10)."""
    if not Path(file_path).is_file():
        print(f"voice-lint: no such file: {file_path}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 1:
        hook_mode()
    elif len(sys.argv) == 3 and sys.argv[1] == "--fix":
        sys.exit(fix_mode(sys.argv[2]))
    elif len(sys.argv) == 2:
        cli_mode(sys.argv[1])
    else:
        print("Usage: voice-lint.py <file_path>", file=sys.stderr)
        sys.exit(1)

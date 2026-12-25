"""The made-up writing rules stay deleted (ASK-6173).

Founder ruling 2026-12-24: a style rule the system made up is deleted from
code, setting, prompt line and test. This file is the floor for that ruling.
"""
import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "q-system" / ".q-system" / "scripts"
HEADLINE = SCRIPTS / "headline-lint.py"
SUBSTANCE = SCRIPTS / "voice-substance-lint.py"
STOP_GATE = SCRIPTS / "voice-stop-gate.py"
VOICE_LINT = SCRIPTS / "voice-lint.py"
COMPLIANCE = SCRIPTS / "compliance-check.py"
FORMAT_LINT = SCRIPTS / "format-lint.py"
LINKEDIN_FORMAT_LINT = SCRIPTS / "linkedin-format-lint.py"
VOICELOOP = REPO / "plugins" / "kipi-core"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rule_literals(path):
    """Every literal `"rule": "<id>"` value in the file."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if (isinstance(key, ast.Constant) and key.value == "rule"
                    and isinstance(value, ast.Constant)
                    and isinstance(value.value, str)):
                found.add(value.value)
    return found


def _headline_file(tmp_path, title, frontmatter=""):
    path = tmp_path / "q-system" / "output" / "articles" / "post.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frontmatter + f"# {title}\n", encoding="utf-8")
    return path


def _run(script, path):
    return subprocess.run(
        [sys.executable, str(script), str(path)],
        capture_output=True, text=True,
    )


DELETED_HEADLINE_RULES = {
    "banned-title-pattern": "The Ultimate Guide to X",
    "title-hedge": "A title that might work",
    "gratitude-tell": "Excited to share this",
    "title-too-short": "Hi",
    "title-too-long": "A title that runs well past the platform limit " * 4,
    "title-outside-sweet-spot": "A forty character title for the feed",
    "weak-first-seven": "the day it all went bad for us",
}


def test_headline_lint_can_emit_only_title_emdash():
    assert _rule_literals(HEADLINE) == {"title-emdash"}


def test_voice_substance_lint_can_emit_nothing():
    assert _rule_literals(SUBSTANCE) == set()


def test_each_deleted_headline_rule_is_silent_on_its_own_planted_text(tmp_path):
    for rule, title in DELETED_HEADLINE_RULES.items():
        path = _headline_file(tmp_path, title, "---\nplatform: x\n---\n")
        result = _run(HEADLINE, path)
        output = result.stdout + result.stderr
        assert result.returncode == 0, (rule, output)
        assert rule not in output, (rule, output)


def test_the_deleted_substance_rule_is_silent_on_its_own_planted_text(tmp_path):
    path = tmp_path / "draft.md"
    path.write_text(
        ("this is a plain sentence with nothing in it at all and it goes on. " * 7)
        + "\n",
        encoding="utf-8",
    )
    result = _run(SUBSTANCE, path)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "no-substance-anchor" not in output


def test_validate_cold_email_is_deleted():
    sys.path.insert(0, str(REPO / "plugins" / "kipi-core" / "kipi-mcp" / "src"))
    from kipi_mcp.linter import Linter

    assert not hasattr(Linter, "validate_cold_email")


def test_headline_lint_still_exits_2_on_an_em_dash(tmp_path):
    path = _headline_file(tmp_path, "The queue — broke")
    result = _run(HEADLINE, path)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "title-emdash" in result.stdout


def test_slop_shapes_has_no_aphorism_close():
    sys.path.insert(0, str(VOICELOOP))
    from voiceloop import slop_shapes

    names = {name for name, _pattern, _instead in slop_shapes.SHAPES}
    assert "slop-aphorism-close" not in names
    assert "slop-aphorism-close" not in (
        VOICELOOP / "voiceloop" / "slop_shapes.py"
    ).read_text(encoding="utf-8")


def _lint_with_both_formats(tmp_path, body, kind):
    frontmatter = f"---\nkind: {kind}\nsubject: queue\n"
    frontmatter += "---\n"
    path = tmp_path / f"{kind}-draft.md"
    path.write_text(frontmatter + body + "\n", encoding="utf-8")
    return [_run(script, path) for script in (FORMAT_LINT, LINKEDIN_FORMAT_LINT)]


def _compliance_rules(text, item_id):
    module = _load(COMPLIANCE, "compliance_check_ask_6173")
    return {v["rule"] for v in
            module.check_content("signals.json", item_id, text, [], [])}


def test_dm_name_opener_is_flagged_by_compliance_and_both_lints(tmp_path):
    text = "Sarah, your queue post matched the pattern I wrote about."
    assert "voice_dm_starts_with_name" in _compliance_rules(text, "dm_text")
    results = _lint_with_both_formats(tmp_path, text, "dm")
    assert [r.returncode for r in results] == [2, 2], [r.stdout for r in results]
    assert "name-opener" in results[0].stdout
    assert "dm-name-opener" in results[1].stdout


@pytest.mark.parametrize("text", [
    "I read your queue post and the pattern is familiar.",
    "Saw your post and the queue pattern is familiar.",
])
def test_non_name_openers_are_not_flagged(tmp_path, text):
    assert "voice_dm_starts_with_name" not in _compliance_rules(text, "dm_text")
    results = _lint_with_both_formats(tmp_path, text, "dm")
    assert [r.returncode for r in results] == [0, 0], [r.stdout for r in results]


def test_dm_greeting_is_refused_by_both_lints(tmp_path):
    results = _lint_with_both_formats(
        tmp_path, "Hi Sarah, your queue post matched the pattern.", "dm")
    assert [r.returncode for r in results] == [2, 2], [r.stdout for r in results]
    assert "greeting-opener" in results[0].stdout
    assert "dm-greeting-opener" in results[1].stdout


@pytest.mark.parametrize("greeting", ["Hey", "Hi", "Hello", "Hey,", "Hi,", "Hello,", "Dear"])
def test_an_email_may_greet_with_no_field_at_all(tmp_path, greeting):
    # His own habit with clients, and his ruling for a cold email (RULE-2026-09-10-A).
    results = _lint_with_both_formats(
        tmp_path, f"{greeting}{'' if greeting.endswith(',') else ' Sarah,'}\n\nyour queue post matched.", "email")
    assert [r.returncode for r in results] == [0, 0], [r.stdout for r in results]


@pytest.mark.parametrize("body", ["Sarah,\n\nyour queue post matched.", "Sarah, your queue post matched."])
def test_an_email_never_opens_with_only_the_name(tmp_path, body):
    results = _lint_with_both_formats(tmp_path, body, "email")
    assert [r.returncode for r in results] == [2, 2], [r.stdout for r in results]


def test_extract_publishable_takes_only_a_set_off_draft():
    gate = _load(STOP_GATE, "voice_stop_gate_ask_6173")
    chat = (
        "The change is ready to post once CI passes, but I am still working "
        "on the failing test."
    )
    assert gate.extract_publishable(chat) == ""

    fenced = (
        "Here's the LinkedIn post:\n\n```draft\n"
        "The audit found the gate green and the test never ran.\n"
        "```\n"
    )
    assert gate.extract_publishable(fenced) == (
        "The audit found the gate green and the test never ran."
    )

    quoted = (
        "Here's the LinkedIn post:\n\n"
        "> The audit found the gate green and the test never ran.\n"
    )
    assert gate.extract_publishable(quoted) == (
        "The audit found the gate green and the test never ran."
    )

    for section in (
        "Here's the LinkedIn post:\n\n=== DRAFT ===\n"
        "The audit found the gate green and the test never ran.\n"
        "=== ROUTE RECEIPT ===\n{}\n",
        "Result from the lane.\n\n=== DRAFT ===\n"
        "The audit found the gate green and the test never ran.\n"
        "=== ROUTE RECEIPT ===\n{}\n",
    ):
        assert gate.extract_publishable(section) == (
            "The audit found the gate green and the test never ran."
        )


@pytest.mark.parametrize("info", [
    "", "text", "markdown", "md", "draft", "linkedin", "post",
])
def test_an_untagged_or_prose_tagged_fence_is_a_draft(info):
    gate = _load(STOP_GATE, "stop_gate_draft_fence")
    assert gate._is_draft_fence(info) is True


@pytest.mark.parametrize("info", [
    "bash", "sh title=x", "console", "python", "json", "Bash",
])
def test_a_machine_tagged_fence_is_not_a_draft(info):
    gate = _load(STOP_GATE, "stop_gate_machine_fence")
    assert gate._is_draft_fence(info) is False


def test_publishable_lintable_and_setoff_use_the_same_fence_rule():
    gate = _load(STOP_GATE, "stop_gate_one_fence_rule")
    body = "The audit found the gate green and the test never ran."
    for info in ("", "text", "draft", "linkedin"):
        message = f"Here's the LinkedIn post:\n\n```{info}\n{body}\n```\n"
        assert gate.extract_publishable(message) == body
        assert gate.extract_lintable(message) == body
        assert gate.extract_setoff_draft(message) == body
    for info in ("bash", "json", "Bash"):
        message = f"Here's the LinkedIn post:\n\n```{info}\n{body}\n```\n"
        assert gate.extract_publishable(message) == ""
        assert gate.extract_lintable(message) == ""
        assert gate.extract_setoff_draft(message) == ""


@pytest.mark.parametrize("intro, is_draft", [
    ("Copy-paste this repair command:", False),
    ("Copy-paste this into a terminal:", False),
    ("Copy-paste this into LinkedIn:", True),
    ("Copy-paste this reply:", True),
    ("Copy-paste ready:", True),
])
def test_copy_paste_alone_is_not_a_publish_word(intro, is_draft):
    gate = _load(STOP_GATE, "stop_gate_copy_paste")
    message = f"{intro}\n\n```\n{COMMAND_DRAFT}\n```\n"
    for read in (gate.extract_publishable, gate.extract_lintable):
        assert bool(read(message)) is is_draft, (intro, read.__name__)


def test_command_text_proof_helpers_are_deleted():
    source = STOP_GATE.read_text(encoding="utf-8")
    for name in (
        "_is_machine_text", "_MACHINE_COMMANDS", "_PLAIN_WORDS", "_SUBCOMMANDS",
        "_joined_machine_lines", "_unquoted", "_is_proven_command",
        "_is_proven_log_line", "_CONTINUATION_END", "_CONTINUATION_START",
        "_TRACEBACK_PREFIX", "_LOG_PREFIXES", "_LOG_ERROR_RE", "_LOG_SENTENCE_RE",
        "_COMMAND_SENTENCE_RE", "_WHOLE_QUOTE_RE", "_DOT_NAME_RE",
        "_LOG_EVIDENCE_RE", "skip_machine",
    ):
        assert name not in source, name
    assert "import shlex" not in source


def _run_real_stop_hook(tmp_path, message, narrow):
    scripts = tmp_path / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "voice-stop-gate.py").write_bytes(STOP_GATE.read_bytes())
    (scripts / "voice-lint.py").write_bytes(VOICE_LINT.read_bytes())
    (scripts / "voice-substance-lint.py").write_text(
        "import sys\nsys.exit(0)\n", encoding="utf-8")
    data = scripts.parent / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "voice-scope-lint.json").write_text(
        json.dumps({"narrow": narrow}), encoding="utf-8")

    def record(role, text):
        return {"type": role, "isSidechain": False, "userType": "external",
                "message": {"role": role,
                            "content": [{"type": "text", "text": text}]}}

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(record(role, text)) for role, text in (
        ("user", "write a linkedin post"),
        ("assistant", message),
    )) + "\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(scripts / "voice-stop-gate.py")],
        input=json.dumps({"transcript_path": str(transcript)}),
        capture_output=True, text=True, timeout=60,
    )


COMMAND_DRAFT = (
    "git push failed \u2014 retry tomorrow after another broken deploy "
    "left main behind again"
)


@pytest.mark.parametrize("narrow", (True, False))
def test_real_stop_event_holds_an_untagged_command_fence(tmp_path, narrow):
    assert len(COMMAND_DRAFT.encode("utf-8")) > 80
    message = f"Here's the LinkedIn post:\n\n```\n{COMMAND_DRAFT}\n```\n"
    result = _run_real_stop_hook(tmp_path, message, narrow)
    assert result.returncode == 2, result.stdout + result.stderr


@pytest.mark.parametrize("narrow", (True, False))
def test_real_stop_event_skips_the_same_text_in_a_bash_fence(tmp_path, narrow):
    message = f"Here's the LinkedIn post:\n\n```bash\n{COMMAND_DRAFT}\n```\n"
    result = _run_real_stop_hook(tmp_path, message, narrow)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("narrow", (True, False))
def test_real_stop_event_passes_a_clean_untagged_draft(tmp_path, narrow):
    body = (
        "The deploy failed again this morning, and I am checking the logs "
        "before I send anything else to anyone."
    )
    assert len(body.encode("utf-8")) > 80
    message = f"Here's the LinkedIn post:\n\n```\n{body}\n```\n"
    result = _run_real_stop_hook(tmp_path, message, narrow)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("narrow", (True, False))
def test_real_stop_event_holds_an_untagged_git_command_that_used_to_skip(
        tmp_path, narrow):
    # Accepted on purpose: only a language tag skips a fence now.
    body = (
        "git commit -m 'the real unlock' && git push origin main "
        "&& git log --oneline -5 && git status --short"
    )
    assert len(body.encode("utf-8")) > 80
    message = f"Here's the LinkedIn post:\n\n```\n{body}\n```\n"
    result = _run_real_stop_hook(tmp_path, message, narrow)
    assert result.returncode == 2, result.stdout + result.stderr


PROMPT_ROOTS = (
    "plugins/kipi-core/skills",
    "plugins/kipi-core/commands",
    "q-system/marketing",
    "q-system/.q-system/agent-pipeline",
)

#: The deleted list: the BANNED_WORDS and BANNED_PHRASES that origin/main carried,
#: without his four phrases, plus the stock openers "excited to announce",
#: "thrilled to" and "in today's".
DELETED_WORDS = (
    'a few things to flag', 'additionally', 'at a high level', 'bolster',
    'comprehensive', 'consistently', 'cornerstone', 'crucial',
    'cutting-edge', 'delve', 'effectively', 'efficiently',
    'embark', 'empower', 'enduring', 'excited to announce',
    'excited to share', 'furthermore', 'game changer', 'game-changer',
    'garner', 'generally speaking', 'great question', 'groundbreaking',
    'here is where each one stands', "here's where each one stands", 'hope this helps', 'humbled',
    'in conclusion', "in today's", 'innovative', 'intricate',
    'it is worth mentioning', 'it is worth noting', "it's crucial to note", "it's important to note",
    "it's worth mentioning", "it's worth noting", "let's dive in", "let's explore",
    "let's face it", "let's unpack", 'leverage', 'linchpin',
    'meticulous', 'meticulously', 'moreover', 'net net',
    'net-net', 'nuanced', 'one flag', 'one thing you should know',
    'optimize', 'paradigm', 'pivotal', 'proud to say',
    'quick flag', 'revolutionize', 'seamlessly', 'showcase',
    'spearhead', 'strategically', 'streamline', 'synergy',
    'tapestry', 'testament', 'that said', 'this is where',
    'thrilled', 'thrilled to', 'to sum up', 'transformative',
    'underscore', 'unlock', 'unparalleled', 'unwavering',
    'utilize', 'vibrant', 'vital', 'wanted to flag',
    'with that in mind', 'worth highlighting',
)

#: A quote is a straight single quote around a phrase, not an apostrophe inside a
#: word. The single-quoted shape therefore allows "let's" inside its own text.
_SINGLE_QUOTED = (
    r"(?<![A-Za-z])'(?:[^'\n]|(?<=[A-Za-z])'(?=[A-Za-z]))*'(?![A-Za-z])"
)
_QUOTED = (
    rf'(?:"[^"\n]*"|{_SINGLE_QUOTED}|\u201c[^\u201d\n]*\u201d|'
    rf'\u2018[^\u2019\n]*\u2019)'
)
_NEGATION = (
    r"(?:\bno\b|\bnot\b|\bnever\b|\bavoid\b|\bdo(?:es)?n['\u2019]t\b|\bdo(?:es)?\s+not\b|"
    r"\bban(?:ned)?\b|\bwithout\b|\bNOT:)"
)


def _deleted_word_mention_source():
    entries = "|".join(
        re.escape(word) for word in sorted(DELETED_WORDS, key=len, reverse=True))
    entry = rf"(?<![\w])(?:{entries})(?![\w])"
    double = rf'"[^"\n]*{entry}[^"\n]*"'
    single = (
        rf"(?<![A-Za-z])'(?:[^'\n]|(?<=[A-Za-z])'(?=[A-Za-z]))*?"
        rf"{entry}(?:[^'\n]|(?<=[A-Za-z])'(?=[A-Za-z]))*'(?![A-Za-z])"
    )
    curly_double = rf"\u201c[^\u201d\n]*{entry}[^\u201d\n]*\u201d"
    curly_single = rf"\u2018[^\u2019\n]*{entry}[^\u2019\n]*\u2019"
    return (
        rf"^(?=[^\n]*{_NEGATION})(?=[^\n]*(?:{double}|{single}|"
        rf"{curly_double}|{curly_single}))"
    )


#: A limit on a whole comment, email or message (for example "Max 3 sentences")
#: is the size of a format, not a deleted rule, so none of these patterns matches it.
DELETED_RULES = {
    "word bans": re.compile(
        r'banned (?:ai )?words?|no ai words|ai filler|words to avoid|' +
        r'"leverage,"|"delve,"|' +
        r"(?:avoid|never use|don't use|do not use)[^.]{0,40}\b" +
        r"(?:leverage|delve|utilize|robust|seamless|comprehensive|crucial)\b|" +
        _deleted_word_mention_source(),
        re.I,
    ),
    "say this, not that": re.compile(
        rf"{_QUOTED}[^.\n]{{0,80}}?\b(?:not|instead of)\b[^.\n]{{0,80}}?{_QUOTED}"
        rf"|\bsignature\s+(?:words?|phrases?)\b",
        re.I,
    ),
    "fillers, passive voice, adverbs": re.compile(
        r"\bfiller\s+(?:words?|phrases?|language)\b|\bpassive voice\b|"
        r"\bactive voice\b|\badverbs?\b",
        re.I,
    ),
    "hedges": re.compile(
        r'no hedging|uses hedging|' +
        r"(?:avoid|never|cut|remove|zero|don't|do not)[^.]{0,25}hedg|" +
        r"hedg|careful words?",
        re.I,
    ),
    "capitals": re.compile(
        r'capitals?|capitali[sz]|' +
        r'(?:proper|normal|correct|real|standard) (?:caps|casing|case)|' +
        r'upper-?case|lower-?case|title case|sentence[- ]case|' +
        r'published and client-facing writing uses correct',
        re.I,
    ),
    "contractions": re.compile(r'contractions?', re.I),
    "openers": re.compile(
        r'\bfurthermore\b|\bmoreover\b|'
        r'\btransition(?:al)?\s+(?:words?|openers?)\b',
        re.I,
    ),
    "sentence length": re.compile(
        r'short(?:er)? sentences?|words average|average \d+-\d+ words|' +
        r'one idea per sentence|sentence length|vary[^.]{0,20}sentence|' +
        r'uniform length|same length|sentence (?:variety|rhythm)|' +
        r'short lines?|short bursts?|staccato',
        re.I,
    ),
    "paragraph length": re.compile(
        r'short(?:er)? paragraphs?|paragraphs?:? ?\(?\d-\d sentences|' +
        r'\d-\d sentences each|white ?space is|walls? of text|' +
        r'(?:single|one)-sentence paragraph|one-line paragraphs?',
        re.I,
    ),
    "groups of three": re.compile(
        r'rule[- ]of[- ]three|groups? of three|triplets?|lists? of three|'
        r'three things in a row',
        re.I,
    ),
    "fragments": re.compile(r'\bfragments?\b', re.I),
    "bold and emphasis": re.compile(
        r'bold (?:text|restate\w*|repeat\w*|summary)|emphasis opener|'
        r'opens? with emphasis',
        re.I,
    ),
    "rhetorical questions": re.compile(
        r'rhetorical|question that is answered|answers? its own question',
        re.I,
    ),
    "sentence shapes as a ban": re.compile(
        r'(?:no|never|avoid|ban)[^.]{0,40}(?:is where|exactly where|'
        r'the one that|the real question|hyphenated|aphoris\w*|sayings?\b)',
        re.I,
    ),
    "problem and fix list": re.compile(
        r'substance[- ]anchor|problem word|'
        r'(?:names?|state) a problem and a fix',
        re.I,
    ),
    "model questions": re.compile(
        r'first person|\bscene\b|scene-setting|big vendors?|'
        r'voice (?:moves?|archetypes?)|the (?:witness|namer|tester)\b|'
        r'attacker-aware defender|who is exposed|costs? the reader|'
        r'strongest[^.]{0,40}first (?:200|210)|'
        r'paragraph[^.]{0,40}stands? alone',
        re.I,
    ),
}
ALLOWED = {
    ("plugins/kipi-core/skills/founder-voice/SKILL.md",
     "There is no list of banned words"):
        "denies the deleted rules; it does not teach them",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Israelis don't soften, hedge"):
        "describes Israeli directness; it is not a hedge rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Shorter sentences come from thinking in a language"):
        "describes how he writes; it is not a length rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "**Short paragraphs.** Not a style choice"):
        "describes how ADHD shapes his writing; it is not a paragraph rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Short paragraphs and short sentences dominate his writing"):
        "describes his writing after ASK-6173; it is not an order",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "An email to a client uses normal capitals"):
        "his own July client-email register rule; it stays",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "below (short sentences, ESL directness)"):
        "describes his register; it is not a sentence-length order",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "An email to a client gets normal capitals"):
        "his own July client-email register rule; it stays",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "A single short sentence after a longer explanation."):
        "describes a rhythm pattern in his writing; it is not an order",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Short sentences, sharp contrasts"):
        "describes his writing; it is not a length rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "declarative, no hedging"):
        "a comment on a real sample; it is not a hedge rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "Three short sentences building the case"):
        "a comment on a real sample; it is not a length rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "short sentence that drops like a verdict"):
        "a comment on a real sample; it is not a length rule",
    ("plugins/kipi-core/skills/linkedin-brand/SKILL.md",
     "no rule on capitals, fillers"):
        "denies the deleted rules; it does not teach them",
}


ALLOWED.update({
    ("plugins/kipi-core/commands/rca-check.md",
     "for f in $(find . -type f"):
        "a shell command, not a prose substitution rule",
    ("plugins/kipi-core/skills/audhd-executive-function/SKILL.md",
     '"Carried forward from yesterday" not "this is overdue"'):
        "a gentler framing example, not a deleted rule",
    ("plugins/kipi-core/skills/audhd-executive-function/SKILL.md",
     '"You could..." not "you need to..."'):
        "a gentler phrasing example, not a deleted rule",
    ("plugins/kipi-core/skills/audhd-executive-function/SKILL.md",
     '"sharing expertise" not "asking for something"'):
        "an outreach framing example, not a deleted rule",
    ("plugins/kipi-core/skills/audhd-executive-function/references/research.md",
     'Progress as "3 of 7 done" not "incomplete."'):
        "a progress wording example, not a deleted rule",
    ("plugins/kipi-core/skills/deck-ai/SKILL.md",
     "Use the underlying physical scene instead."):
        "visual prompt guidance, not a voice model question",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "## The 5 Voice Archetypes"):
        "describes his old published pieces; no draft must use one",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "### 1. The Witness"):
        "an archetype description, not a question a draft must answer",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "The witness voice creates authority."):
        "describes an old piece; it is not a model requirement",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "### 2. The Namer"):
        "an archetype description, not a question a draft must answer",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "The namer voice makes vague frustration concrete."):
        "describes an old piece; it is not a model requirement",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "### 4. The Attacker-Aware Defender"):
        "an archetype description, not a question a draft must answer",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "### 5. The Tester"):
        "an archetype description, not a question a draft must answer",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "### Coined vocabulary (extends The Namer)"):
        "describes an old piece; it is not a model requirement",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     '("see to be" instead of "seems to be")'):
        "describes his ESL texture; it is not a phrase rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     '"I argue" and "I suggest" are position markers, not hedges.'):
        "denies a hedge rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     '"This is broken" instead of "there may be opportunities for improvement."'):
        "describes blunt delivery; it is not a phrase rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "drafted entirely in lowercase"):
        "the scar of a register error, not a capital rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "uneven capitals are his voice and stay"):
        "denies a capital rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "> capitals."):
        "denies a code check for capitals",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "**Short bursts.** Brief, direct messages"):
        "describes conversational messages; it is not a length rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     '"provide me with X" not "Hey, could you maybe help me with X?"'):
        "describes direct conversational style; it is not a phrase rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "native English speakers often hedge away from."):
        "describes ESL directness; it is not a hedge rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Instinct is to strip out filler language"):
        "describes his anti-corporate instinct; it is not a filler rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Multiple short lines building momentum"):
        "describes a rhythm in real writing; it is not a length rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "- More descriptive, more scene-setting"):
        "describes personal storytelling mode; it is not an order",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "clipped fragments"):
        "describes a deadpan sample; it is not a fragment rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Confident but hedged:"):
        "a measured speech fingerprint; it is not a hedge rule",
    ("plugins/kipi-core/skills/founder-voice/references/voice-dna.md",
     "Fillers [SPOKEN-ONLY]:"):
        "a measured speech fingerprint; it is not a filler rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     'lowercase "unfortunately"'):
        "describes a real sample; it is not a capital rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     '("see to be" instead of "seems to be")'):
        "a comment on a real sample; it is not a phrase rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "More adjectives, more scene-setting."):
        "a comment on a real sample; it is not a model requirement",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     '"I have been in too many rooms" - the witness.'):
        "a comment on a real sample; it is not a model requirement",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "### The witness line"):
        "a real-sample section, not a voice model requirement",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "Ultra-short lines."):
        "a comment on a real sample; it is not a length rule",
    ("plugins/kipi-core/skills/founder-voice/references/writing-samples.md",
     "Distilled, declarative, short lines"):
        "describes a real sample; it is not a length rule",
    ("plugins/kipi-core/skills/headline-engineering/references/headline-templates.md",
     "The witness moment"):
        "a title shape measured on real posts; not a voice model question",
    ("plugins/kipi-core/skills/learn-from-correction/references/principle-vs-rule.md",
     "a short reply that hedges across three"):
        "an example of a principle, not a hedge rule",
    ("plugins/kipi-core/skills/learn-from-correction/references/principle-vs-rule.md",
     "named filler phrases that are always forbidden"):
        "an example of a deterministic rule, not a filler-language ban",
    ("plugins/kipi-core/skills/linkedin-brand/references/playbook.md",
     "Three things in a row is a note, not a stop."):
        "describes a note-only check; it does not ban groups of three",
    ("plugins/kipi-core/skills/linkedin-brand/references/summary-frameworks.md",
     "- First person. Never third person."):
        "the format of a LinkedIn profile text, not a model rule",
    ("plugins/kipi-core/skills/rca/references/rca-template.md",
     'The "what broke", not the "why it was allowed".'):
        "an RCA question, not a writing rule",
    ("q-system/.q-system/agent-pipeline/agents/01-crm-pull.md",
     'Filter: Stage NOT "Passed" and NOT "Closed Lost"'):
        "a CRM filter, not a prose rule",
    ("q-system/.q-system/agent-pipeline/agents/01-notion-pull.md",
     'Filter: Stage NOT "Passed" and NOT "Closed Lost"'):
        "a CRM filter, not a prose rule",
    ("q-system/.q-system/agent-pipeline/agents/01-vc-pipeline-pull.md",
     "Filter to entries where"):
        "a CRM filter, not a prose rule",
    ("q-system/.q-system/agent-pipeline/agents/06-client-deliverables.md",
     '"This is coming up" not "This is overdue and you dropped it"'):
        "a client-tone example, not a deleted rule",
    ("q-system/.q-system/agent-pipeline/agents/06-sycophancy-audit.md",
     '"the system might be doing X" not "you are doing X."'):
        "an audit tone example, not a deleted rule",
    ("q-system/.q-system/agent-pipeline/agents/07-synthesize.md",
     '"the system might be filtering" not "you\'re rubber-stamping."'):
        "a synthesis tone example, not a deleted rule",
    ("q-system/marketing/templates/investor-update.md",
     '"3 design partners" not "growing traction."'):
        "a concrete wording example, not a deleted phrase rule",
    ("q-system/marketing/templates/investor-update.md",
     '"Would you intro me to [Name] at [Company]?" not "Let me know if you know anyone."'):
        "a specific-ask example, not a deleted rule",
})

_BAN_HEADING = re.compile(
    r"anti-?patterns?|\bnever\b|\bavoid\b|\bban(?:ned)?\b|do(?:es)?n['\u2019]t\b|\bdo not\b", re.I)
_BANNED_ENTRY = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w) for w in DELETED_WORDS) + r")(?!\w)", re.I)


def _prompt_files():
    return sorted(path for root in PROMPT_ROOTS
                  for path in (REPO / root).rglob("*.md"))


def _scan_deleted_rules(files):
    hits = []
    for path in files:
        try:
            name = path.relative_to(REPO).as_posix()
        except ValueError:
            name = str(path)
        banned_under = []  # levels of the open "never write" headings
        for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            heading = re.match(r"(#+)\s", line)
            if heading:
                level = len(heading.group(1))
                banned_under = [n for n in banned_under if n < level]
                if _BAN_HEADING.search(line):
                    banned_under.append(level)
            # A list under "Never write like this" bans each entry with no "never" of its
            # own; reading line by line missed one in writing-samples.md (PR #1734).
            banned_entry = bool(banned_under and not heading and _BANNED_ENTRY.search(line))
            for rule, pattern in DELETED_RULES.items():
                if pattern.search(line) or (banned_entry and rule == "word bans"):
                    hits.append((name, lineno, rule, line))
    return hits


def _allowances_for(path, line):
    return [entry for entry in ALLOWED if entry[0] == path and entry[1] in line]


def test_no_prompt_teaches_a_deleted_rule():
    allowed_seen = set()
    problems = []
    for path, lineno, rule, line in _scan_deleted_rules(_prompt_files()):
        allowances = _allowances_for(path, line)
        if allowances:
            allowed_seen.update(allowances)
            continue
        problems.append(f"{path}:{lineno}: {rule}")
    stale = [f"{path}: {fragment!r}: {ALLOWED[(path, fragment)]}"
             for path, fragment in ALLOWED if (path, fragment) not in allowed_seen]
    assert not problems, "deleted rules taught:\n" + "\n".join(problems)
    assert not stale, "stale ALLOWED entries:\n" + "\n".join(stale)


def test_the_scan_finds_one_planted_sentence_per_deleted_rule(tmp_path):
    planted = tmp_path / "planted"
    planted.mkdir()
    sentences = [
        ("word bans", "Never use leverage in a post."),
        ("word bans", 'Never write "delve" in a post.'),
        ("say this, not that", 'Use "the queue" not "the dashboard".'),
        ("fillers, passive voice, adverbs", "Avoid passive voice in this draft."),
        ("hedges", "No hedging in this draft."),
        ("capitals", "Use proper capitals here."),
        ("capitals", "Use proper caps here."),
        ("contractions", "Avoid contractions in client copy."),
        ("openers", "Furthermore is a banned opener."),
        ("openers", "Avoid transition words in this draft."),
        ("sentence length", "Keep short sentences in the draft."),
        ("paragraph length", "Write short paragraphs for the feed."),
        ("groups of three", "Never use the rule-of-three in a list."),
        ("fragments", "No fragments in this draft."),
        ("bold and emphasis", "No bold text in this draft."),
        ("rhetorical questions", "No rhetorical questions in this draft."),
        ("sentence shapes as a ban",
         "Never write the shape that says this is where it ends."),
        ("problem and fix list", "State a problem and a fix in this draft."),
        ("model questions", "Do not require first person in this draft."),
    ]
    assert {rule for rule, _sentence in sentences} == set(DELETED_RULES)
    for rule, sentence in sentences:
        path = planted / "planted.md"
        path.write_text(sentence + "\n", encoding="utf-8")
        found = {hit[2] for hit in _scan_deleted_rules([path])}
        assert rule in found, (rule, sentence, found)


def test_a_list_under_a_never_write_heading_is_a_ban(tmp_path):
    page = tmp_path / "samples.md"
    page.write_text(
        "## Things he would never write\n\n### From an old post\n\n> \"I am thrilled to share\"\n\n"
        "## His own posts\n\n> \"I leverage what is there\"\n", encoding="utf-8")
    assert [(hit[1], hit[2]) for hit in _scan_deleted_rules([page])] == [(5, "word bans")]
    page.write_text('He doesn\'t do "humbled."\n', encoding="utf-8")
    assert [hit[2] for hit in _scan_deleted_rules([page])] == ["word bans"]


def test_the_real_scan_reads_every_prompt_markdown_file():
    files = _prompt_files()
    names = {path.name for path in files}
    assert len(files) > 60, len(files)
    assert {"SKILL.md", "writing-samples.md", "brand-voice.md"} <= names
    _scan_deleted_rules(files)


def _repair_cli(tmp_path, line):
    post = tmp_path / "post.md"
    post.write_text(line + "\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(VOICELOOP / "voiceloop" / "post_repair.py"), str(post),
         str(SCRIPTS / "voice-lint.py")], capture_output=True, text=True)


def test_the_repair_command_prints_a_statistic_as_a_note_and_still_stops_his_phrase(tmp_path):
    note = _repair_cli(tmp_path, "McKinsey says 70% of them fail.")
    assert note.returncode == 0 and "note: percentage figure" in note.stdout, note.stdout
    stop = _repair_cli(tmp_path, "Just checking in.")
    assert stop.returncode == 1, stop.stdout

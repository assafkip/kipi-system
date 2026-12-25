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


def test_compliance_check_has_no_dm_name_rule():
    source = (SCRIPTS / "compliance-check.py").read_text(encoding="utf-8")
    assert "voice_dm_starts_with_name" not in source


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

    for body in (
        '{"surface": "x", "status": "ok"}',
        '["a", "b"]',
        "cd ~/repo && python3 script.py",
        "git commit -m fix",
        "cat log.txt | grep error",
        "echo $(date)",
        "Traceback (most recent call last):\n  File \"x.py\", line 1",
        "error: build failed",
    ):
        machine = f"Here's the LinkedIn post:\n\n```\n{body}\n```\n"
        assert gate.extract_publishable(machine) == "", body

    prose = (
        "Here's the LinkedIn post:\n\n```\n"
        "the git history shows sudo access in the log\n"
        "```\n"
    )
    assert gate.extract_publishable(prose) == (
        "the git history shows sudo access in the log"
    )


def test_the_narrowed_lint_skips_a_shell_command_and_still_reads_a_draft():
    gate = _load(STOP_GATE, "stop_gate_narrow")
    frame = "Here's the LinkedIn post:\n\n```\n%s\n```\n"
    command = frame % "git commit -m 'the real unlock' && git push origin main"
    assert gate.extract_lintable(command) == ""
    assert gate.extract_lintable(frame % "the real unlock is the queue") == "the real unlock is the queue"
    # the authorship reporter reads the fence as before
    assert "git commit" in gate.extract_setoff_draft(command)


MACHINE_DRAFTS = (
    "git is where work disappears. ./bin/rebuild hides it.",
    "make it boring && ship it.",
    "find your own voice -- then use ./tools",
    "git status\nThe real unlock is the queue.",
    "cat log.txt | grep error\n\nWe never read the log.",
    "error: we hid it. The real unlock is the queue.",
    "ERROR is a word nobody reads",
    "echo 'open quote",
    "curl culture rewards /speed over care, always",
    "notacommand status",
    "git commit -m x. Now",
    "git foo",
    "find what's broken. The real unlock is the team's queue.",
    "find what's next -- the team's way",
    "error: the real unlock is the queue",
    "git And I disagree -- often",
)

PROVEN_MACHINE_TEXT = (
    '{"surface": "x", "status": "ok"}',
    '["a", "b"]',
    "cd ~/repo && python3 script.py",
    "git commit -m fix",
    "cat log.txt | grep error",
    "echo $(date)",
    "Traceback (most recent call last):\n  File \"x.py\", line 1",
    "error: build failed",
    "git commit -m 'the real unlock' && git push origin main",
    "git add . \\\n  && git commit -m \"x\"",
    "$ npm run build",
    "cat a.txt |\n  grep b",
    "Traceback (most recent call last):\n  File \"x.py\", line 1\nValueError: bad",
    "git status",
    "ls /tmp",
    "cat log.txt",
    "echo -n hi",
    "echo 'hello world'",
    "git commit -m \"what's new in the team's log\"",
)


def test_a_draft_is_not_machine_text():
    gate = _load(STOP_GATE, "stop_gate_machine_drafts")
    for body in MACHINE_DRAFTS:
        assert gate._is_machine_text(body) is False, body


def test_proven_machine_text_is_machine_text():
    gate = _load(STOP_GATE, "stop_gate_machine_proven")
    for body in PROVEN_MACHINE_TEXT:
        assert gate._is_machine_text(body) is True, body


def _run_real_stop_hook(tmp_path, message, narrow):
    scripts = tmp_path / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "voice-stop-gate.py").write_bytes(STOP_GATE.read_bytes())
    (scripts / "voice-lint.py").write_text(
        "import sys\n"
        "body = open(sys.argv[1], encoding='utf-8').read()\n"
        "sys.exit(2 if 'the real unlock' in body.lower() else 0)\n",
        encoding="utf-8",
    )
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


@pytest.mark.parametrize("narrow", (True, False))
def test_real_stop_event_holds_a_fence_that_only_looks_like_a_command(tmp_path, narrow):
    message = ("Here's the LinkedIn post:\n\n```\n"
               "git is where work disappears. ./bin/rebuild hides it. "
               "The real unlock is the queue.\n```\n")
    result = _run_real_stop_hook(tmp_path, message, narrow)
    assert result.returncode == 2, result.stdout + result.stderr


@pytest.mark.parametrize("narrow", (True, False))
def test_real_stop_event_skips_a_proven_command_fence(tmp_path, narrow):
    message = ("Here's the LinkedIn post:\n\n```\n"
               # over the gate's 80-byte floor, or the hook passes it unread
               "git commit -m 'the real unlock' && git push origin main "
               "&& git log --oneline -5 && git status --short\n```\n")
    result = _run_real_stop_hook(tmp_path, message, narrow)
    assert result.returncode == 0, result.stdout + result.stderr


PROMPT_ROOTS = (
    "plugins/kipi-core/skills",
    "plugins/kipi-core/commands",
    "q-system/marketing",
    "q-system/.q-system/agent-pipeline",
)

#: A limit on a whole comment, email or message (for example "Max 3 sentences")
#: is the size of a format, not a deleted rule, so none of these patterns matches it.
DELETED_RULES = {
    "word bans": re.compile(
        r'banned (?:ai )?words?|no ai words|ai filler|words to avoid|'
        r'"leverage,"|"delve,"|'
        r"(?:avoid|never use|don't use|do not use)[^.]{0,40}\b"
        r"(?:leverage|delve|utilize|robust|seamless|comprehensive|crucial)\b",
        re.I,
    ),
    "hedges": re.compile(
        r'no hedging|uses hedging|'
        r"(?:avoid|never|cut|remove|zero|don't|do not)[^.]{0,25}hedg",
        re.I,
    ),
    "capitals": re.compile(
        r'capitali[sz]|(?:normal|proper|correct|real) capitals|'
        r'sentence[- ]case|published and client-facing writing uses correct',
        re.I,
    ),
    "contractions": re.compile(r'contractions?', re.I),
    "sentence length": re.compile(
        r'short(?:er)? sentences?|words average|average \d+-\d+ words|'
        r'one idea per sentence|sentence length|vary[^.]{0,20}sentence',
        re.I,
    ),
    "paragraph length": re.compile(
        r'short(?:er)? paragraphs?|paragraphs?:? ?\(?\d-\d sentences|'
        r'\d-\d sentences each|white ?space is|walls? of text|'
        r'(?:single|one)-sentence paragraph',
        re.I,
    ),
    "groups of three": re.compile(
        r'(?:zero|no|never|avoid|write|ban\w*)[^.]{0,30}'
        r'(?:rule[- ]of[- ]three|groups? of three|triplets?|lists? of three)',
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
        for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            for rule, pattern in DELETED_RULES.items():
                if pattern.search(line):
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
    sentences = {
        "word bans": "Never use leverage in a post.",
        "hedges": "No hedging in this draft.",
        "capitals": "Use proper capitals here.",
        "contractions": "Avoid contractions in client copy.",
        "sentence length": "Keep short sentences in the draft.",
        "paragraph length": "Write short paragraphs for the feed.",
        "groups of three": "Never use the rule-of-three in a list.",
    }
    (planted / "planted.md").write_text(
        "\n".join(sentences.values()) + "\n", encoding="utf-8")
    found = {rule for _path, _lineno, rule, _line
             in _scan_deleted_rules(sorted(planted.rglob("*.md")))}
    assert found == set(DELETED_RULES)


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

"""The made-up writing rules stay deleted (ASK-6173).

Founder ruling 2026-12-24: a style rule the system made up is deleted from
code, setting, prompt line and test. This file is the floor for that ruling.
"""
import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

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


def test_plugin_version_is_1_13_155():
    import json

    manifest = VOICELOOP / ".claude-plugin" / "plugin.json"
    assert json.loads(manifest.read_text(encoding="utf-8"))["version"] == "1.13.155"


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


#: Prompt files a writer agent reads. The word and hedge bans were copied into each one, so
#: deleting the linter rule alone left agents rewriting text the linter accepts (PR #1734).
PROMPT_FILES = sorted(
    list((REPO / "q-system" / ".q-system" / "agent-pipeline" / "agents").glob("*.md"))
    + list((REPO / "plugins" / "kipi-core" / "skills" / "headline-engineering").rglob("*.md"))
    + list((REPO / "plugins" / "kipi-core" / "skills" / "linkedin-brand").rglob("*.md"))
    + list((REPO / "plugins" / "kipi-core" / "skills" / "founder-voice").rglob("*.md"))
    + list((REPO / "q-system" / "marketing").rglob("*.md")))
#: The samples file comments on his old posts; a comment on a sample is not an instruction.
PROMPT_FILES = [p for p in PROMPT_FILES if p.name != "writing-samples.md"]
DELETED_BAN_LINES = ('"leverage,"', '"delve,"', "no ai words", "no hedging", "uses hedging",
                     "no banned words", "banned ai words", "sentence length varies",
                     "uniform sentence length", "ai filler", "gets real capitalization",
                     "published and client-facing writing uses correct")


def test_no_writer_prompt_teaches_a_deleted_word_or_hedge_ban():
    names = {p.name for p in PROMPT_FILES}
    assert {"voice-dna.md", "content-guardrails.md", "SKILL.md"} <= names and len(names) > 10
    found = [(p.name, ban) for p in PROMPT_FILES for ban in DELETED_BAN_LINES
             if ban in p.read_text(encoding="utf-8").lower()]
    assert found == []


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

"""Every voice rule in the fleet names who made it, in every copy (ASK-6173).

Founder ruling 2026-12-24: a style rule the system made up is deleted, not a note, a warning or
a repair. Before it, 46 single words and 38 phrases sat on hand-kept lists in five places. They
refused his own writing ("leverage", "comprehensive"), and a word taken out of one copy stayed in
the others (PR #315 review). So the copies are pinned to each other here, and a rule or a phrase
with no owner fails.
"""
import importlib.util
import pathlib
import re
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "q-system" / ".q-system" / "scripts"
MCP_SRC = REPO / "plugins" / "kipi-core" / "kipi-mcp" / "src"
VOICELOOP = REPO / "plugins" / "kipi-core"
SKILLS = REPO / "plugins" / "kipi-core" / "skills"

#: His, in messages and posts. A new entry needs his words or a measurement on his writing.
HIS_PHRASES = {"circling back", "just checking in", "following up on my last", "the real unlock"}

#: One text per deleted rule. Each was a refusal, a warning or a silent rewrite before.
MADE_UP = {
    "banned words": "We leverage a comprehensive queue to optimize and utilize it.",
    "stock phrases": "It is worth mentioning that this is a game-changer at a high level.",
    "capitals": "the build stopped. then i fixed it. it runs on railway now.",
    "contractions": "It did not run. I do not know why. It is not done.",
    "hedges": "It might run, perhaps. The job could stop, generally. One may arguably be somewhat slow.",
    "transition openers": "Furthermore, the queue ran all night. Moreover, one job ended early on Monday.",
    "emphasis opener": "Importantly, the queue holds.",
    "question and answer": "The result? A smaller queue.",
    "bold restated": "**The queue is slow.** The queue is slow because of one job.",
    "comma triplet": "It is fast, small, and clean.",
    "fragments": "No queue.\n\nNo job.\n\nNo log.\n\nNo mail.",
    "even sentences": "The queue ran one job today. The queue then ran one more. "
                      "A job came in at the end. One log went out by mail.",
}


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def lint():
    return _load(SCRIPTS / "voice-lint.py", "voice_lint_under_test")


@pytest.fixture(scope="module")
def scripts():
    return {name: _load(SCRIPTS / name, name.replace("-", "_").replace(".py", "_t"))
            for name in ("scan-draft.py", "compliance-check.py")}


@pytest.fixture(scope="module")
def mcp():
    sys.path.insert(0, str(MCP_SRC))
    from kipi_mcp import draft_scanner, linter
    return draft_scanner.DraftScanner(), linter.Linter()


@pytest.fixture(scope="module")
def post_repair():
    sys.path.insert(0, str(VOICELOOP))
    from voiceloop import post_repair as module
    return module


def _all_rows(lint, text, tmp_path):
    f = tmp_path / "linkedin-post.md"
    f.write_text(text, encoding="utf-8")
    return lint.lint_file(str(f))


def test_every_rule_the_linter_can_emit_has_an_owner(lint):
    source = (SCRIPTS / "voice-lint.py").read_text(encoding="utf-8")
    emitted = set(re.findall(r'"rule": "([a-z-]+)"', source))
    assert len(emitted) >= 6, "the reader found no rules: %s" % sorted(emitted)
    assert emitted == set(lint.RULE_OWNERS)
    assert all(owner.startswith(("his ", "measured ", "not a style rule"))
               for owner in lint.RULE_OWNERS.values()), lint.RULE_OWNERS
    assert lint.WARN_RULES <= set(lint.RULE_OWNERS)


def test_every_copy_holds_his_phrases_and_no_other(lint, scripts, mcp):
    scanner, _ = mcp
    assert set(lint.BANNED_PHRASES) == HIS_PHRASES
    assert set(scanner.BANNED_PHRASES) == HIS_PHRASES
    for name, module in scripts.items():
        assert set(module.BANNED_PHRASES) == HIS_PHRASES, name
        assert not hasattr(module, "WORD_PATTERNS") and not hasattr(module, "HEDGE_PATTERNS"), name


@pytest.mark.parametrize("name", sorted(MADE_UP))
def test_a_made_up_rule_is_silent_everywhere(name, lint, scripts, mcp, post_repair, tmp_path):
    text = MADE_UP[name]
    scanner, linter = mcp
    assert _all_rows(lint, text, tmp_path) == []
    assert scanner.scan({"text": text})["violations"] == []
    assert linter.voice_lint(text)["violations"] == []
    assert scripts["scan-draft.py"].scan_text("text", text) == []
    assert post_repair.repair(text, set(), lint, {"utilize": "use"}) == (text, [])


def test_his_rules_still_fire_everywhere(lint, scripts, mcp, post_repair, tmp_path):
    scanner, linter = mcp
    for text in ("Circling back on the queue.", "The queue stopped \u2014 then it ran."):
        assert _all_rows(lint, text, tmp_path)
        assert scanner.scan({"text": text})["pass"] is False
        assert linter.voice_lint(text)["pass"] is False
        assert scripts["scan-draft.py"].scan_text("text", text)
    fixed, changes = post_repair.repair("It stopped \u2014 run `/q-status` now.", set(), lint, {})
    assert fixed == "It stopped, run `q-status` now." and len(changes) == 2


def test_the_figures_note_still_reaches_the_caller_that_sorts_notes(lint, post_repair, tmp_path):
    """`stats-citation` blocks nothing in the hook and is still returned to a lane as his note."""
    none = tmp_path / "none.txt"
    rows = post_repair.violations("McKinsey says 70% of them fail.", lint, str(none))
    assert "stats-citation" in {row["rule"] for row in rows}
    assert "stats-citation" in lint.WARN_RULES


@pytest.mark.parametrize("path, held", [
    ("q-system/output/linkedin-launch.md", True),
    ("q-system/output/rca/linkedin-reply-gate.md", False),
    ("q-system/output/plans/linkedin-launch.md", False),
    ("q-system/output/rca-linkedin-post-gate.md", False),
])
def test_a_working_paper_is_not_a_post(lint, path, held):
    assert lint.is_published_path("/x/" + path) is held


def test_the_skill_texts_teach_no_deleted_list():
    texts = [SKILLS / "founder-voice" / "SKILL.md", SKILLS / "linkedin-brand" / "SKILL.md",
             SKILLS / "headline-engineering" / "SKILL.md"]
    for path in texts:
        text = path.read_text(encoding="utf-8").lower()
        assert text, path
        for taught in ("copy_edit_lint", "synergy", "tapestry", "utilize"):
            assert taught not in text, (path.name, taught)


def test_the_monthly_fingerprint_does_not_count_a_word_he_writes():
    fingerprint = _load(SCRIPTS / "granola-voice-fingerprint.py", "granola_fingerprint_under_test")
    assert fingerprint.CORPORATE_CLICHE, "a derivation floor"
    assert not {"robust", "foster"} & set(fingerprint.CORPORATE_CLICHE)

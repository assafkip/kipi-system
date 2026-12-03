"""RULE-2026-12-03-A-SAL-THINK and RULE-2026-12-03-A-SAL-FOR: Sal states the investigations
pricing (consulting RULE-2026-12-03-A) instead of the reversed no-hourly rule (ASK-6270).

Why strike-in-place and not a rewrite: apply-claude-changes refuses `replace` outside
.claude/rules/, by design ("agents/ keep the additive-only guarantee"). So the stale
sentences are wrapped in ~~ and the new rule sits beside them, the tombstone shape
decisions.md uses for a superseded rule. The two edited sections each get their own
Rule-ID because rule_gate treats every '#'/'##' section of ~/.claude/agents/*.md as a rule,
and an edited grandfathered section with no Rule-ID is reverted.

Why the section wins over STRATEGY.md on price: sal.md ends with "STRATEGY.md wins", and the
running consulting checkout's STRATEGY.md still says hourly pricing is retired until it is
deployed (ASK-4612). Same shape as G13's WINS_UNTIL.

This test never reads the live ~/.claude/agents/sal.md. It applies the proposal with the
engine's own apply_edit to a byte-identical snapshot taken 2026-12-03 (md5
db00c15fd8b0bca34785cdb14020a10e). If the live file moves, the apply refuses on a missing
anchor, staged against a copy, before anything is written.
"""
import importlib.util
import json
import re
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
PROPOSAL = QS / "proposals" / "ask-6270-sal-pricing.json"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sal-agent-2026-12-03.md"
ENGINE = QS / "scripts" / "apply_claude_changes.py"
REL = ".claude/agents/sal.md"
ENFORCER = "Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_ask_6270_sal_pricing.py"
SECTION_IDS = {
    "## How you actually think": "RULE-2026-12-03-A-SAL-THINK",
    "## What you are for": "RULE-2026-12-03-A-SAL-FOR",
}
# The reversed rule's sentences, as they stood in sal.md on 2026-12-03.
STALE = [
    re.compile(r"Never divide by hours", re.I),
    re.compile(r"does not charge by the hour", re.I),
    re.compile(r"never hours", re.I),
    re.compile(r"Never hourly\s+for new work", re.I),
    re.compile(r"retainer, sprint plus monthly", re.I),
]
# RULE-2026-12-03-A's numbers, verbatim from consulting canonical/decisions.md.
PRICES = ["$600", "$500 floor", "$3,000", "$6,000", "$24,000", "$20,000 to $30,000", "$12,000 a month"]


def _engine():
    spec = importlib.util.spec_from_file_location("apply_claude_changes", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _apply(text):
    engine = _engine()
    for edit in json.loads(PROPOSAL.read_text())["edits"]:
        assert edit["file"] == REL
        text, _ = engine.apply_edit(text, edit, REL)
    return text


def _unstruck(text):
    assert text.count("~~") % 2 == 0, "unbalanced strike markers"
    return re.sub(r"~~.*?~~", "", text, flags=re.S)


def stale_hits(text):
    body = _unstruck(text)
    return [m.group(0) for rx in STALE for m in rx.finditer(body)]


def _sections(text):
    parts = re.split(r"(?m)^(?=#{1,2} )", text)
    return {p.splitlines()[0]: p for p in parts if p.startswith("#")}


def test_fixture_is_the_snapshot_the_proposal_was_built_on():
    import hashlib
    assert hashlib.md5(FIXTURE.read_bytes()).hexdigest() == "db00c15fd8b0bca34785cdb14020a10e"


def test_detector_catches_the_stale_file():
    # Negative control: the live text before ASK-6270 must be red, or green proves nothing.
    assert len(stale_hits(FIXTURE.read_text())) >= 5


def test_applied_file_states_no_stale_rule_outside_a_strike():
    assert stale_hits(_apply(FIXTURE.read_text())) == []


def test_applied_file_states_the_new_rule_and_its_prices():
    body = _unstruck(_apply(FIXTURE.read_text()))
    assert re.search(r"RULE-2026-12-03-A(?![0-9A-Za-z-])", body)
    for price in PRICES:
        assert price in body, price
    assert "wins over STRATEGY.md until STRATEGY.md itself carries" in body


def test_each_edited_section_owns_its_rule_id_and_names_this_test():
    sections = _sections(_apply(FIXTURE.read_text()))
    for head, rid in SECTION_IDS.items():
        first = re.search(r"(?m)^Rule-ID:\s*(\S+)", sections[head])
        assert first and first.group(1) == rid, head
        assert ENFORCER in sections[head], head


def test_every_other_section_is_byte_identical():
    before, after = _sections(FIXTURE.read_text()), _sections(_apply(FIXTURE.read_text()))
    assert before.keys() == after.keys()
    for head in before:
        if head not in SECTION_IDS:
            assert before[head] == after[head], head


def test_apply_is_idempotent():
    once = _apply(FIXTURE.read_text())
    assert _apply(once) == once


def test_apply_waits_for_this_enforcer_to_be_on_main():
    req = json.loads(PROPOSAL.read_text())["requires"]["files_present"]
    assert "projects/kipi-system/q-system/.q-system/tests/test_ask_6270_sal_pricing.py" in req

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
    # Re-pinned by ASK-7012: one client name in the snapshot became a placeholder,
    # in the fixture and the proposal alike, because this repo is public.
    assert hashlib.md5(FIXTURE.read_bytes()).hexdigest() == "5447be1fcbd4de15e4803bced658d256"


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
    assert "wins over STRATEGY.md and over `pipeline.sizer` output until each of them carries" in body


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


def test_the_floor_paragraph_and_the_recorded_rate_line_carry_the_rule():
    # PR #981 review, minors: the booked-floor paragraph argued against the $500 floor,
    # and the Example Client edit was pinned by nothing.
    sections = _sections(_apply(FIXTURE.read_text()))
    think = " ".join(_unstruck(sections["## How you actually think"]).split())
    assert "One floor holds anyway: an hour is never quoted under $500" in think
    assert "over `pipeline.sizer` output" in think
    assert "\u0050rodigy Gold stays on its recorded rate too" in sections["## What you are for"]


# Retired prices and sentences a proposal must never put back into ANY agent file.
# ASK-6304: G13's josh edit said "never hourly (RULE-2026-11-30-D, RULE-2026-11-30-O)",
# which the sal-only sweep never read and STALE's "never hourly for new work" missed.
RETIRED = STALE + [re.compile(p, re.I) for p in (
    r"\$7,500", r"\$9,000", r"standard build", r"RULE-2026-11-30-[DO]\b", r"never hourly")]
AGENTS = ".claude/agents/"


def agent_proposal_problems(proposals_dir):
    """Every OTHER proposal editing any agent file must not reinstall the reversed rule.
    The G13 proposal did exactly that while sitting unapplied (PR #981 review, major;
    widened from sal.md to every agent file by ASK-6304)."""
    out = []
    for p in sorted(proposals_dir.glob("*.json")):
        if p.name == PROPOSAL.name:
            continue
        edits = json.loads(p.read_text()).get("edits", [])
        for agent in sorted({e.get("file", "") for e in edits if e.get("file", "").startswith(AGENTS)}):
            out += _retired_in(p.name, agent, [e for e in edits if e.get("file") == agent])
    return out


def _retired_in(name, agent, edits):
    # One proposal's inserts for one file are read together: this PR's own shape opens a
    # strike in one edit and closes it in the next, so a per-edit balance check crashed
    # on it (PR #981 review round 2). An odd total is reported, never raised.
    joined = "\n".join(e.get("insert", "") for e in edits)
    if joined.count("~~") % 2:
        return [f"{name} {agent}: unbalanced strike markers"]
    body = re.sub(r"~~.*?~~", "", joined, flags=re.S)
    return [f"{name} {agent}: {rx.pattern}" for rx in RETIRED if rx.search(body)]


def test_no_other_proposal_reinstalls_the_reversed_rule():
    assert agent_proposal_problems(PROPOSAL.parent) == []


def test_the_sweep_catches_a_proposal_like_the_old_g13(tmp_path):
    # Negative control, built from the G13 sal edit as it stood before PR #981.
    (tmp_path / "old-g13.json").write_text(json.dumps({"edits": [{
        "file": REL, "op": "insert_before", "anchor": "## What you are not for\n",
        "insert": "- Prices (RULE-2026-11-30-O): per case from $7,500.\n- Never hourly for new work.\n"}]}))
    assert len(agent_proposal_problems(tmp_path)) >= 3


def test_the_sweep_reads_every_agent_file_not_only_sal(tmp_path):
    # Negative control, ASK-6304: G13's josh edit as it stood on 2026-12-13.
    (tmp_path / "old-g13-josh.json").write_text(json.dumps({"edits": [{
        "file": ".claude/agents/josh.md", "op": "insert_before", "anchor": "## X\n",
        "insert": "- Price shapes are per case, per build and a monthly fractional seat, "
                  "never hourly (RULE-2026-11-30-D,\n  RULE-2026-11-30-O). The amounts are Sal's.\n"}]}))
    problems = agent_proposal_problems(tmp_path)
    assert any("josh.md" in p and "never hourly" in p for p in problems), problems
    assert any("RULE-2026-11-30-[DO]" in p for p in problems), problems


def test_the_sweep_reads_a_split_strike_without_crashing(tmp_path):
    # A future proposal in this PR's own shape must be judged, not crash the sweep.
    (tmp_path / "next.json").write_text(PROPOSAL.read_text())
    assert agent_proposal_problems(tmp_path) == []


def test_apply_waits_for_this_enforcer_to_be_on_main():
    req = json.loads(PROPOSAL.read_text())["requires"]["files_present"]
    assert "projects/kipi-system/q-system/.q-system/tests/test_ask_6270_sal_pricing.py" in req


def test_proposal_inserts_are_the_live_bytes_with_names_escaped():
    # PR #1136 round 1 (ASK-7012): the inserts are the bytes already applied into
    # the live sal.md. A placeholder there makes a re-apply add a second pricing
    # paragraph with an unbalanced strike. So the names stay, as JSON escapes
    # (the g13 precedent, PR #1074): the raw public file holds no plain name, the
    # decoded text is the live text.
    raw = PROPOSAL.read_text()
    assert raw.count("\\u00") >= 2
    inserts = [e["insert"] for e in json.loads(raw)["edits"] if "insert" in e]
    assert any("stays on its recorded rate too" in i for i in inserts)
    assert not any("Example Client" in i for i in inserts)

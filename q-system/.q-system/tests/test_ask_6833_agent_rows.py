"""RULE-2026-12-10-PRESS-AMBER and RULE-2026-10-16-D-SAL-TARGET: consulting ecosystem rows
D5-02 (amber.md carries the press carve-out and the case 057 launch) and D5-01 (sal.md no
longer states the $350,000 target) (ASK-6833).

Why strike-in-place on sal.md and not a rewrite: apply-claude-changes refuses `replace`
outside .claude/rules/ ("agents/ keep the additive-only guarantee"). So $350,000 is wrapped
in ~~ and the canon target sits beside it, the ask-6270 tombstone shape. The consulting
D5-01 row was changed in the same program to accept exactly `~~$350,000~~` and nothing
looser, because a must_not_contain on the bare string could never pass through this tool.

Why a new section on amber.md: rule_gate treats an edited grandfathered section as new and
reverts it without a Rule-ID. A whole new section with its own Rule-ID leaves the old
'standing constraints' bytes untouched.

This test never reads the live ~/.claude/agents files. It applies the proposals with the
engine's own apply_edit to snapshots taken 2026-12-11, with the home path scrubbed to `~`
and one client name generalised, because kipi-system is public (client-name-guard). Neither
scrub touches an anchor. If a live file moves, the real apply refuses on a missing
anchor before anything is written.
"""
import hashlib
import importlib.util
import json
import re
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures"
ENGINE = QS / "scripts" / "apply_claude_changes.py"
ENFORCER = "Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_ask_6833_agent_rows.py"
ME = "projects/kipi-system/q-system/.q-system/tests/test_ask_6833_agent_rows.py"

AMBER = {"proposal": QS / "proposals" / "ask-6833-amber-press.json",
         "fixture": FIX / "amber-agent-2026-12-11.md",
         "md5": "b2296bec67fef0a4a6926fbdc826c70c",
         "rel": ".claude/agents/amber.md",
         "sections": {"## Press and the case 057 launch": "RULE-2026-12-10-PRESS-AMBER"}}
SAL = {"proposal": QS / "proposals" / "ask-6833-sal-target.json",
       "fixture": FIX / "sal-agent-2026-12-11.md",
       "md5": "765b6519e0558e2b4e3c9abf7a1a51df",  # re-pinned ASK-7012: a client name became a placeholder
       "rel": ".claude/agents/sal.md",
       "sections": {"## Who you are advising": "RULE-2026-10-16-D-SAL-TARGET"}}

# The consulting D5-01 row's check, the same pattern: a $350,000 not wrapped on both sides.
UNSTRUCK_350 = re.compile(r"(?<!~~)\$350,000|\$350,000(?!~~)")


def _engine():
    spec = importlib.util.spec_from_file_location("apply_claude_changes", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _apply(row, text):
    engine = _engine()
    done = []
    for edit in json.loads(row["proposal"].read_text())["edits"]:
        assert edit["file"] == row["rel"]
        text, already = engine.apply_edit(text, edit, row["rel"])
        done.append(already)
    return text, done


def _sections(text):
    parts = re.split(r"(?m)^(?=#{1,2} )", text)
    return {p.splitlines()[0]: p for p in parts if p.startswith("#")}


def press_row_ok(text):
    return "RULE-2026-12-10-PRESS" in text


def target_row_ok(text):
    return not UNSTRUCK_350.search(text)


def test_fixtures_are_the_snapshots_the_proposals_were_built_on():
    for row in (AMBER, SAL):
        assert hashlib.md5(row["fixture"].read_bytes()).hexdigest() == row["md5"], row["rel"]


def test_both_rows_are_red_before_the_apply():
    # negative self-test: the row checks below must be seen failing on the old text
    assert not press_row_ok(AMBER["fixture"].read_text())
    assert not target_row_ok(SAL["fixture"].read_text())


def test_amber_carries_the_press_carve_out_and_the_057_launch():
    new, _ = _apply(AMBER, AMBER["fixture"].read_text())
    assert press_row_ok(new)
    sec = _sections(new)["## Press and the case 057 launch"]
    assert "isn't cold outreach" in sec and "launch-057-bloomberg-2026-12-10.md" in sec
    assert "RULE-2026-12-10-BRAKE" in sec
    # the old sections keep every byte: only a new section was added
    old = _sections(AMBER["fixture"].read_text())
    for head, body in old.items():
        assert _sections(new)[head] == body, head


def test_sal_strikes_350k_and_states_the_canon_target():
    new, _ = _apply(SAL, SAL["fixture"].read_text())
    assert target_row_ok(new)
    assert new.count("~~$350,000~~") == 2
    assert new.count("~~") % 2 == 0, "unbalanced strike markers"
    assert "$1,000,000 a year (RULE-2026-10-16-D)" in new
    assert "never a gate (RULE-2026-12-03-A)" in new


def test_the_d5_01_pattern_still_refuses_a_bare_or_half_struck_350k():
    assert not target_row_ok("an annual target of $350,000.")
    assert not target_row_ok("an annual target of ~~$350,000 and more~~.")
    assert not target_row_ok("an annual target of $350,000~~.")
    assert target_row_ok("an annual target of ~~$350,000~~ $1,000,000.")


def test_each_edited_section_carries_its_rule_id_and_this_enforcer():
    for row in (AMBER, SAL):
        new, _ = _apply(row, row["fixture"].read_text())
        secs = _sections(new)
        for head, rule_id in row["sections"].items():
            assert "Rule-ID: %s\n" % rule_id in secs[head], head
            assert ENFORCER in secs[head], head
            assert rule_id in Path(__file__).read_text()


def test_a_second_apply_converges():
    for row in (AMBER, SAL):
        once, first = _apply(row, row["fixture"].read_text())
        twice, second = _apply(row, once)
        assert twice == once and not any(first) and all(second), row["rel"]


def test_the_proposals_require_this_enforcer_on_disk():
    for row in (AMBER, SAL):
        assert json.loads(row["proposal"].read_text())["requires"]["files_present"] == [ME]

"""RULE-2026-12-16-SAULCPA: Saul never routes the founder to a CPA (ASK-7149, lane F1).

Holds Saul's memory note feedback-no-cpa-routing. Founder, 2026-10-09: he self-files
and wants the leg work done, not a referral. The agent file saul.md still says, in its
rule 7, to name when a decision wants a signature, which is the routing he stopped.

Why one new section and not a rewrite: apply-claude-changes refuses `replace` outside
.claude/rules/, and rule_gate treats every '#'/'##' section of ~/.claude/agents/*.md as
a rule section, so an edited old section turns new and unwired and is reverted. A new
ruled section inserted BEFORE an existing heading keeps every old section byte-identical.

The agent file lives under ~/.claude/agents/, a live path this test never reads. The
repo holds the proposal (`proposals/saul-no-cpa-routing.json`); this test pins it, and
rule_gate reads this file as the enforcer the new section names.
"""
import json
import re
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
PROPOSAL = QS / "proposals" / "saul-no-cpa-routing.json"
RULE_ID = "RULE-2026-12-16-SAULCPA"
ENFORCER = "Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_saul_no_cpa_routing.py"
SELF_REQ = "projects/kipi-system/q-system/.q-system/tests/test_saul_no_cpa_routing.py"
# Same split as rule_gate.sections(): a '#' or '##' heading, up to 3 leading spaces.
HEADING = re.compile(r"^\s{0,3}#{1,2}(?!#)\s*\S", re.M)

#: The ruling, sentence by sentence. Each must be in the inserted section.
RULING = (
    "Never tell him to ask a CPA, to have a CPA confirm, or to book a CPA",
    "never route work to his former preparer",
    "label it ASSUMED with the range and the dollar effect, and pick a side",
    "A paid preparer may appear only as a costed option, never as the pick.",
    "This section wins over rule 7 above",
)
#: A section that told him to go to a CPA would satisfy every line above and still
#: route him. These are the positive routing shapes, checked outside the "Never" line.
ROUTING = re.compile(r"(?i)\b(?:ask|consult|book|see|check with)\s+(?:a|your)\s+CPA\b|\bCPA to confirm\b")


def _edit():
    prop = json.loads(PROPOSAL.read_text(encoding="utf-8"))
    assert len(prop["edits"]) == 1
    return prop, prop["edits"][0]


def section_problems(edit):
    out = []
    ins = edit["insert"]
    if edit["file"] != ".claude/agents/saul.md":
        out.append(f"targets {edit['file']}, not saul.md")
    if edit["op"] != "insert_before":
        out.append(f"op {edit['op']}: only insert_before keeps old sections byte-identical")
    if not edit["anchor"].startswith("## "):
        out.append("anchor is not a heading, so the insert would split an old section")
    if len(HEADING.findall(ins)) != 1 or not ins.startswith("## "):
        out.append("the insert must be exactly one '## ' section")
    if f"Rule-ID: {RULE_ID}\n" not in ins:
        out.append("no Rule-ID line")
    if ENFORCER + "\n" not in ins:
        out.append("no Enforced by line naming this test")
    for s in RULING:
        if s not in ins:
            out.append(f"ruling sentence missing: {s!r}")
    rest = "\n".join(l for l in ins.splitlines() if not l.lstrip("- ").startswith("Never tell him"))
    if ROUTING.search(rest):
        out.append("the section itself routes him to a CPA")
    return out


def test_the_proposal_inserts_one_ruled_section_carrying_the_ruling():
    _prop, edit = _edit()
    assert section_problems(edit) == []


def test_the_proposal_waits_for_its_enforcer_and_names_the_apply_command():
    prop, _edit_ = _edit()
    assert SELF_REQ in prop["requires"]["files_present"]
    assert "--root $HOME" in prop["reason"]


def test_negative_controls_each_problem_is_seen():
    _prop, edit = _edit()
    cases = {
        "replace": {**edit, "op": "replace"},
        "no rule id": {**edit, "insert": edit["insert"].replace(RULE_ID, "RULE-X")},
        "lost ruling": {**edit, "insert": edit["insert"].replace("never as the pick", "as the pick")},
        "routes him": {**edit, "insert": edit["insert"] + "If unsure, ask a CPA before filing.\n"},
        "two sections": {**edit, "insert": edit["insert"] + "## Extra\n\ntext\n"},
    }
    for name, bad in cases.items():
        assert section_problems(bad), f"{name}: the check did not see it"

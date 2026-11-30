"""RULE-2026-11-30-G13-COLE, -AMBER, -JOSH, -SAL, -RYAN: the ASK agents carry the
investigations rulings (consulting RULE-2026-11-30-A to S, ASK-5994).

Why one new section per agent and not a rewrite: apply-claude-changes refuses `replace`
outside .claude/rules/ ("replace is only permitted on .claude/rules/*.md"), and rule_gate
treats every '#'/'##' section of ~/.claude/agents/*.md as a rule section. Editing a
grandfathered section makes it new and unwired, so the gate reverts it. A new ruled
section inserted BEFORE an existing heading leaves every old section byte-identical and
supersedes the stale lines by citation.

Why amber and ryan carry a scope line: amber is also used by social-voice, and ryan has
a project copy in projects/Alice. The ASK rulings must not leak into either.

The agent files live under ~/.claude/agents/, a live path this test never reads. The
repo holds the proposal (`proposals/g13-investigations-agents.json`); this test pins it.
The rule_gate reads this file as the enforcer each new section names.
"""
import json
import re
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
PROPOSAL = QS / "proposals" / "g13-investigations-agents.json"
ENFORCER = "Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_g13_agent_pivot_sections.py"

# file -> (Rule-ID, rulings the section must cite). Q and P are on every file: they are
# the two rulings that make a public sentence wrong, and every one of these agents
# produces or reviews public sentences.
REQUIRED = {
    ".claude/agents/cole.md": ("RULE-2026-11-30-G13-COLE",
                               ["A", "B", "C", "E", "F", "G", "O", "P", "Q", "R"]),
    ".claude/agents/amber.md": ("RULE-2026-11-30-G13-AMBER",
                                ["A", "B", "C", "E", "F", "G", "J", "O", "P", "Q", "R"]),
    ".claude/agents/josh.md": ("RULE-2026-11-30-G13-JOSH", ["A", "B", "C", "D", "G", "O", "P", "Q"]),
    ".claude/agents/sal.md": ("RULE-2026-11-30-G13-SAL", ["A", "B", "D", "O"]),
    ".claude/agents/ryan.md": ("RULE-2026-11-30-G13-RYAN", ["E", "P", "Q"]),
}
SCOPED = {".claude/agents/amber.md": "social-voice", ".claude/agents/ryan.md": "Alice project"}
Q_VERBATIM = ("I am not a PI. I don't want anything to imply that I am a PI and I don't do "
              "investigative work to track down people.")
# Same split as rule_gate.sections(): a '#' or '##' heading, up to 3 leading spaces.
HEADING = re.compile(r"^\s{0,3}#{1,2}(?!#)\s*\S", re.M)


def _edits():
    return json.loads(PROPOSAL.read_text())["edits"]


def problems(edits):
    out = []
    seen = {}
    for e in edits:
        f = e["file"]
        seen[f] = seen.get(f, 0) + 1
        ins = e["insert"]
        if e["op"] != "insert_before":
            out.append(f"{f}: op {e['op']} (only insert_before keeps old sections byte-identical)")
        if not e["anchor"].startswith("## "):
            out.append(f"{f}: anchor is not a heading, so the insert would split an old section")
        if f not in REQUIRED:
            out.append(f"{f}: not a G13 target")
            continue
        rid, rulings = REQUIRED[f]
        if len(HEADING.findall(ins)) != 1 or not ins.startswith("## "):
            out.append(f"{f}: insert must be exactly one '##' section")
        if not ins.endswith("\n\n"):
            out.append(f"{f}: insert must end with a blank line before the anchor heading")
        if re.findall(r"^Rule-ID: (\S+)$", ins, re.M) != [rid]:
            out.append(f"{f}: Rule-ID must be exactly {rid}")
        if ENFORCER not in ins.splitlines():
            out.append(f"{f}: Enforced by must name this test")
        for r in rulings:
            if f"RULE-2026-11-30-{r}" not in ins:
                out.append(f"{f}: does not cite RULE-2026-11-30-{r}")
        if "Q" in rulings and Q_VERBATIM not in ins:
            out.append(f"{f}: ruling Q is not quoted verbatim")
        if f in SCOPED and SCOPED[f] not in ins:
            out.append(f"{f}: missing the scope line naming {SCOPED[f]}")
        if "—" in ins or "--" in ins:
            out.append(f"{f}: emdash or double hyphen")
    for f in REQUIRED:
        if seen.get(f) != 1:
            out.append(f"{f}: expected exactly one edit, got {seen.get(f, 0)}")
    return out


def test_proposal_holds_the_rule():
    assert problems(_edits()) == []


def test_this_file_names_every_rule_id():
    # rule_gate needs the enforcer to contain each Rule-ID it is named for.
    src = Path(__file__).read_text()
    for rid, _ in REQUIRED.values():
        assert rid in src


def test_the_check_goes_red_on_each_planted_defect():
    e = _edits()

    def mutate(i, **kw):
        m = [dict(x) for x in e]
        m[i] = {**m[i], **kw}
        return problems(m)

    amber = next(i for i, x in enumerate(e) if x["file"].endswith("amber.md"))
    planted = {
        "replace op": mutate(0, op="replace"),
        "mid-section anchor": mutate(0, anchor="Never reference KTLYST in ASK material."),
        "file dropped": problems(e[1:]),
        "file doubled": problems(e + [e[0]]),
        "wrong id": mutate(0, insert=e[0]["insert"].replace("G13-COLE", "G13-COLX")),
        "no enforcer": mutate(0, insert=e[0]["insert"].replace(ENFORCER, "Enforced by: nothing.py")),
        "ruling P missing": mutate(0, insert=e[0]["insert"].replace("RULE-2026-11-30-P", "RULE-X")),
        "Q paraphrased": mutate(0, insert=e[0]["insert"].replace("track down people", "find people")),
        "amber unscoped": mutate(amber, insert=e[amber]["insert"].replace("social-voice", "elsewhere")),
        "second heading": mutate(0, insert=e[0]["insert"] + "## Extra\n\n"),
        "emdash": mutate(0, insert=e[0]["insert"].replace("Prices are", "Prices — are")),
    }
    for label, found in planted.items():
        assert found, f"planted defect not caught: {label}"

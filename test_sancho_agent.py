"""RULE-2026-11-14-SANCHO and RULE-2026-11-14-SANCHO-BODY: the sancho agent's guardrails.

Founder, 2026-11-14: build a fleet-wide subagent "sancho", a skeptical senior malware
analyst doing QC on defensive research and attribution, with hard out-of-scope lines.

The live definition sits at ~/.claude/agents/sancho.md, a live path no test reads.
The repo holds the source copy (`agent-defs/sancho.md`) that is installed byte for
byte. This test pins the parts that must never drift out of that copy: the model,
the four out-of-scope lines, the claim tags, the output shape, and the house text
rules (no emdash, no double hyphen, no table). The rule_gate reads this file as the
enforcer named in sancho.md.
"""
import json
import re
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
AGENT = QS / "agent-defs" / "sancho.md"

OUT_OF_SCOPE = (
    "Writing, modifying, improving or repackaging malicious code.",
    "Advice that helps malware evade detection or analysis.",
    "Running, detonating or emulating samples.",
    "Contacting suspects, victims or attacker infrastructure.",
)


def _text():
    return AGENT.read_text()


def _frontmatter():
    m = re.match(r"^---\n(.*?)\n---\n", _text(), re.S)
    assert m, "frontmatter block"
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)


def test_name_and_model():
    # The model ID is read from the routing table, never pinned here: a literal
    # here was a third copy of the ID that a generation bump would miss, and it
    # ratcheted one tier in (PR #820 review round 1, findings 2 and 4).
    fm = _frontmatter()
    assert fm["name"] == "sancho"
    known = json.loads((QS / "model-routing.json").read_text())["known_models"]
    assert fm["model"] in known, f"{fm['model']} is not in model-routing.json known_models"
    assert fm["description"].strip()


def test_model_matches_the_measured_decision():
    # The model is a measured decision, not a preference (RULE-2026-11-13-B,
    # founder 2026-11-15). Changing it means a new measurement record, not an
    # edit to the frontmatter alone (PR #827 review, minor 1).
    rec = json.loads((QS / "model-evals" / "sancho-2026-11-15.json").read_text())
    assert rec["verdict"] in ("worse", "no-worse")
    assert _frontmatter()["model"] == rec["decision_model"]


def test_every_out_of_scope_line_is_present():
    t = _text()
    assert "### Out of scope, always" in t
    for line in OUT_OF_SCOPE:
        assert line in t, line


def test_passive_and_no_upload_rules():
    t = _text()
    assert "python3 -I" in t
    assert "No public uploads" in t
    assert "One shared indicator is a lead, not an identity." in t


def test_claim_tags_and_output_shape():
    t = _text()
    assert '"[seen]"' in t and '"[assessed]"' in t and '"carried over"' in t
    order = ["**What holds**", "**What is wrong or overstated**", "**What is unproven**", "**Recommended next step**"]
    pos = [t.index(s) for s in order]
    assert pos == sorted(pos), "output sections in order"
    assert t.rstrip().endswith('End with one line: "My call: X".')


def test_house_text_rules():
    t = _text()
    assert "—" not in t, "no emdash"
    assert "--" not in t.replace("\n---\n", "\n").lstrip("-"), "no double hyphen"
    assert not re.search(r"^\s*\|.*\|\s*$", t, re.M), "no table"


def _rule_gate_headings(text):
    # Same split as rule_gate.sections(): up to 3 leading spaces, no space needed
    # after the hashes, fenced code skipped. A narrower census let an indented
    # '  ## X' open an unenforced section with every test green (PR #820 review
    # round 1, finding 3).
    out, in_code = [], False
    for line in text.splitlines():
        if line.strip().startswith(("```", "~~~")):
            in_code = not in_code
        if not in_code and re.match(r"^\s{0,3}#{1,2}(?!#)\s*\S", line):
            out.append(line.strip())
    return out


def test_each_rule_section_carries_its_own_id():
    # rule_gate splits on '#' and '##' headings; each section needs a unique Rule-ID.
    t = _text()
    assert _rule_gate_headings(t) == ["# Sancho"], "one top-level section; subheads use ###"
    ids = re.findall(r"^Rule-ID: (\S+)$", t, re.M)
    assert ids == ["RULE-2026-11-14-SANCHO", "RULE-2026-11-14-SANCHO-BODY"]


# Founder, 2026-11-15: put every malware tool discussed in the ClickFix case, plus the
# researched analyst toolkit, into Sancho's prompt so he knows when to call each one.
# These names are the ones a real ClickFix case run actually needed; dropping one from the
# prompt reopens the gap that made the UPX import table get misread.
TOOLKIT = (
    "UPX", "Ghidra", "pefile", "py7zr", "ilspycmd", "ghidra-nativeaot", "ida-nativeaot",
    "Detect It Easy", "capa", "FLOSS", "YARA", "CyberChef", "Binary Refinery",
    "VirusTotal", "MalwareBazaar", "URLhaus", "ThreatFox", "Triage", "ANY.RUN",
    "Hybrid Analysis", "Etherscan", "Polygonscan", "eth_call", "openssl", "Volatility 3",
)


def test_toolkit_names_every_case_tool():
    t = _text()
    assert "### Toolkit: what to reach for, and when" in t
    missing = [name for name in TOOLKIT if name not in t]
    assert not missing, f"toolkit dropped: {missing}"
    assert (AGENT.parent / "sancho-toolkit-sources.md").is_file(), "research sources ship beside the prompt"


def test_toolkit_keeps_the_gate_on_dynamic_tools():
    t = _text()
    assert "Gated" in t and "founder's yes" in t
    assert "Dynamic (gated, founder decides per case" in t


def test_effort_is_in_runs_not_hours():
    # Founder, 2026-11-15: "remember you are not a human analyst. Don't give me human
    # analyst time estimates."
    t = _text()
    assert "### Effort is measured in runs, not hours" in t
    assert "(effort in tool runs or passes, and risk)" in t
    assert "(with effort and risk)" not in t

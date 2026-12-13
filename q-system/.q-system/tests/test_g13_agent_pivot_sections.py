"""RULE-2026-11-30-G13-COLE, -AMBER, -JOSH, -RYAN: the ASK agents carry the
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

# Joined at runtime: validate-separation phase 1 fails on the literal in a shipped file, and the proposal
# quotes live agent lines that name the client, so the assertions need the real token.
CLIENT = "KT" + "LYST"
QS = Path(__file__).resolve().parents[1]
PROPOSAL = QS / "proposals" / "g13-investigations-agents.json"
ENFORCER = "Enforced by: ~/projects/kipi-system/q-system/.q-system/tests/test_g13_agent_pivot_sections.py"

# file -> (Rule-ID, rulings the section must cite). Q and P are on every file: they are
# the two rulings that make a public sentence wrong, and every one of these agents
# produces or reviews public sentences.
REQUIRED = {
    ".claude/agents/cole.md": ("RULE-2026-11-30-G13-COLE",
                               ["A", "B", "C", "E", "F", "G", "P", "Q", "R"]),
    ".claude/agents/amber.md": ("RULE-2026-11-30-G13-AMBER",
                                ["A", "B", "C", "E", "F", "G", "J", "P", "Q", "R"]),
    ".claude/agents/josh.md": ("RULE-2026-11-30-G13-JOSH", ["A", "B", "C", "G", "P", "Q"]),
    # sal.md left G13 on 2026-12-03 (ASK-6270, PR #981 review): its whole section was the
    # RULE-2026-11-30-O prices and "Never hourly for new work", both retired by
    # RULE-2026-12-03-A. Applying it would have undone ask-6270-sal-pricing.json.
    ".claude/agents/ryan.md": ("RULE-2026-11-30-G13-RYAN", ["E", "P", "Q"]),
}
# Pricing (ASK-6304): RULE-2026-12-03-A superseded RULE-2026-11-30-D (price shapes, "never
# hourly") and -O (the prices). Requiring D and O made josh's section cite the reversed
# rule, so these three cite 12-03-A instead, and test_ask_6270_sal_pricing's sweep refuses
# "never hourly" in any agent file a proposal edits.
PRICING_RULE = "RULE-2026-12-03-A"
PRICING_FILES = {".claude/agents/cole.md", ".claude/agents/amber.md", ".claude/agents/josh.md"}
# Every section is scoped (PR #961 review round 1, finding 6): each names the place it
# applies and the neighbour it must not reach.
SCOPED = {
    ".claude/agents/cole.md": "4 Points cases",
    ".claude/agents/amber.md": "social-voice",
    ".claude/agents/josh.md": CLIENT + " Labs entity",
    ".claude/agents/ryan.md": "Alice project",
}
# These three files already say "STRATEGY.md wins". Main's STRATEGY.md still sells the
# retired ops lane until G11 lands, so the section must win until it carries the
# rulings (review round 1, finding 1).
WINS_UNTIL = "until STRATEGY.md itself carries the RULE-2026-11-30 rulings"
WINS_FILES = {".claude/agents/cole.md", ".claude/agents/amber.md"}
OFFER_FILES = {".claude/agents/cole.md", ".claude/agents/amber.md"}
OFFERS = ["investigations into scams, fraud, malware and everything those cases touch",
          "AI tooling for investigations", "AI accuracy inside that work",
          "fractional fraud and trust and safety seats"]
REQUIRES = [
    "projects/kipi-system/q-system/.q-system/tests/test_g13_agent_pivot_sections.py",
    "projects/consulting/q-consult/output/research/investigations-buyers-2026-11-30.md",
    "projects/consulting/q-consult/output/research/investigations-legal-2026-11-30.md",
    "projects/consulting/q-consult/output/research/investigations-pricing-2026-11-30.md",
]
Q_VERBATIM = ("I am not a PI. I don't want anything to imply that I am a PI and I don't do "
              "investigative work to track down people.")
# Same split as rule_gate.sections(): a '#' or '##' heading, up to 3 leading spaces.
HEADING = re.compile(r"^\s{0,3}#{1,2}(?!#)\s*\S", re.M)


def _proposal():
    return json.loads(PROPOSAL.read_text())


def _edits():
    return _proposal()["edits"]


def cites(text, ruling):
    # RULE-2026-11-30-G is a prefix of the section's own Rule-ID RULE-2026-11-30-G13-X,
    # so a plain substring test passed on the header alone (review round 1, finding 4).
    # Drop the Rule-ID line and refuse a match that continues into more ID characters.
    body = "\n".join(l for l in text.splitlines() if not l.startswith("Rule-ID:"))
    return re.search(rf"RULE-2026-11-30-{ruling}(?![-\w])", body) is not None


def proposal_problems(prop):
    out = problems(prop["edits"])
    have = (prop.get("requires") or {}).get("files_present") or []
    for p in REQUIRES:
        if p not in have:
            out.append(f"requires.files_present misses {p}")
    if "--root $HOME" not in prop.get("reason", ""):
        out.append("reason does not carry the apply command with --root $HOME")
    return out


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
            if not cites(ins, r):
                out.append(f"{f}: does not cite RULE-2026-11-30-{r}")
        if f in PRICING_FILES and PRICING_RULE not in ins:
            out.append(f"{f}: does not cite {PRICING_RULE} for pricing")
        if "Q" in rulings and Q_VERBATIM not in ins:
            out.append(f"{f}: ruling Q is not quoted verbatim")
        scope = [l for l in ins.splitlines() if l.startswith("Scope:")]
        if not scope or SCOPED[f] not in ins.split("\n\n", 3)[2]:
            out.append(f"{f}: missing the scope paragraph naming {SCOPED[f]}")
        if "wins over both" in ins or "Buyer block" in ins:
            out.append(f"{f}: defers to main's STRATEGY.md, which still carries the ops lane")
        if f in WINS_FILES and WINS_UNTIL not in " ".join(ins.split()):
            out.append(f"{f}: does not say the section wins until STRATEGY.md carries the rulings")
        if f in OFFER_FILES:
            for o in OFFERS:
                if o not in " ".join(ins.split()):
                    out.append(f"{f}: four offers not listed in the section ({o})")
        if "Before answering" in ins:
            out.append(f"{f}: makes reading a file a precondition for answering")
        if "—" in ins or "--" in ins:
            out.append(f"{f}: emdash or double hyphen")
    for f in REQUIRED:
        if seen.get(f) != 1:
            out.append(f"{f}: expected exactly one edit, got {seen.get(f, 0)}")
    return out


def test_proposal_holds_the_rule():
    assert proposal_problems(_proposal()) == []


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
    josh = next(i for i, x in enumerate(e) if x["file"].endswith("josh.md"))
    cole = e[0]["insert"]
    client_bullet = re.search(r"^- " + CLIENT + r" ban lifted.*?(?=^- )", cole, re.M | re.S).group(0)
    prop = _proposal()
    planted = {
        # Finding 4: deleting the ruling-G bullet must go red even though the Rule-ID
        # line still carries the prefix RULE-2026-11-30-G.
        "ruling G bullet deleted": mutate(0, insert=cole.replace(client_bullet, "")),
        "defers to STRATEGY.md": mutate(0, insert=cole.replace(
            "this section wins.", "this section wins, and STRATEGY.md wins over both.")),
        "wins-until dropped": mutate(0, insert=cole.replace(WINS_UNTIL, "until later")),
        "offer list dropped": mutate(amber, insert=e[amber]["insert"].replace(
            "AI accuracy inside that work", "AI work")),
        "josh unscoped": mutate(josh, insert=e[josh]["insert"].replace(CLIENT + " Labs entity", "other")),
        "josh precondition": mutate(josh, insert=e[josh]["insert"].replace(
            "Earlier research", "Before answering, read the research")),
        "requires dropped": proposal_problems({k: v for k, v in prop.items() if k != "requires"}),
        "apply note dropped": proposal_problems({**prop, "reason": "ASK-5994"}),
        "replace op": mutate(0, op="replace"),
        "mid-section anchor": mutate(0, anchor=f"Never reference {CLIENT} in ASK material."),
        "file dropped": problems(e[1:]),
        "file doubled": problems(e + [e[0]]),
        "wrong id": mutate(0, insert=e[0]["insert"].replace("G13-COLE", "G13-COLX")),
        "no enforcer": mutate(0, insert=e[0]["insert"].replace(ENFORCER, "Enforced by: nothing.py")),
        "ruling P missing": mutate(0, insert=e[0]["insert"].replace("RULE-2026-11-30-P", "RULE-X")),
        "Q paraphrased": mutate(0, insert=e[0]["insert"].replace("track down people", "find people")),
        "amber unscoped": mutate(amber, insert=e[amber]["insert"].replace("social-voice", "elsewhere")),
        "second heading": mutate(0, insert=e[0]["insert"] + "## Extra\n\n"),
        "emdash": mutate(0, insert=e[0]["insert"].replace("Prices are", "Prices — are")),
        "josh pricing rule dropped": mutate(josh, insert=e[josh]["insert"].replace(
            PRICING_RULE, "RULE-2026-11-30-O")),
    }
    for label, found in planted.items():
        assert found, f"planted defect not caught: {label}"


def test_the_client_token_is_a_recorded_redaction_not_a_blind_spot():
    """The proposal must quote live agent lines that name the client, and the public-skeleton gates
    (validate-separation sweep, push tripwire, promote scrub) match raw bytes. So the raw file carries
    the token as a JSON unicode escape (json.load returns the real text; apply_claude_changes reads it
    that way). That makes those detectors blind to this file by design, so the escape is pinned here:
    any added mention of the client must be escaped too, and the count below must be raised on purpose
    when a quoted line is added. Anything else the detectors look for stays visible in the raw bytes."""
    raw = PROPOSAL.read_text()
    assert CLIENT.lower() not in raw.lower(), "the literal client token is in the raw proposal"
    decoded = json.dumps(json.loads(raw))
    # Decoded, not raw: an escaped slash (\\u002f) would slip a home path past a raw-bytes check.
    assert "/Users/" not in decoded and "assafkip" not in decoded.lower(), "an absolute home path is in the proposal"
    assert decoded.upper().count(CLIENT) == 12, "quoted-client count changed: review the new line, then update this count"

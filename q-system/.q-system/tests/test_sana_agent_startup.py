"""RULE-2026-11-13-LEAN: what a sana subagent loads at start-up (ASK-4747 step 3).

The sana agent definition lives under ~/.claude/agents/, out of a test's reach (a
live path). What the repo holds is the decision (`sana-startup.json`) and the
proposal that applies it (`proposals/sana-lean-startup.json`). This test pins the
two together and ratchets the deny list:

- the proposal's frontmatter line is generated from the decision file, never
  hand-edited apart from it (two copies drift; one did in PR #792's numbers);
- the servers builders were measured calling stay allowed;
- the measured deny set may grow, never shrink (a shrink brings back up to
  32k tokens per request, re-read on every request of every build);
- every entry is a server-level spec, because a prefix wildcard was measured to
  remove nothing (109,109 tokens with `mcp__claude_ai_*`, 109,108 without).

The rule_gate reads this file as the enforcer named in sana.md's preamble.
"""
import json
from pathlib import Path

import pytest

QS = Path(__file__).resolve().parents[1]
DECISION = QS / "sana-startup.json"
PROPOSAL = QS / "proposals" / "sana-lean-startup.json"

# Measured 2026-11-13 over 14 sana build transcripts: 0 calls to each of these.
MEASURED_DENY = {
    "base44", "claude_ai_Anthropic_Economic_Index", "claude_ai_Claude_Docs", "claude_ai_Era_Context",
    "claude_ai_Google_Calendar", "claude_ai_Google_Docs", "claude_ai_Google_Drive",
    "claude_ai_Google_Sheets", "claude_ai_Google_Slides", "claude_ai_Notion", "claude_ai_Resend",
    "claude_ai_Scholar_Gateway", "claude_ai_Slack", "claude_ai_Supabase", "claude_ai_Vercel",
    "claude_ai_Firecrawl", "claude_ai_Canva", "claude_ai_Figma", "claude_ai_Financial_Datasets",
    "claude_ai_Mermaid_Chart", "claude_ai_Replit", "claude_ai_Claude_Academy", "granola", "publer",
    "apify", "supabase", "playwright", "claude-in-chrome", "computer-use", "easel", "google-home",
    "plugin_chrome-devtools-mcp_chrome-devtools", "plugin_kipi-core_kipi",
    "plugin_small-business_shopify", "plugin_context7_context7", "plugin_kipi-notebooklm_notebooklm",
    "plugin_posthog_posthog", "plugin_slack_slack", "plugin_vercel_vercel",
}
# Called by builds: linear 13 of 14 runs, claude_ai_Gmail 1 of 14.
MEASURED_KEEP = {"linear", "claude_ai_Gmail"}


def _decision():
    return json.loads(DECISION.read_text())


def _deny_line():
    edits = json.loads(PROPOSAL.read_text())["edits"]
    lines = [e["insert"] for e in edits if e["insert"].startswith("disallowedTools:")]
    assert len(lines) == 1, "exactly one disallowedTools edit"
    return lines[0]


def test_proposal_line_is_generated_from_the_decision():
    d = _decision()
    want = "disallowedTools: " + ", ".join("mcp__" + s for s in d["deny_mcp_servers"]) + "\n"
    assert _deny_line() == want


def test_builders_servers_stay_allowed():
    d = _decision()
    assert set(d["keep_mcp_servers"]) >= MEASURED_KEEP
    assert not set(d["keep_mcp_servers"]) & set(d["deny_mcp_servers"]), "a server is kept or denied, never both"
    assert all(d["keep_mcp_servers"][s].strip() for s in MEASURED_KEEP), "each kept server says why"


def test_deny_set_only_grows():
    assert set(_decision()["deny_mcp_servers"]) >= MEASURED_DENY


def test_every_entry_is_a_server_level_spec():
    for spec in _deny_line()[len("disallowedTools: "):].strip().split(", "):
        assert spec.startswith("mcp__")
        server = spec[len("mcp__"):]
        assert server and "*" not in server and "__" not in server, spec


def test_proposal_is_additive_and_scoped_to_the_sana_agent():
    p = json.loads(PROPOSAL.read_text())
    assert {e["file"] for e in p["edits"]} == {".claude/agents/sana.md"}
    assert {e["op"] for e in p["edits"]} <= {"insert_after", "insert_before"}
    preamble = [e for e in p["edits"] if "Rule-ID:" in e["insert"]]
    assert preamble and "RULE-2026-11-13-LEAN" in preamble[0]["insert"]
    assert "test_sana_agent_startup.py" in preamble[0]["insert"]


# ASK-6056: omitClaudeMd. The 2026-11-13 decision kept the CLAUDE.md files; the
# founder-approved token cut (RULE-2026-11-30-A) reversed it. The flag lives in the
# decision file and the proposal is generated from it, so the two cannot drift the
# way PR #792's numbers did.
OMIT_PROPOSAL = QS / "proposals" / "sana-omit-claude-md.json"
# Separate file: the engine refuses a partly applied proposal, and the key landed first.
BLOCK_PROPOSAL = QS / "proposals" / "sana-fleet-rules-block.json"
# Separate file: the live agent has the older bullets, so a longer block proposal would duplicate them.
SIZE_PROPOSAL = QS / "proposals" / "sana-size-line.json"


def _omit_edits():
    return [e for f in (OMIT_PROPOSAL, BLOCK_PROPOSAL, SIZE_PROPOSAL)
            for e in json.loads(f.read_text())["edits"]]


def _frontmatter(text):
    assert text.startswith("---\n")
    return text.split("---\n", 2)[1]


def test_omit_claude_md_proposal_matches_the_decision():
    d = _decision()
    assert d["omit_claude_md"] is True
    assert d["omit_claude_md_why"].strip(), "the reversal says why"
    assert "omitClaudeMd" not in d["not_cut"], "a choice is cut or not_cut, never both"
    edits = _omit_edits()
    assert edits[0]["insert"] == "omitClaudeMd: true\n"
    assert "".join(e["insert"] for e in edits[1:]) == d["fleet_rules_block"]


def test_omit_claude_md_proposal_is_additive_on_sana_only():
    edits = _omit_edits()
    assert {e["file"] for e in edits} == {".claude/agents/sana.md"}
    assert {e["op"] for e in edits} <= {"insert_after", "insert_before"}


def test_omit_key_anchor_is_pinned_to_frontmatter():
    # Round 1 of PR #956: the anchor was the bare line "memory: user\n". On an agent
    # file holding that text in its body, the engine inserted the key there and said
    # "OK applied", with the flag inert. The anchor now starts at the opening "---".
    anchor = _omit_edits()[0]["anchor"]
    assert anchor.startswith("---\nname: sana\n")
    assert "\n---" not in anchor, "the anchor ends inside the frontmatter"


def test_omit_key_never_lands_in_the_body():
    import sys
    sys.path.insert(0, str(QS / "scripts"))
    import apply_claude_changes as engine
    edit = _omit_edits()[0]
    good = edit["anchor"] + "disallowedTools: x\n---\n\n# Sana\n"
    new, _ = engine.apply_edit(good, edit, ".claude/agents/sana.md")
    assert "omitClaudeMd: true" in _frontmatter(new)
    body_only = "---\nname: sana\n---\n\nIts memory: user\n"
    try:
        engine.apply_edit(body_only, edit, ".claude/agents/sana.md")
    except engine.Refusal:
        return
    raise AssertionError("a body-only 'memory: user' must be refused, not edited")


def test_fleet_rules_block_covers_the_rules_a_builder_needs():
    block = _decision()["fleet_rules_block"]
    for must in ("git worktree", "Linear id", "spillover add", "Same failure twice", "Cap 3 rounds",
                 "changed lines", "same fault everywhere", "- [ ] Part 1:", "**Parts:**"):
        assert must in block, must
    # rule_gate reverted a headed block that reused RULE-2026-11-13-LEAN (one Rule-ID
    # per section). The block lives in the preamble that rule's lines already cover:
    # no heading of its own, no Rule-ID of its own, inserted right above those lines.
    assert "Rule-ID" not in block
    assert not any(line.startswith("#") for line in block.splitlines())
    for edit in _omit_edits()[1:]:
        assert edit["op"] == "insert_before"
        assert edit["anchor"] == "Rule-ID: RULE-2026-11-13-LEAN\n"


def test_size_line_brings_an_older_agent_file_to_the_record():
    import sys
    sys.path.insert(0, str(QS / "scripts"))
    import apply_claude_changes as engine
    omit, block, size = _omit_edits()
    text = omit["anchor"] + "---\n\nPreamble.\n\n" + block["insert"] + size["anchor"]
    d = _decision()
    assert d["fleet_rules_block"] not in text
    new, already = engine.apply_edit(text, size, ".claude/agents/sana.md")
    assert not already
    assert d["fleet_rules_block"] in new
    assert new.count("Fleet rules. You start without CLAUDE.md") == 1
    assert engine.apply_edit(new, size, ".claude/agents/sana.md") == (new, True)


WHOLE_PROPOSAL = QS / "proposals" / "sana-whole-first.json"


def _whole_edit():
    edits = json.loads(WHOLE_PROPOSAL.read_text())["edits"]
    assert len(edits) == 1
    return edits[0]


def test_whole_first_proposal_is_generated_from_the_record():
    d = _decision()
    assert _whole_edit()["insert"] == d["whole_first_block"]
    assert d["whole_first_block_why"].strip()


def test_whole_first_proposal_is_additive_on_sana_only():
    e = _whole_edit()
    assert e["file"] == ".claude/agents/sana.md"
    assert e["op"] == "insert_before"
    assert e["anchor"] == "## Do not circle (founder-directed 2026-10-05)\n"


def test_whole_first_section_carries_its_own_rule_id_once():
    insert = _whole_edit()["insert"]
    assert len([line for line in insert.splitlines() if line.startswith("## ")]) == 1
    assert [line for line in insert.splitlines() if line.startswith("Rule-ID:")] == [
        "Rule-ID: RULE-2026-12-29-WHOLE-FIRST"]
    assert len([line for line in insert.splitlines() if line.startswith("Enforced by:")]) == 1
    assert insert.endswith("\n\n")


def test_an_agent_file_without_the_section_gains_it_once():
    import sys
    sys.path.insert(0, str(QS / "scripts"))
    import apply_claude_changes as engine
    e = _whole_edit()
    block = e["insert"]
    text = "---\nname: sana\n---\n\n## Definition of done\n\nShip it.\n\n" + e["anchor"] + "Keep the circle closed.\n"
    new, already = engine.apply_edit(text, e, ".claude/agents/sana.md")
    assert already is False
    assert new.count(block) == 1
    assert new.replace(block, "") == text
    assert _frontmatter(new) == _frontmatter(text)
    assert new.count(block + e["anchor"]) == 1
    assert engine.apply_edit(new, e, ".claude/agents/sana.md") == (new, True)
    with pytest.raises(engine.Refusal):
        engine.apply_edit(text.replace(e["anchor"], ""), e, ".claude/agents/sana.md")


@pytest.mark.outside_state("reads the live ~/.claude/agents/sana.md, which no commit here can "
                           "change; fleet-health-daily.py runs it daily (ASK-7719)")
def test_live_sana_agent_carries_the_decision():
    # Ties the record to the file the CLI reads, so a re-cut sana.md (ASK-6034) that
    # drops the key or the block goes red here. Read-only; skipped where it is absent.
    import os
    live = Path(os.path.expanduser("~/.claude/agents/sana.md"))
    if not live.is_file():
        pytest.skip("no live sana agent on this machine")
    text = live.read_text()
    d = _decision()
    assert ("omitClaudeMd: true" in _frontmatter(text)) is d["omit_claude_md"]
    assert d["fleet_rules_block"] in text
    assert text.count(d["whole_first_block"]) == 1


# ---- ASK-6034: built-in tool allowlist ------------------------------------------------
TOOLS_PROPOSAL = QS / "proposals" / "sana-tools-allowlist.json"
# Called by sana subagents in the 7 days to 2026-11-30 (137 runs). An allowlist that
# drops one of these takes a tool away from a run that was measured needing it.
MEASURED_CALLED = {
    "Bash", "Write", "Read", "Edit", "ToolSearch", "Monitor", "TaskStop", "REPL", "Poll", "Skill",
    "searchTools", "Agent", "bash", "Grep", "describeTool", "Glob", "Yield", "SendMessage",
    "EnterWorktree", "mcp__linear", "mcp__miyo",
}
# 0 calls in the same window. Artifact alone was 37,533 of 53,319 builtin chars.
MEASURED_UNUSED = {"Artifact", "ListAgents", "ReportFindings", "SubagentHandback", "advisor"}


def _tools_edit():
    edits = json.loads(TOOLS_PROPOSAL.read_text())["edits"]
    assert len(edits) == 1
    return edits[0]


def _allow(d=None):
    d = d or _decision()
    return d["tools_allow_builtin"] + ["mcp__" + s for s in d["keep_mcp_servers"]]


def test_tools_line_is_generated_from_the_decision():
    assert _tools_edit()["insert"] == "tools: " + ", ".join(_allow()) + "\n"


def test_every_tool_a_run_called_stays():
    d = _decision()
    assert MEASURED_CALLED <= set(_allow(d))
    assert set(d["tools_measured"]) - {"_"} <= set(_allow(d)), "a measured tool is missing from the line"


def test_unused_tools_and_denied_servers_stay_out():
    d = _decision()
    allow = set(_allow(d))
    assert not allow & MEASURED_UNUSED
    assert not allow & {"mcp__" + s for s in d["deny_mcp_servers"]}, "a denied server is allowed"
    assert all(d["tools_dropped"][t].strip() for t in MEASURED_UNUSED), "each drop says why"


def test_deferred_tools_keep_their_loader():
    # MCP tools and Monitor/TaskStop/SendMessage arrive deferred; without ToolSearch a
    # run sees their names and cannot call one (the probe: select:mcp__linear__whoami).
    allow = _allow()
    assert any(t.startswith("mcp__") for t in allow)
    assert "ToolSearch" in allow


def test_kept_servers_are_server_level_specs():
    for spec in _allow():
        if spec.startswith("mcp__"):
            server = spec[len("mcp__"):]
            assert server and "*" not in server and "__" not in server, spec


def test_tools_proposal_is_additive_on_sana_only():
    e = _tools_edit()
    assert e["file"] == ".claude/agents/sana.md"
    assert e["op"] == "insert_after"
    omit = _omit_edits()[0]
    assert e["anchor"] == omit["anchor"] + omit["insert"], "anchored on the frontmatter through omitClaudeMd"


def test_tools_line_never_lands_in_the_body():
    # Same engine call the apply makes. A sana.md whose omitClaudeMd line is gone (the
    # rollback) must refuse, not put the tools line somewhere the CLI does not read.
    import sys
    sys.path.insert(0, str(QS / "scripts"))
    import apply_claude_changes as engine
    e = _tools_edit()
    good = e["anchor"] + "disallowedTools: x\n---\n\n# Sana\n"
    new, _ = engine.apply_edit(good, e, ".claude/agents/sana.md")
    assert e["insert"].strip() in _frontmatter(new).splitlines()
    rolled_back = good.replace("omitClaudeMd: true\n", "")
    try:
        engine.apply_edit(rolled_back, e, ".claude/agents/sana.md")
    except engine.Refusal:
        return
    raise AssertionError("no omitClaudeMd anchor must refuse, not edit")


@pytest.mark.outside_state("reads the live ~/.claude/agents/sana.md, which no commit here can "
                           "change; fleet-health-daily.py runs it daily (ASK-7719)")
def test_live_sana_agent_carries_the_allowlist():
    # The record is only true if the file the CLI loads matches it. Set comparison: a
    # later add-a-tool insert puts its name at the front of the line.
    import os
    live = Path(os.path.expanduser("~/.claude/agents/sana.md"))
    if not live.is_file():
        pytest.skip("no live sana agent on this machine")
    lines = [l for l in _frontmatter(live.read_text()).splitlines() if l.startswith("tools: ")]
    assert len(lines) == 1, "exactly one tools: line in the live frontmatter"
    assert set(lines[0][len("tools: "):].split(", ")) == set(_allow())

#!/usr/bin/env python3
"""research-mode names web sources a session can actually reach (ASK-6000).

Scar, 2026-11-30: the skill's Level 2 ("preferred for all web research") called
mcp__perplexity__perplexity_ask, while kipi-system's settings.local.json had
perplexity in disabledMcpjsonServers. The step the skill leaned on could not
run, and in 90 days of transcripts the skill never loaded once. Firecrawl, the
account connector, answered calls the same day, so Level 2 points there, with
the built-in WebSearch as the fallback for a session where the connector is not
attached. settings.local.json is gitignored, so this test pins the skill text
and the scripts it names, not the local switch.

This test also supersedes the memory note feedback_research_tools ("on research,
use Perplexity first"): it pins that research-mode calls no Perplexity tool, so
that note's ruling now lives here as Firecrawl first, WebSearch as the fallback.
"""
# prompt-only-enforcement-skip: this file IS the executable check; it names skill text it asserts on.
import re
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REPO = SKILL_DIR.parents[3]
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
COMMAND = (SKILL_DIR / "commands" / "q-research.md").read_text(encoding="utf-8")


def level(text: str, n: str) -> str:
    """The body of one '**Level <n> --' block, up to the next Level or heading."""
    m = re.search(rf"\*\*Level {re.escape(n)} --(.*?)(?=\n\*\*Level |\n#)", text, re.S)
    return m.group(1) if m else ""


class ResearchModeSources(unittest.TestCase):
    def test_no_disabled_perplexity_server(self):
        for name, text in (("SKILL.md", SKILL), ("q-research.md", COMMAND)):
            self.assertNotIn("mcp__perplexity", text, f"{name} still calls the disabled Perplexity server")

    def test_level2_is_firecrawl_search(self):
        body = level(SKILL, "2")
        self.assertTrue(body, "no Level 2 block found")
        self.assertIn("mcp__claude_ai_Firecrawl__firecrawl_search", body)

    def test_level2_names_a_builtin_fallback(self):
        # A session without the connector still needs a web step that exists.
        self.assertIn("WebSearch", level(SKILL, "2"))
        self.assertNotRegex(SKILL, r"WebSearch is deprecated")

    def test_named_scripts_exist(self):
        paths = set(re.findall(r"`(q-system/[\w./-]+\.py)", SKILL))
        self.assertTrue(paths, "expected the skill to name at least one script")
        for p in paths:
            self.assertTrue((REPO / p).is_file(), f"SKILL.md names {p}, which does not exist")

    def test_level_parser_sees_a_known_block(self):
        # Control: the parser must find Level 1, so an empty Level 2 is a real miss.
        self.assertIn("Grep", level(SKILL, "1"))


if __name__ == "__main__":
    unittest.main()

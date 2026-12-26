#!/usr/bin/env python3
"""Every slash command the project instructions list must resolve to a file (ASK-1925).

WHY: CLAUDE.md listed `/q-debrief` as "highest priority" for eight months after
69bf969d (2026-03-23) deleted .claude/commands/q-debrief.md. A session that read
the list and typed the command got nothing, and PR #387, which tried to restore
the file, sat unmerged until it closed for inactivity. A doc line that names a
command is a claim, and nothing checked the claim.

SKELETON ONLY: root CLAUDE.md and AGENTS.md are instance-authored and the fleet
sync never ships them, so this test is declared in capability/skeleton_only
(PR #1036 r1: 13 of 13 instances have no such section).

The resolver looks only inside this repo (plugins/*/commands, plugins/*/skills,
.claude/commands, .claude/skills), because CI has no ~/.claude. The commands
in KNOWN_DEAD were already dead when this test landed. They are held, not
accepted: spillover sp-73cb3caa owns them, and test_known_dead_is_still_dead
fails the day one of them resolves, so the list can only shrink.

RULE-2026-12-26-CMDLIST (was RULE-2026-12-22-CMDLIST): this test is the enforcer CLAUDE.md's "## Commands" names. The
rule gate reverted that section in every main checkout while it named none (ASK-6093).
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCS = ("CLAUDE.md", "AGENTS.md")
# Any backticked /name in the section, not only a bullet's first token: CLAUDE.md
# already names `/improve` mid-line, and a stale name there passed (PR #1036 r1).
CMD_LINE = re.compile(r"`/([a-z][a-z0-9-]*\*?)`")

# sp-73cb3caa: dead before ASK-1925. Remove an entry when its pointer is fixed.
KNOWN_DEAD = frozenset({
    "q-morning", "q-calibrate", "q-create", "q-plan", "q-engage",
    "q-market-*", "q-draft", "q-wrap", "q-handoff",
})


def commands_section(text: str) -> str:
    m = re.search(r"^## Commands\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


def listed(doc: Path) -> list[str]:
    return CMD_LINE.findall(commands_section(doc.read_text(encoding="utf-8")))


def resolves(name: str, root: Path = ROOT) -> bool:
    stem = name.rstrip("*")
    wild = name.endswith("*")
    pats = [f"plugins/*/commands/{stem}", f"plugins/*/skills/*/commands/{stem}",
            f".claude/commands/{stem}"]
    for p in pats:
        for hit in root.glob(p + ("*.md" if wild else ".md")):
            if hit.is_file():
                return True
    for p in (f"plugins/*/skills/{stem}", f".claude/skills/{stem}"):
        for hit in root.glob(p + ("*" if wild else "")):
            if (hit / "SKILL.md").is_file():
                return True
    return False


class CommandsResolve(unittest.TestCase):
    def test_resolver_can_fail(self):
        # Negative self-test: a resolver that says yes to everything passes the
        # real test for free. `say` is a known live command; the other is made up.
        self.assertTrue(resolves("say"))
        self.assertFalse(resolves("q-no-such-command-ask1925"))

    def test_sections_are_found(self):
        # An empty parse would make the main test pass vacuously.
        for doc in DOCS:
            self.assertGreater(len(listed(ROOT / doc)), 3, doc)

    def test_every_listed_command_resolves(self):
        bad = []
        for doc in DOCS:
            for name in listed(ROOT / doc):
                if name in KNOWN_DEAD:
                    continue
                if not resolves(name):
                    bad.append(f"{doc}: /{name}")
        self.assertEqual(bad, [], "listed with no command or skill file in this repo")

    def test_known_dead_is_still_dead(self):
        alive = sorted(n for n in KNOWN_DEAD if resolves(n))
        self.assertEqual(alive, [], "now resolves: drop it from KNOWN_DEAD")


def missing_paths(text: str, root: Path = ROOT) -> list[str]:
    """Backticked repo paths (a slash, or a root file by its extension) that are not in this repo."""
    named = re.findall(r"`([\w.][\w./-]*/[\w./-]*|[\w.-]+\.(?:py|sh|json|yml|md))`", text)
    return sorted({p for p in named if not (root / p).exists()})


class SecurityPage(unittest.TestCase):
    """RULE-2026-12-23-SECPAGE (ASK-7965): this test fails when the page lists a missing file
    or CLAUDE.md drops its link. A listed file that is gone reads as a protection we have."""

    def test_page_paths_exist_and_claude_md_links_it(self):
        text = (ROOT / "docs/SECURITY.md").read_text(encoding="utf-8")
        self.assertEqual(missing_paths(text), [], "listed in docs/SECURITY.md, missing here")
        self.assertIn("`docs/SECURITY.md`", (ROOT / "CLAUDE.md").read_text(encoding="utf-8"))
        # Negative self-test: the finder sees a path that is gone.
        self.assertEqual(missing_paths("`q-system/no-such-guard.py`"), ["q-system/no-such-guard.py"])
        self.assertEqual(missing_paths("`no-such-root.yml`"), ["no-such-root.yml"])


if __name__ == "__main__":
    sys.exit(unittest.main())

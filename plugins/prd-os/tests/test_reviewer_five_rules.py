"""The prd-os and kipi-dsse review prompts carry the five reviewer rules (ASK-6627).

Why: kipi-system's reviewer prompt told the model to find something, 0 of 101
reviews returned zero findings, and PRs spent every round without landing. The
founder ruled the same five rules land in prd-os and kipi-dsse (2026-12-09), with
no booster words. This pins the text the reviewers are handed, file by file, so a
later edit that drops a rule or adds a booster goes red.
"""
import re
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[2]

RULES = (
    "Report only what would hurt",
    "A pattern is one finding",
    "Later rounds review only the delta",
    "A closed finding stays closed",
    "Zero findings approves",
)
BOOSTERS = re.compile(r"\b(ALWAYS|MUST|CRITICAL|IMPORTANT)\b")

# file -> how many times each rule appears (issue-review hands it to two passes)
FILES = {
    "prd-os/commands/prd-review.md": 1,
    "prd-os/skills/prd-os/SKILL.md": 1,
    "prd-os/templates/gap-classes.md": 1,
    "prd-os/personas/skeptic.md": 1,
    "kipi-dsse/commands/issue-review.md": 2,
}


def rule_gaps(text, times):
    """Rules seen fewer than `times` times (case-insensitive, prose may lowercase them)."""
    low = text.lower()
    return [r for r in RULES if low.count(r.lower()) < times]


@pytest.mark.parametrize("rel,times", sorted(FILES.items()))
def test_each_review_prompt_carries_the_five_rules(rel, times):
    text = (PLUGINS / rel).read_text()
    assert rule_gaps(text, times) == [], f"{rel} is missing reviewer rules"


@pytest.mark.parametrize("rel", sorted(FILES))
def test_no_booster_words(rel):
    hits = BOOSTERS.findall((PLUGINS / rel).read_text())
    assert hits == [], f"{rel} carries booster words: {hits}"


def test_checker_catches_a_dropped_rule():
    # Negative self-test: the checker has to see a missing rule, or the pins above prove nothing.
    text = (PLUGINS / "prd-os/commands/prd-review.md").read_text()
    assert rule_gaps(text.replace("A closed finding stays closed", "x"), 1) == ["A closed finding stays closed"]

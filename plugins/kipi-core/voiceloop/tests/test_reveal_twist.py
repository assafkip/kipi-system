#!/usr/bin/env python3
"""The reveal shape, "they saw X, it was actually Y", refused in final text (ASK-6730).

Why this file: the founder ruled the setup-then-twist about the real cause an AI
trope on 2026-12-09. The pattern is narrow on purpose, because his own published
posts use the bare halves ("turns out", "it wasn't. It was", and "actually" in 76
rows). The corpus sweep lives on the instance side (`test_slop_shapes.py`), since
this package ships to a public mirror without his corpus. This file holds the
synthetic half: the reveal fires, the bare halves pass, and one sentence is reported
once, not twice by neighbouring shapes.
"""
import os
import sys

PKG_PARENT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if PKG_PARENT not in sys.path:
    sys.path.insert(0, PKG_PARENT)

import pytest  # noqa: E402

from voiceloop import slop_shapes  # noqa: E402

RULE = "slop-reveal-twist"

REVEALS = (
    "They saw X. It was actually Y.",
    "They saw X, it was actually Y.",
    "It looked like a billing bug. It was actually a resale ring.",
    "Turned out it was a resale ring.",
    "The refunds spiked. Turns out it was the cron job.",
    "What looked like a billing bug turned out to be a resale ring.",
    "What looked like churn was actually a resale ring.",
    "It wasn't a billing bug, it was a resale ring.",
    "It wasn’t a billing bug, it was a resale ring.",
    "It wasn't a billing bug. It was actually a resale ring.",
    "The team thought it was a config issue. It was really a fraud ring.",
    "Everyone assumed it was bots, but it was actually one reseller.",
    "It looked like a billing bug. It turned out to be a resale ring.",
    "They saw X — it was actually Y.",
)

#: Ordinary "actually" and the bare halves his own posts use. Reworded, never
#: verbatim: this file ships public.
ORDINARY = (
    "The job actually ran.",
    "Did the fix actually land?",
    "What you actually get is a tool that does what you described.",
    "It was actually fine, the queue drained by noon.",
    "I saw the alert at 9. The queue was empty by noon.",
    "It wasn't. It was a backlog I had labeled as a plan.",
    "Turns out it wasn't reading the case. It was reading where the case sat.",
    "The flag turned out wrong more than half the time.",
    "Figuring out what was actually happening took a week.",
)


@pytest.mark.parametrize("draft", REVEALS)
def test_the_reveal_is_refused(draft):
    rules = [v["rule"] for v in slop_shapes.check(draft)]
    assert RULE in rules, f"reveal passed: {draft!r}"


@pytest.mark.parametrize("draft", REVEALS)
def test_one_sentence_is_reported_once(draft):
    """The neighbours (contrast-bridge, redefinition-close) are present tense; this
    shape is past tense, so a reveal never earns two rows for one sentence."""
    rules = [v["rule"] for v in slop_shapes.check(draft)]
    assert rules == [RULE], rules


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_actually_and_bare_halves_pass(text):
    assert slop_shapes.check(text) == [], text


def test_the_instead_line_tells_the_reviser_what_to_write():
    instead = next(i for n, _p, i in slop_shapes.SHAPES if n == RULE)
    assert "plainly" in instead and len(instead.split()) >= 10

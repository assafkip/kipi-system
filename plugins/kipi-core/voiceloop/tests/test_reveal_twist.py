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
    "It looked like a billing bug. Turned out it was a resale ring.",
    "Everyone blamed a bug. Turns out it was the cron job.",
    "I thought it was the index. Turned out to be the lock.",
    "What looked like churn turns out to be a resale ring.",
    # Contracted copula, both apostrophes (PR 1075 review round 1, finding 2).
    "It looked like a billing bug. It's actually a resale ring.",
    "They saw a churn problem. It’s actually a resale ring.",
    "They saw bots. They're actually one reseller.",
    "The team thought it was a config issue. It's really a fraud ring.",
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
    # No setup, so no reveal (PR 1075 review round 1, findings 1 and 3).
    "Turned out it was a resale ring.",
    "Turns out they were right about the index.",
    "I read the changelog. Turns out this was fixed in 2.4.1.",
    "Turns out it is a known Postgres behaviour.",
    "I thought the migration would take an hour. It was really slow.",
    # "really" as an intensifier in arm 2 (voice-loop PR 11 review).
    "What looked like a quick fix was really slow.",
    "What felt like an hour was really closer to ten minutes.",
    # "just" is an adverb, not a noun phrase (kipi-system PR 1076 review).
    "I thought the migration would take an hour. It was really just slow.",
    "What looked like a quick fix was really just slow.",
)

#: Present-tense negation reveals belong to slop-contrast-bridge. One row, not two
#: (voice-loop PR 11 review: each of these used to earn both rules).
CONTRAST_BRIDGE_OWNS = (
    "It's not what they saw. It's actually a resale ring.",
    "That is not what we thought. It is actually a resale ring.",
    "It's not the bug they filed as a timeout. It's actually a resale ring.",
)


#: A negation that contrast-bridge does NOT report must not switch this rule off
#: (kipi-system PR 1076 review: each of these went to zero rows).
NEGATION_THEN_PAST_TWIST = (
    "It's not what they saw. It was actually a resale ring.",
    "It's not a mystery: they saw a timeout, it was actually a resale ring.",
    "That's not what the team thought. It was actually a resale ring.",
    "It's not the bug they filed as a timeout, it was actually a resale ring.",
    # A long lead-in before the setup verb (review finding 2).
    "After " + "a long and winding week of chasing every alert across three regions, "
    * 3 + "they saw a timeout. It was actually a resale ring.",
)


#: The yield is scoped to the negation rows. A bare-word row on the same sentence
#: must not swallow the reveal (PR 1076 review round 2); both rows are reported.
@pytest.mark.parametrize("draft,other", (
    ("They thought the migration failed cleanly, but it was actually a resale ring.",
     "slop-cleanly"),
    ("They thought the retry was load-bearing, but it was actually a resale ring.",
     "slop-load-bearing"),
))
def test_a_bare_word_row_does_not_swallow_the_reveal(draft, other):
    rules = {v["rule"] for v in slop_shapes.check(draft)}
    assert rules == {other, RULE}, rules


@pytest.mark.parametrize("draft", (
    "They saw a timeout. It was really just a resale ring.",
    "What looked like a quick fix was really just a resale ring.",
    "It wasn't a capacity problem. It was really just a resale ring.",
))
def test_really_just_before_a_noun_phrase_is_still_the_reveal(draft):
    assert RULE in {v["rule"] for v in slop_shapes.check(draft)}, draft


@pytest.mark.parametrize("draft", NEGATION_THEN_PAST_TWIST)
def test_a_negation_nobody_else_reports_never_silences_the_reveal(draft):
    rules = [v["rule"] for v in slop_shapes.check(draft)]
    assert rules == [RULE], rules


def test_the_curly_negation_reveal_still_earns_exactly_one_row():
    """contrast-bridge is ASCII-only (its curly form hits his own writing), so the
    curly sentence stays with this row: caught once, never zero times."""
    rules = [v["rule"] for v in slop_shapes.check(
        "It’s not the bug they filed as a timeout. It’s actually a resale ring.")]
    assert rules == [RULE], rules


@pytest.mark.parametrize("draft", CONTRAST_BRIDGE_OWNS)
def test_a_present_tense_negation_reveal_is_reported_once(draft):
    rules = [v["rule"] for v in slop_shapes.check(draft)]
    assert rules == ["slop-contrast-bridge"], rules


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


def test_the_refusal_carries_the_instead_line_to_the_reviser():
    """Through check(), not the SHAPES literal: a test that reads only the literal
    stays green with the detector deleted (PR 1075 review round 1, finding 7)."""
    rows = slop_shapes.check("They saw X. It was actually Y.")
    detail = next(r["detail"] for r in rows if r["rule"] == RULE)
    assert "stated plainly" in detail and "Drop the setup and the twist" in detail


def test_the_instead_line_names_no_person():
    """It ships to every instance and a public mirror (review finding 6)."""
    instead = next(i for n, _p, i in slop_shapes.SHAPES if n == RULE)
    assert not _names_a_person(instead), instead


def _names_a_person(text):
    """Word tokens, punctuation stripped, so "(his words" and "Her corpus" count;
    the old whitespace split missed the first (voice-loop PR 11). Pronouns only:
    in the skeleton, test_no_founder_data.py refuses literal names across the
    plugin tree. The public voice-loop mirror does not carry that file, so there
    names are guarded at the source, before a copy is made."""
    import re
    words = set(re.findall(r"[a-z]+", text.lower()))
    return bool(words & {"he", "she", "his", "her", "him", "hers"})


@pytest.mark.parametrize("leak", (
    "a resale ring. (his words, 2026-12-09)",
    "a resale ring. Her corpus has 76 of these.",
))
def test_the_person_guard_catches_a_leak(leak):
    """Negative self-test: the guard above must be able to fail."""
    assert _names_a_person(leak)


#: The ordinary English forms of the same reveal (consulting PR 843 review round 1,
#: finding 3): 12 of 12 passed 1.13.101. The ruling's own instruction says "any
#: setup-then-twist about what the cause really was", so the rule is graded on that.
ORDINARY_REVEALS = (
    "They saw a billing bug. The real cause was a resale ring.",
    "They thought it was a billing bug. In reality it was a resale ring.",
    "They thought it was a billing bug. In fact it was a resale ring.",
    "The team blamed the index. The real problem was a resale ring.",
    "Everyone assumed it was churn. The truth was a pricing bug.",
    "It looked like a billing bug. The real story was a resale ring.",
    "What looked like a billing bug was in reality a resale ring.",
    "They flagged it as fraud. The actual cause was a bad join.",
    "What they thought was a billing bug was really a resale ring.",
    "The real problem was not the index, it was a resale ring.",
    "They thought it was a billing bug. In fact, it was a resale ring.",
    "The real cause was not the index. It was a resale ring.",
    # A draft the lane itself generated and banked, before this rule existed. The
    # reviewer found it, so it is a real producer, not a sentence written to fit.
    "The thing that finally broke the cycle for a bookkeeper I worked with was "
    "realizing the REAL problem was not which tool -- it was that their data lived "
    "in too many places.",
)

#: The same twist words with no setup, a reported question, or plain narration.
#: The last ten were refused by the round-1 shape of this change (kipi-system PR
#: 1081 review round 1), so they can fail; that is why the twist words need a setup
#: and arm 4 needs the denial plus a second clause. The first two hold the past-tense
#: limit, from his published text (reworded).
ORDINARY_REAL_NOUNS = (
    "The truth is someone probably saw the same pattern weeks earlier.",
    "In fact the queue drained by noon.",
    "I asked him what the real problem was.",
    "Nobody could tell me what the real cause was.",
    "We spent two days arguing about what the real problem was.",
    "The real problem was fixed on Tuesday.",
    "The underlying cause was logged in the ticket.",
    "The real problem was never hidden from anyone.",
    "The truth was in the logs the whole time.",
    "In fact, they were right.",
    "In reality they were understaffed.",
    "The call was at noon. In fact it was the third one that week.",
)


@pytest.mark.parametrize("draft", ORDINARY_REVEALS)
def test_the_ordinary_reveal_is_refused(draft):
    assert RULE in {v["rule"] for v in slop_shapes.check(draft)}, draft


@pytest.mark.parametrize("text", ORDINARY_REAL_NOUNS)
def test_present_tense_real_nouns_pass(text):
    assert RULE not in {v["rule"] for v in slop_shapes.check(text)}, text


#: Contracted and present-tense reveals (founder 2026-12-10, ASK-6793 and ASK-6795):
#: 1.13.103 caught 1 of these 17. Each is refused by one row; the yield may hand a
#: sentence to slop-redefinition-close or slop-contrast-bridge, and that row is the
#: refusal (one sentence, one row).
CONTRACTED_AND_PRESENT = (
    "The real problem wasn't the index, it was a resale ring.",
    "The real problem wasn’t the index, it was a resale ring.",
    "The real problem was not the index. It was a resale ring.",
    "The real cause wasn't the index. It was a resale ring.",
    "The real issue weren't the bots, they were one reseller.",
    "The real problem isn't the index, it's a resale ring.",
    "The real problem is not the index, it is a resale ring.",
    "The actual cause isn't the index. It's a resale ring.",
    "The real problems aren't the bots, they're one reseller.",
    "What looks like a billing bug is actually a resale ring.",
    "What seems like churn is actually a resale ring.",
    "What appears to be churn is really a resale ring.",
    "What feels like a bug is in fact a resale ring.",
    "They think it's a billing bug. In reality it's a resale ring.",
    "Everyone assumes it's churn. In fact it's a resale ring.",
    "They thought it was churn. In reality they're one reseller.",
    "It looks like a billing bug. The real cause is a resale ring.",
)

#: Present-tense plain English with the same words: no setup, no denial, or a
#: reported question. Must stay legal.
PRESENT_PLAIN = (
    "Here is the real problem: nobody owns the queue.",
    "In fact, it's fine.",
    "In reality it's a small team.",
    "The real problem isn't hard to see.",
    "What looks like a fix is really slow.",
    "I asked what the real problem is.",
)

_REFUSING = {RULE, "slop-redefinition-close", "slop-contrast-bridge"}


@pytest.mark.parametrize("draft", CONTRACTED_AND_PRESENT)
def test_contracted_and_present_reveals_are_refused(draft):
    assert _REFUSING & {v["rule"] for v in slop_shapes.check(draft)}, draft


@pytest.mark.parametrize("text", PRESENT_PLAIN + ORDINARY_REAL_NOUNS)
def test_present_plain_english_passes(text):
    assert RULE not in {v["rule"] for v in slop_shapes.check(text)}, text


#: PR 1083 review round 1: present person+verb in arm 2, a real plural, and a
#: semicolon that ends arm 2's gap.
@pytest.mark.parametrize("draft", (
    "What they think is a billing bug is actually a resale ring.",
    "What everyone assumes is churn is really a resale ring.",
    "The real stories aren't the demos, they're the outages.",
))
def test_round_two_reveals_are_refused(draft):
    assert RULE in {v["rule"] for v in slop_shapes.check(draft)}, draft


@pytest.mark.parametrize("text", (
    "Daemons survive what looks like an application restart; confirm the old "
    "process is actually gone.",
    "I checked what looks like a flake; the second run is actually green.",
))
def test_a_semicolon_ends_the_what_looks_like_gap(text):
    """The reviewer's two false positives; the first is this repo's own lesson file."""
    assert RULE not in {v["rule"] for v in slop_shapes.check(text)}, text

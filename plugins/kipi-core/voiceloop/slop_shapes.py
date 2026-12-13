#!/usr/bin/env python3
"""Templated shapes that cost reach, blocked by pattern.

Source: the founder's own research, 2026-08-20, recorded in
`canonical/social-writing-method.md` section 14g. These generative templates carry
measured within-author reach penalties on LinkedIn, because so many people write
that exact shape that both the ranking model and human readers skip them.

COUNT THEM IN `SHAPES`, never here. This docstring said "four" for the length of one
session while six were live, which is the CLAUDE.md scar verbatim: a prose count
said "nine" for weeks and a post nearly published the wrong number by quoting it.

## Why these are BLOCKING and the usual word-list caution does not apply

The standing scar is that list-based gates catch the founder: six once blocked his
real vocabulary in a single session. So the test was run BEFORE writing this file,
against all 103 rows of `voice/exemplars.jsonl`:

    every shape in SHAPES   0 of 103

Zero. Not rare, absent. He has never once written any of these shapes, so the
false-positive rate against his own corpus is measured at zero and a block cannot
silence him. `test_slop_shapes.py` re-runs that sweep on the live corpus, so the day
he does write one, the gate fails its own test rather than quietly blocking him.

## What each replacement is

The research gave a positive replacement for every shape, and the through-line is
that each one deletes a rhetorical move and puts a mechanism or a number in its
place. That is the same finding the corpus score reached independently: folding
standalone aphorisms into causal sentences was the single largest voice improvement
measured on 2026-08-20 (+0.035).
"""
from __future__ import annotations

import re

#: The nouns a reveal names as the "real" thing (slop-reveal-twist arms 1 and 4).
_REVEAL_NOUN = (r"(?:causes?|problems?|issues?|stor(?:y|ies)|reasons?|culprits?|"
                r"sources?|drivers?|bugs?)")

#: Each entry: rule name, compiled pattern, and what to write instead. The `instead`
#: text reaches the reviser, so a refusal here is actionable rather than a wall.
SHAPES = (
    (
        "slop-contrast-bridge",
        re.compile(r"(?i)\b(that|this|it)\s*(?:is|'s)\s+not\b[^.!?\n]{0,80}[.!?]\s+"
                   r"(?:it|that|this)\s*(?:is|'s)\s+\w+", re.M),
        "a definitive statement. Say what it IS, without first saying what it is not.",
    ),
    (
        "slop-dramatic-pause",
        re.compile(r"(?i)[.!?]\s+(the result\?|the problem\?|the catch\?|why\?|the kicker\?)"),
        "causal linking. Join the cause to the effect in one sentence instead of "
        "staging a reveal.",
    ),
    (
        "slop-false-secret",
        re.compile(r"(?i)\b(here'?s what nobody|what nobody tells you|nobody talks about|"
                   r"the secret (?:nobody|no one)|what they don'?t tell you)\b"),
        "a data-anchored premise. Open on the thing you measured, not on the claim "
        "that it is hidden.",
    ),
    (
        # 2026-08-20 WIDENING. The four shapes above match the founder research's own
        # QUOTED EXAMPLES, so they catch the phrasing and miss the shape: a draft
        # written 2026-08-20 shipped both patterns below and returned [] from this
        # module. Same evidence bar as the originals, run before writing them: each
        # hits 0 of 103 usable rows in `voice/exemplars.jsonl`, pinned by
        # `test_slop_shapes.py`. The third candidate tried, an imperative-pair widening
        # of generic-advice past `stop ...ing / start ...ing`, caught nothing real and
        # was dropped rather than shipped as dead weight.
        "slop-contrast-parallel",
        re.compile(r"(?i)\b(a|the)\s+(\w+)\s+that\b[^.!?\n]{0,70}[.!?]\s+"
                   r"(a|the)\s+\2\s+(where|that)\b"),
        "a definitive statement. Say what the thing does, once, without building a "
        "matched pair around it.",
    ),
    (
        "slop-aphorism-close",
        re.compile(r"(?i)\byou\s+(?:can'?t|cannot)\b[^.!?\n]{0,40}\bwhat\s+you\s+"
                   r"(?:haven'?t|didn'?t|don'?t)\b"),
        "the mechanism. Name what was actually done and what it found, instead of "
        "closing on a maxim the reader has heard before.",
    ),
    (
        "slop-generic-advice",
        re.compile(r"(?i)\bstop \w+ing\b[^.!?\n]{0,60}[.!?]\s*start \w+ing\b"),
        "a direct operational directive. Name the action and the object, once.",
    ),
    (
        # 2026-09-30, founder-directed: he flagged "X isn't X. It's a Y with a Z
        # attached." as an AI tell. The noun must RETURN after the negation (`\1`),
        # which is what separates this from an ordinary "the review isn't done."
        # Measured before shipping: 0 hits across his exemplars, organic posts,
        # writing examples, mined work and approved comments. Both apostrophes,
        # because model output uses the curly one and a `'`-only pattern misses the
        # sentence it was written for.
        "slop-redefinition-close",
        re.compile(r"(?i)\b(\w{3,})\b[^.!?\n]{0,60}?\b(?:isn['’]?t|is not)\s+"
                   r"(?:\w+\s+){0,2}?\1\b[^.!?\n]{0,20}[.!?]\s+"
                   r"(?:it['’]?s|its|it is|that['’]?s|thats)\s+"
                   r"(?:just\s+)?(?:a|an)\s+\w+"),
        "the consequence as a mechanism, not a metaphor. Say what breaks and how, "
        "instead of redefining the thing as something it is not.",
    ),
    # ASK-5427, 2026-11-18, founder: "Do 1+2". Seven habits from the unslop skill's
    # "Claude's own measured habits" list (counted over 4.5M words of Claude Code
    # prose). Each hit 0 rows of `voice/exemplars.jsonl` (164 tracked rows; 170 in the
    # founder's live copy), measured the same day, and the sweep test on the instance
    # side re-runs that on exemplars, organic posts, writing examples and the quotes in
    # corrections.jsonl. Deliberately NOT here: actually (28 hits in his corpus),
    # rather than (30), the real, genuinely, bottom line, not just. Blocking those
    # would block him, which is the standing scar of list gates. `worth it`, `worth
    # keeping` and a plain `drives the car` stay legal because those patterns need the
    # habit's own second word. The bare-word rules (load-bearing, cleanly) have no
    # literal carve-out. fundamentally is narrowed to its collocations (ASK-5452)
    # because he writes "does not fundamentally change"; the cost is that other
    # agent uses of the word pass. Review round 1 (PR 842) measured the cost of the
    # bare words: 'applied cleanly' and a literal load-bearing wall are blocked too,
    # and the cold-outreach template's 'worth flagging' line trips the preamble rule.
    # slop-worth-preamble also overlaps voice-lint BANNED_PHRASES on 'it is worth
    # noting'; the engine copy stays because only this path carries an instead line.
    (
        "slop-load-bearing",
        re.compile(r"(?i)\bload[- ]bearing\b"),
        "the plain phrase. Name the claim this rests on or the constraint that "
        "matters here.",
    ),
    (
        "slop-cleanly",
        re.compile(r"(?i)\bcleanly\b"),
        "the verb alone, or the observable result. Say what happened (exits with "
        "code 0, leaves no lock file) instead of grading it.",
    ),
    (
        # ASK-5452: narrowed from the bare word. His own correction in voice/corrections.jsonl
        # says 'does not fundamentally change the mechanism'; the habit is the 'fundamentally
        # different' judgment, so only that collocation is blocked.
        "slop-fundamentally",
        re.compile(r"(?i)\bfundamentally\s+(?:different|distinct|flawed|broken|wrong|incompatible)\b"),
        "the specific difference. Name what differs, or drop the intensifier.",
    ),
    (
        "slop-worth-preamble",
        re.compile(r"(?i)\bworth\s+(?:flagging|noting|surfacing|stating|"
                   r"being\s+(?:precise|clear|explicit)|"
                   r"a\s+(?:look|glance|quick\s+check)|checking)\b"),
        "the point itself. State the finding, or give the action (check whether the "
        "index went stale), instead of announcing that it is worth making.",
    ),
    (
        "slop-single-superlative",
        re.compile(r"(?i)\bthe\s+single\s+(?:most|biggest|highest|largest|greatest)\b"),
        "the thing without crowning it first. State the number or the cause and "
        "let the reader rank it.",
    ),
    (
        "slop-belt-and-suspenders",
        re.compile(r"(?i)\bbelt[- ]and[- ]suspenders\b"),
        "the literal fact: a second guard that fires if the first one fails.",
    ),
    (
        "slop-totalizer-crown",
        re.compile(r"(?i)\b(?:shapes|drives|governs|gates|determines)\s+"
                   r"(?:everything(?:\s+else)?|the\s+rest|the\s+whole\s+thing)\b"),
        "the plain claim. Name what it determines and how, for example 'the open "
        "question is whether Redis failover holds'.",
    ),
    (
        # ASK-6730, 2026-12-09, founder ruling: the "they saw X, it was actually Y"
        # reveal is an AI trope and is not allowed in his voice. Banked as correction
        # 2026-12-09-no-reveal-shape-implied-symptom; this is its code half. (Paraphrased
        # on purpose: this file ships to the public voice-loop mirror.)
        # Three arms, one rule, so a sentence is reported once. Arm 1: a setup verb,
        # then a twist ("was actually", "it's actually", "turned out to be", "Turned
        # out it was") in the same or next sentence. Arm 2: "what looked like X turned
        # out to be Y". Arm 3: past-tense "it wasn't X, it was Y" (comma join, or a
        # period plus actually/really). Present-tense "is not X. It is Y" stays with
        # slop-contrast-bridge, "isn't X. It's a Y" with slop-redefinition-close.
        # Measured before shipping on every row of voice/exemplars.jsonl (170),
        # output/published-text.jsonl (322), organic posts (23) and writing examples
        # (8): 0 hits. Why it is this narrow: his published text has the BARE forms,
        # a sentence-initial "Turns out it wasn't A. It was B." and "It wasn't. It
        # was B." (3 rows), and "actually" appears in 76 rows. So a bare "Turned out
        # it was X." passes on purpose (PR 1075 review round 1: "Turns out they were
        # right" is not a reveal); the twist needs its setup. "really" counts only
        # before a noun phrase in every arm, so "it was really slow" and "what
        # looked like a fix was really slow" stay legal. Accepted cost: a setup verb
        # plus "actually" on a plain fact ("we expected rain, it was actually warm")
        # is refused; that is the same rhetorical move and costs one revise.
        # 1.13.102: 12 of 12 ordinary reveals ("The real cause was", "In reality
        # it was", "The truth was") passed, one of them in a draft the lane itself
        # banked. Those twist words joined arm 1 (setup still required) and arm 4
        # takes "the real X was not A, it was B". Same corpus re-swept: 0 hits.
        # 1.13.104 (founder 2026-12-10): contracted and present-tense forms ("The
        # real problem wasn't/isn't X, it's Y", "What looks like X is actually Y",
        # "They think X. In reality it's Y"); 1.13.103 caught 1 of 17. Still needs
        # a setup or a denial, so "In fact, it's fine" and "I asked what the real
        # problem is" pass. Same corpus re-swept: 0 hits. Re-measured on
        # every run by the instance-side pipeline/tests/test_slop_shapes.py
        # (TestTheRevealTwist), which sweeps the corpus this public package lacks.
        "slop-reveal-twist",
        re.compile(
            r"(?i)"
            # Arm 1: a setup verb, then within the sentence or the next one, a twist.
            # One sentence, one row: when an earlier shape's match overlaps this
            # one, check() keeps the earlier row only (see _YIELDS below).
            r"\b(?:saw|see|sees|thought|thinks?|assumed?|assumes|figured|believed?|"
            r"believes|expected|expects?|blamed?|blames|"
            r"look(?:s|ed)\s+like|seem(?:s|ed)\s+(?:like|to\s+be)|appear(?:s|ed)\s+to\s+be|"
            r"(?:read|flagged|filed|logged|tagged|treated)\s+(?:it\s+)?as)\b"
            r"[^.!?\n]{0,120}(?:[.!?;,:\u2014\u2013-]\s*|\s+but\s+)(?:but\s+)?"
            r"(?:(?:it|this|that|they|the\s+(?:real\s+)?\w+)"
            r"(?:\s+(?:was|were|is)|['\u2019](?:s|re))\s+"
            r"(?:actually|in\s+(?:fact|reality)|really\s+(?:just\s+)?(?:a|an|the|one)\b)"
            r"|(?:it|this|that|they|the\s+(?:real\s+)?\w+)\s+"
            r"(?:actually\s+(?:was|were)|turn(?:ed|s)\s+out\s+to\s+be)"
            r"|turn(?:ed|s)\s+out\s+(?:to\s+be|(?:that\s+)?(?:it|this|that|they)"
            r"(?:\s+(?:was|were|is)|['\u2019](?:s|re)))"
            # The ordinary twist words (PR 843 review round 1), still only after a
            # setup: alone, "The real problem was fixed on Tuesday" and "In fact, they
            # were right" are plain English (kipi-system PR 1081 review round 1).
            r"|(?<!what\s)the\s+(?:real|actual|true|underlying)\s+" + _REVEAL_NOUN +
            r"\s+(?:was|were|is|are)|(?<!what\s)the\s+truth\s+was"
            r"|in\s+(?:fact|reality),?\s+(?:it|this|that|they)"
            r"(?:\s+(?:was|were|is|are)|['’](?:s|re)))\b"
            # Arm 2: "what looked like X turned out to be Y / was actually Y".
            r"|\bwhat\s+(?:(?:look(?:s|ed)|seem(?:s|ed)|appear(?:s|ed)|feels|felt)"
            r"\s+(?:like|to\s+be)|"
            r"(?:they|we|i|you|everyone|everybody|the\s+\w+)\s+"
            r"(?:saw|sees?|thought|thinks?|assumed|assumes?|believed|believes?|"
            r"expected|expects?|blamed|blames?|called|calls?|flagged|flags?))\b"
            # No semicolon in the gap: "what looks like X; the fix is actually Y" is
            # two clauses, not a reveal (PR 1083 review round 1).
            r"[^.!?;\n]{0,100}?"
            r"\b(?:turn(?:ed|s)\s+out\s+to\s+be|(?:was|is|were|are)\s+"
            r"(?:actually|in\s+(?:fact|reality)|really\s+(?:just\s+)?(?:a|an|the|one)\b))\b"
            # Arm 4 (PR 843 review round 1): no setup verb, the denied cause is the
            # setup: "the real problem was not X, it was Y". A bare "the real problem
            # was" refused reported questions and plain narration (PR 1081 review
            # round 1), so the denial plus the second clause are required. Present
            # tense too since 1.13.104; "Here is the real problem:" in his published
            # text has no denial, so it stays legal.
            r"|(?<!what\s)\bthe\s+(?:real|actual|true|underlying)\s+" + _REVEAL_NOUN +
            r"\s+(?:(?:was|were|is|are)\s+not|(?:wasn|weren|isn|aren)['’]?t)\s+"
            r"[^.!?\n,;]{1,60}(?:[,;—–.!?]|\s-{1,2})\s*(?:it|this|that|they)"
            r"(?:\s+(?:was|were|is|are)|['’](?:s|re))\b"
            # Arm 3: past-tense negation then the real cause.
            r"|\b(?:it|this|that)\s+(?:wasn['\u2019]?t|was\s+not)\s+[^.!?\n,;]{1,60}"
            r"(?:[,;\u2014]\s*(?:it|this|that)\s+was\b|"
            r"[.!?]\s+(?:it|this|that)\s+was\s+"
            r"(?:actually|really\s+(?:just\s+)?(?:a|an|the|one))\b)",
            re.M),
        "what was found, stated plainly. Drop the setup and the twist: no 'they saw "
        "X, it was actually Y'. Name the cause and the evidence for it, for example "
        "'a resale ring was buying with stolen cards, 40 accounts, one device'.",
    ),
)

#: Rules that yield a span an earlier row already reported. ASK-6730: "It's not what
#: they saw. It's actually Y." matched both slop-contrast-bridge and
#: slop-reveal-twist (voice-loop PR 11 review). A pattern-side exclusion was tried
#: first and silenced the past-tense twist entirely (kipi-system PR 1076 review,
#: "It's not what they saw. It was actually Y." went to zero rows), so the yield
#: is by overlapping span here, where both matches are known. Scoped to the two
#: negation rows it was written for: yielding to ANY earlier span let a bare-word
#: rule ("cleanly", "load-bearing") swallow the reveal row and hand the reviser the
#: wrong instead line (PR 1076 review round 2).
_YIELDS = {"slop-reveal-twist": frozenset({"slop-contrast-bridge",
                                           "slop-redefinition-close"})}


def check(text):
    """Blocking rows for every penalized shape present. Empty when the draft is clean.

    Channel-blind on purpose. The research measured these on LinkedIn, and nothing
    about "this sentence reads as a template" is channel-specific: the same shape on
    X trips the same human skip. A channel-scoped version would let the identical
    sentence through on the channel nobody measured.
    """
    out, spans = [], {}
    for name, pattern, instead in SHAPES:
        if name in _YIELDS:
            owned = [spans[r] for r in _YIELDS[name] if r in spans]
            found = next((m for m in pattern.finditer(text or "")
                          if not any(m.start() < e and s < m.end() for s, e in owned)),
                         None)
        else:
            found = pattern.search(text or "")
        if found:
            spans[name] = found.span()
            out.append({
                "rule": name,
                "line": (text or "")[:found.start()].count("\n") + 1,
                "detail": f"templated shape that costs reach: {found.group().strip()!r}. "
                          f"Write {instead}",
            })
    return out

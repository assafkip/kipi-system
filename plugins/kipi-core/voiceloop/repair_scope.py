#!/usr/bin/env python3
"""ONE place that decides whether a failure may cost the post a rewrite, and the check that
a surgical fix touched only what it was asked to touch.

why this exists (founder, 2026-12-15, verbatim): "I want to make sure that we're only
doing a full rewrite if the post itself is not doing what we need it to do. Small changes
like capitalization, commas, dashes, and dashes just need a surgical fix." And: "this
can't be only enforced in prose. Must be code."

What was true before this file (read from the code, ASK-6247):

- `revise.build_prompt` told the model to "keep every other word". Nothing checked it.
  The model returned the whole post and `meaning_check` only compares numbers, negations
  and modals, so a reviser that fixed one banned word and reworded three other sentences
  shipped. A prose instruction is not a gate.
- `cycle._contract_miss` matched the substring "post carries". That is also the opening
  of the double-dash detail ("the post carries ' -- ' x1") and of the checkbox detail, so
  a punctuation failure that refused a draft was read as a contract miss and paid for a
  whole `draft_from_idea` redraft.

Two classes, decided HERE and nowhere else:

- SURGICAL: punctuation, commas, capitalization, dashes, spacing, one word or phrase swap,
  one flagged sentence. The fix may change the flagged sentence and nothing else.
- REWRITE: the post is not doing its job. Contract miss (no so-what), a day-repeat angle
  clash, over/under length for the channel, a reader / mock-client / critic verdict that
  it fails its buyer, and a post that is not a post (fragment, narration, source dump).

An UNKNOWN rule name is SURGICAL, never REWRITE (founder rule above: a rewrite has to be
earned by a named reason). The cost of a wrong SURGICAL is a refused revision with the
reason in the trail; the cost of a wrong REWRITE is a post he did not write.

PURE: strings in, verdicts out. No I/O, no model, no clock.
"""
from __future__ import annotations

import difflib
import re
import sys

from .meaning_check import MeaningRefused

SURGICAL = "surgical"
REWRITE = "rewrite"

#: Every rule that is allowed to rewrite, with the reason. A literal table and not a
#: derived set: the test that pins it cannot fail if it is computed from itself.
REWRITE_WHY = {
    # Length for the channel: the post is the wrong size, so the whole shape is wrong.
    "x-too-long": "over the channel ceiling; the only rule revise.py always let rewrite",
    "x-over-280-no-premium": "over the channel ceiling",
    "length": "wrong length for the channel",
    "voice-match": "words outside his measured band for the channel",
    "reply-too-short": "reply under its band",
    "reply-too-long": "reply over its band",
    "comment-too-short": "comment under its band",
    "comment-too-long": "comment over its band",
    "shape-over-band": "over his longest row for the channel and surface (ASK-6247)",
    "substance-fragment": "under the word floor: a fragment, not a post",
    "over-length": "cycle's length rewrite for short channels (ASK-3579)",
    # The post is not doing its job.
    "post-contract": "the planned so-what / ask / steps are not in the post",
    "meta-narration": "the post narrates its own making; decide.NO_SURGICAL_RULES already refuses a patch",
    "day-repeat": "the angle clashes with an earlier post today; same words in a new order is still a repeat",
    "comment-restates-post": "a comment that restates the post has no job",
    # Reader / mock-client / judge verdicts: a stranger read it and it does not land.
    "reader-verdict": "the buyer-reader or mock client says the post fails its buyer",
    "editor-note": "mock client editor: the buyer's read of the whole post",
    # Audited for ASK-7284 and KEPT: the judge often paraphrases a claim, so it cannot be
    # located, and a batch mixing a copied and a paraphrased claim would refuse the one facts
    # revise `mock_client.edit` gets, dropping a draft (PR #1010 review, major).
    "facts-not-in-source": "mock client: the post asserts what its source does not carry",
    "voice-judge": "the style judge's verdict on the whole post",
    # Whole-post statistical shape: no sentence is "the flagged one", so a sentence-level
    # preservation check could only refuse or wave through.
    "voice-echo": "passages of the prompt material in the post; no single locatable span",
}

#: Prefixes whose members are whole-post verdicts. `critic-<id>` is a model judge failing a
#: constraint on the post (critic.violations_for); `voice-style-*` and `voicefp-*` are
#: cadence statistics over the whole text.
REWRITE_PREFIXES = {
    # why no "critic-" here (ASK-7284, founder 2026-12-16: "But we're not redoing the whole
    # post every time. That's in the rules."): a critic row was a whole-post rewrite judged
    # again on all 15 rows, so in engine proof FINAL5 two LinkedIn drafts that missed ONE row
    # (opening-launches-the-story) were rewritten twice each, missed again, and were thrown
    # away. A critic row is repaired where it points: its position, the sentence its EVIDENCE
    # quotes, or one added sentence (`CRITIC_PREFIX`, `unflagged_changes`).
    "voice-style-": "whole-post cadence statistic",
    "voicefp-": "whole-post voice fingerprint axis",
}

#: Every critic row, by id, decided on purpose (ASK-7284). Founder 2026-12-16, verbatim:
#: "This should be fixed everywhere that rule exists." A row is SURGICAL with WHERE it is
#: repaired ("first", "last", "fold", or None: the sentence its EVIDENCE quotes, else ONE
#: changed or added sentence), or REWRITE with a named reason. The instance's census test
#: (test_quality_near_miss_repaired.py) fails on a checklist row missing here. An id missing here is SURGICAL with no position, never a rewrite.
CRITIC_AT = {
    "opening-launches-the-story": "first",
    "strongest-material-is-above-the-fold": "fold",
    "ending-discipline": "last",
    "paragraph-openers-are-not-an-abstract": None,
    "catch-the-reader": None,
    "connects-without-pitching": None,
    "he-is-in-it": None,
    "tells-a-story": None,
    "addressed-to-the-reader": None,
    "voice-moves-present": None,
    "tenure-naturalness": None,
    "external-incident-voice-restraint": None,
    "external-incident-stance": None,
    "real-x-voice-menu": None,
    "agitate-carries-the-cost": None,
}
CRITIC_REWRITE_WHY = {
    # The subject itself is off limits: no sentence of a post about politics makes it allowed.
    "never-writes-about": "the post's whole subject is one he never writes about",
}

#: The cadence statistics behind `voice-style-*` and `voicefp-*`, each decided by name
#: (ASK-7284 audit). They stay whole-text edits: the number is a rate over every sentence, so
#: the fix (splitting or joining sentences) touches every sentence that drives the rate, which
#: a one-sentence preservation check would refuse. None is a verdict that the post fails.
STATISTIC_WHY = {
    "voice-style-aggregate": "the combined cadence score over the whole text",
    "voice-style-colon_rate": "colons per sentence, over the whole text",
    "voice-style-first_person_rate": "first-person share of all sentences",
    "voice-style-hedge_count": "hedges counted over the whole text",
    "voice-style-monotony_run": "a run of same-length sentences anywhere in the text",
    "voice-style-para_max_sentences": "sentences per paragraph, every paragraph",
    "voice-style-sentence_mean": "mean sentence length over the whole text",
    "voice-style-sentence_stdev": "spread of sentence lengths over the whole text",
    "voice-style-x": "the X cadence profile over the whole text",
    "voice-style-contraction_rate": "contractions per sentence, over the whole text",
    "voice-style-formal_pair_count": "formal word pairs counted over the whole text",
    "voice-style-long_share": "share of long sentences over the whole text",
    "voice-style-midpost_questions": "questions counted across the middle of the text",
    "voice-style-para_single_share": "share of one-sentence paragraphs",
    "voice-style-short_share": "share of short sentences over the whole text",
    "voicefp-sentence_mean": "mean sentence length against his fingerprint",
    "voicefp-short_share": "share of short sentences against his fingerprint",
}

#: Named SURGICAL, with the reason. Not consulted by `classify` (unknown is SURGICAL
#: anyway); it exists so `test_repair_scope` can prove every RULE_GUIDANCE key was decided
#: on purpose and not by falling through.
SURGICAL_WHY = {
    "emdash": "punctuation",
    "double-dash": "punctuation",
    "capitalization": "capitalization",
    "slash-command": "one token",
    "banned-word": "one word swap",
    "banned-phrase": "one phrase swap or deletion",
    "stats-citation": "one figure in one sentence",
    "figure-unsourced": "the sentence carrying the figure",
    "substance-number": "bind one number already in the draft",
    "substance-mechanism": "add ONE sentence saying why; additive, see ADDITIVE_RULES",
    "marketer-ending": "the final sentence only (the guidance says the LAST LINE only)",
    "voice-opener-echo": "the first sentence only",
    "opener-not-followable": "the first sentence only",
    "voice-retired-phrase": "one phrase",
    "unfilled-placeholder": "one token",
    "third-party-name": "one name",
    "false-biography": "one claim",
    "price-not-public": "one figure",
    "source-shape": "the flagged fragments",
    "voice-lint-error": "a lint crash: nothing about the post is asked to change",
    "comment-ends-on-a-question": "the final sentence only",
    "comment-invented-link": "one link",
    # The consulting deployment's shape gates (pipeline/shape_gates.py, ASK-6247). Each one
    # quotes the words it flagged, so the fix is that sentence and nothing else.
    "shape-contrast": "the flagged sentence (or the two sentences of a split contrast)",
    "shape-x-is-the-y": "the flagged sentence",
    "shape-x-is-where": "the flagged sentence",
    "shape-exactly-verdict": "the flagged sentence",
    "shape-the-one-that": "the flagged sentence",
    "shape-point-ref": "the flagged sentence",
    "shape-hyphen-weld": "one modifier",
    "shape-three-bullets": "the three bullet lines",
    "shape-repeat": "the flagged sentence (a run of words already used in a recent piece)",
    # ASK-6247 final proof, gaps 5 and 6: a stock line, and two cadence rates. Each quotes
    # the sentence it flagged (the run row quotes the middle one), so the fix is that one.
    "shape-stock-phrase": "the flagged sentence (a property of the, the real X, that's the part)",
    "shape-colon-reveal": "the flagged sentence (a lead-in, a colon, then the point)",
    "shape-same-length-run": "the middle sentence of three of nearly the same length",
    # RULE-2026-12-16-PROOF item 7: a kappa, a decimal score, an agreement rate.
    "shape-statistics": "the flagged sentence (a statistic in measurement register)",
}

#: Rules whose fix ADDS a sentence. An inserted sentence is allowed only under one of
#: these; under any other rule an insertion is an unflagged change.
ADDITIVE_RULES = frozenset({"substance-mechanism"})

#: Rows that state a form to KEEP while other rows are repaired (cycle appends the site slot's
#: form to every critic revise there). They name no sentence and allow no change of their own,
#: so they are not "unlocated": counting them made `check_preserved` fail open for the whole
#: batch, a whole new slot for one critic row (PR #1010 review, ASK-7284).
FORM_RULES = frozenset({"site-slot-form"})

#: Rules that name a sentence by position instead of by a span of its text.
FIRST_SENTENCE_RULES = frozenset({"voice-opener-echo", "opener-not-followable"})
LAST_SENTENCE_RULES = frozenset({"marketer-ending", "comment-ends-on-a-question",
                                 "ending"})

#: A model critic row (`critic.violations_for` names them `critic-<id>`). SURGICAL: it is
#: repaired at the sentence its position (`at`) or its EVIDENCE quote names, and a row that
#: names neither may add ONE sentence and change none (ASK-7284).
CRITIC_PREFIX = "critic-"

#: `at` positions a violation may carry, for a rule that is about a place in the post rather
#: than a span of its text. "fold": the sentences that start inside LinkedIn's visible block.
AT_POSITIONS = frozenset({"first", "last", "fold"})
FOLD_CHARS = 200

#: Rules whose violation is a literal character run, not something the detail quotes.
LITERAL_SPANS = {"emdash": ("—",), "double-dash": ("--",),
                 "slash-command": ("/q-",)}

#: Rules whose detail carries the figure, so every number in it is a span.
NUMBER_RULES = frozenset({"figure-unsourced", "stats-citation", "substance-number",
                          "price-not-public"})


def classify(rule):
    """SURGICAL or REWRITE for one rule name (or cycle event name). Unknown: SURGICAL."""
    name = str(rule or "")
    if name in REWRITE_WHY:
        return REWRITE
    if name.startswith(CRITIC_PREFIX):
        return REWRITE if name[len(CRITIC_PREFIX):] in CRITIC_REWRITE_WHY else SURGICAL
    if any(name.startswith(p) for p in REWRITE_PREFIXES):
        return REWRITE
    return SURGICAL


def classify_all(violations):
    """REWRITE when ANY violation is one, else SURGICAL. Empty is SURGICAL."""
    for v in violations or []:
        rule = v.get("rule") if isinstance(v, dict) else v
        if classify(rule) == REWRITE:
            return REWRITE
    return SURGICAL


def redraft_allowed(event):
    """May the caller throw the post away and draft it again for this reason?

    The door a caller of a whole `draft_from_idea` redraft is meant to ask. This skeleton
    ships no such call site and no test that reads one, so the rule is not held here;
    an instance that has the call site owns that guard. `event` is a rule or event name;
    a SURGICAL or unknown name is False.
    """
    return classify(event) == REWRITE


# ---- the preservation check -------------------------------------------------------------

_BOUNDARY = re.compile(r"(?<=[.!?])\s+|(?<=[.!?][\"')\]])\s+|\n+")


def split_sentences(text):
    """[(start, end, text)] of the sentences of `text`, offsets into `text`."""
    text = text or ""
    out, pos = [], 0
    for m in list(_BOUNDARY.finditer(text)) + [None]:
        end = m.start() if m else len(text)
        seg = text[pos:end]
        stripped = seg.strip()
        if stripped:
            start = pos + (len(seg) - len(seg.lstrip()))
            out.append((start, start + len(stripped), stripped))
        if m:
            pos = m.end()
    return out


def _key(sentence):
    return " ".join(sentence.split())


_QUOTED = re.compile(r"""'([^'\n]{1,100})'|"([^"\n]{1,100})"|`([^`\n]{1,100})`""")
_TAIL = re.compile(r":\s+(.+?)(?:\.\s|\.$|$)", re.S)
_NUM = re.compile(r"\d[\d,.]*%?")


_FIRST_SENTENCE = re.compile(r"(?<=[A-Za-z0-9'\"\]\)])\.(?:\s|$)")


def _finding(detail):
    """The part of a detail that names the finding: its first sentence.

    why (PR review round 1): every emitter writes the finding first and the instruction
    after it. Reading the whole detail lifted the rule id's digits ("RULE-2026-10-16-F")
    and the guidance text ("a handful", "most of them") into the span set, so unrelated
    sentences counted as flagged and the reviser could rewrite them freely.
    """
    # A sentence end INSIDE a quoted span is not the end of the finding: slop-* and
    # voice-retired-phrase quote a two-sentence span ("That's not X. It's a"), and
    # cutting there lost the second half (PR review round 2, major).
    quoted = [m.span() for m in _QUOTED.finditer(detail)]
    for m in _FIRST_SENTENCE.finditer(detail):
        if not any(a < m.start() < b for a, b in quoted):
            return detail[:m.start()]
    return detail


def _spans(violation):
    """The literal text a violation points at, from its rule and its detail."""
    rule = violation.get("rule")
    detail = _finding(str(violation.get("detail") or ""))
    spans = list(LITERAL_SPANS.get(rule, ()))
    for m in _QUOTED.finditer(detail):
        quoted = next(g for g in m.groups() if g)
        # One character is a span only when it is not a letter: '>' and '8' are findings
        # (the quote wrapper, a one-digit figure); 'a' is a word the detail is quoting.
        if len(quoted) > 1 or not quoted.isalpha():
            spans.append(quoted)
    tail = _TAIL.search(detail)
    if tail:
        for part in re.split(r",\s+|;\s+", tail.group(1)):
            part = part.strip(" '\"`()")
            if 2 <= len(part) <= 100:
                spans.append(part)
    if ":" not in detail and 0 < len(detail.strip()) <= 60:
        spans.append(detail.strip())
    if rule in NUMBER_RULES:
        spans.extend(n.rstrip(".,") for n in _NUM.findall(detail) if n.rstrip(".,"))
    return [s for s in spans if s]


def _contains(sentence, span):
    pattern = re.escape(span)
    # Word boundaries only for a span that is one whole word. A span like '**l' is the
    # front of "**lock**" (assistant_gate quotes a truncated run), and a boundary after
    # its last letter could never match.
    if re.fullmatch(r"\w+", span):
        pattern = r"(?<!\w)" + pattern + r"(?!\w)"
    return re.search(pattern, sentence, re.I) is not None


def _source_shaped(sentence):
    from . import source_shape
    return source_shape.looks_like_source(sentence)


#: Rules whose detail names a CATEGORY, never the offending text (source_shape.check says
#: "repo path or filename"). Their sentence is found by running the rule's own detector on
#: each sentence. A deployment registers more here for rules the engine cannot import.
SENTENCE_DETECTORS = {"source-shape": _source_shaped}


_BARE_I = re.compile(r"(?<![\w'])i(?![\w'])")


def _starts_lowercase(sentence):
    letter = re.search(r"[A-Za-z]", sentence)
    return bool(letter) and letter.group().islower()


_MAX_RUN = 3


def _locate_spans(violation, sentences):
    """Indexes of the sentences a violation's spans fall in.

    A span that no single sentence holds may run across a boundary (the slop shapes and
    retired phrases quote two sentences); then every sentence of the shortest run of
    consecutive sentences holding it is flagged, so the model's fix to the second half
    is not read as a change no check pointed at.
    """
    hit = set()
    for span in _spans(violation):
        one = {i for i, s in enumerate(sentences) if _contains(s[2], span)}
        if one:
            hit |= one
            continue
        keyed = _key(span)
        for width in range(2, _MAX_RUN + 1):
            runs = [i for i in range(len(sentences) - width + 1)
                    if _contains(_key(" ".join(s[2] for s in sentences[i:i + width])), keyed)]
            if runs:
                for i in runs:
                    hit |= set(range(i, i + width))
                break
    return hit


def _at(violation):
    """The position a violation names: its own `at`, else its critic row's (`CRITIC_AT`)."""
    if not isinstance(violation, dict):
        return None
    rule = str(violation.get("rule") or "")
    return violation.get("at") or (CRITIC_AT.get(rule[len(CRITIC_PREFIX):])
                                   if rule.startswith(CRITIC_PREFIX) else None)


def flagged_sentences(violations, sentences):
    """(set of sentence indexes a violation points at, [rules that pointed at nothing])."""
    flagged, unlocated = set(), []
    last = len(sentences) - 1
    for v in violations:
        if not isinstance(v, dict):
            continue
        rule = v.get("rule")
        hit = set()
        if rule in FIRST_SENTENCE_RULES and sentences:
            hit.add(0)
        if rule in LAST_SENTENCE_RULES and sentences:
            hit.add(last)
        at = _at(v)
        if at == "first" and sentences:
            hit.add(0)
        elif at == "last" and sentences:
            hit.add(last)
        elif at == "fold" and sentences:
            hit |= {i for i, s in enumerate(sentences) if s[0] < FOLD_CHARS} or {0}
        if rule == "capitalization":
            # Case-sensitive on purpose: the flag IS the lowercase letter.
            if "bare" in str(v.get("detail") or ""):
                hit |= {i for i, s in enumerate(sentences) if _BARE_I.search(s[2])}
            elif "proper noun" in str(v.get("detail") or ""):
                # "proper noun miscased: 'railway' should be 'Railway'" names the word,
                # not a lowercase start; locating it by lowercase starts flagged the
                # wrong sentence and refused the right fix (PR review round 2, minor).
                hit |= _locate_spans(v, sentences)
            else:
                hit |= {i for i, s in enumerate(sentences) if _starts_lowercase(s[2])}
        else:
            hit |= _locate_spans(v, sentences)
            detector = SENTENCE_DETECTORS.get(rule)
            if detector is not None:
                hit |= {i for i, s in enumerate(sentences) if detector(s[2])}
        if not hit and rule not in ADDITIVE_RULES and rule not in FORM_RULES:
            unlocated.append(rule)
        flagged |= hit
    return flagged, unlocated


class PreservationRefused(MeaningRefused):
    """A surgical revision changed a sentence no violation points at. The original stands.

    A subclass of `MeaningRefused` on purpose: every caller of the reviser already turns
    that exception into "revision discarded, original kept, reason in the trail"
    (`gate_and_judge`, the decide ladder, `post_envelope`, the critic). A new type those
    callers did not know would have been a new crash path.
    """

    def __init__(self, changed, unlocated=()):
        self.changed = list(changed)
        self.unlocated = list(unlocated)
        self.changes = {"unflagged sentence changed": [c[:80] for c in self.changed]}
        why = "surgical revision refused, it changed %d sentence(s) no check flagged: %s" % (
            len(self.changed), " | ".join(c[:80] for c in self.changed))
        if self.unlocated:
            why += " (could not locate: %s)" % ", ".join(sorted(map(str, self.unlocated)))
        Exception.__init__(self, why)


def unflagged_changes(original, revised, violations):
    """(changed original-or-new sentences outside the flagged ones, unlocated rules).

    Sentence by sentence, whitespace-insensitive. A replaced or deleted ORIGINAL sentence
    must be flagged. An inserted sentence is allowed only under an additive rule. Anything
    else is a change nobody asked for.
    """
    orig, rev = split_sentences(original), split_sentences(revised)
    flagged, unlocated = flagged_sentences(violations, orig)
    # A critic row that names no sentence may change ONE sentence, or add sentences, per row
    # (ASK-7284, "change a word, change a sentence"). Without this it was unlocated, and an
    # unlocated row fails open in `check_preserved`: a whole-post rewrite under a SURGICAL label.
    adds = [r for r in unlocated if str(r).startswith(CRITIC_PREFIX)]
    unlocated = [r for r in unlocated if r not in adds]
    additive = any(isinstance(v, dict) and v.get("rule") in ADDITIVE_RULES for v in violations)
    moved = set()
    if any(_at(v) == "fold" for v in violations):
        # The fold row may MOVE a later sentence UP, unchanged: the same words deleted below
        # and inserted inside the visible block. A move anywhere else is still a change
        # (PR #1010 review: reversing four sentences below the fold passed).
        in_fold = {_key(s[2]) for s in rev if s[0] < FOLD_CHARS}
        moved = {_key(s[2]) for s in orig} & in_fold
    matcher = difflib.SequenceMatcher(
        None, [_key(s[2]) for s in orig], [_key(s[2]) for s in rev], autojunk=False)
    charged = []        # changes nobody located: allowed only against the critic budget
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        new = rev[j1:j2]
        if tag == "replace":
            # A replace block may also ADD sentences beyond the ones it replaces. A flagged
            # sentence rewritten as two is its own repair, so each flagged sentence in the
            # block covers ONE extra; every extra past that is charged (PR #1010 review r2:
            # a free pass for the whole block accepted 12 inserted sentences).
            free = (i2 - i1) + sum(1 for k in range(i1, i2) if k in flagged)
            new = new[free:]
        if not additive:
            charged.extend(s[2] for s in new if _key(s[2]) not in moved)
        charged.extend(s[2] for k, s in enumerate(orig[i1:i2], start=i1)
                       if k not in flagged and _key(s[2]) not in moved)
    # The budget is ONE changed or added sentence per unlocated critic row (PR #1010 review:
    # unbounded insertions let a one-row repair grow into a new post).
    if adds and len(charged) <= len(adds):
        charged = []
    return charged, unlocated


def check_preserved(original, revised, violations):
    """Raise `PreservationRefused` when a SURGICAL revision touched unflagged sentences.

    REWRITE batches are skipped: a rule that is allowed to rewrite has no flagged
    sentence to hold the rest of the post against. No dict violations: nothing to
    localise, so nothing to hold the model to (the caller never reaches here that way).
    """
    rows = [v for v in violations or [] if isinstance(v, dict)]
    if not rows or classify_all(rows) == REWRITE:
        return
    bad, unlocated = unflagged_changes(original, revised, rows)
    if unlocated:
        # FAIL OPEN, LOUDLY (PR review round 1, major). A violation whose detail names no
        # sentence of the post cannot hold the model to one, and treating "cannot locate"
        # as "nothing may change" refused correct one-sentence fixes for source-shape,
        # figure-in-post, writer-notes-in-post and assistant-deliberation. The batch is
        # not verified, and says so on stderr. Nothing in this tree feeds the real gates'
        # details through here, so a format that drifts into this branch is caught only by
        # the stderr line (the round 2 review found three by hand).
        sys.stderr.write("repair_scope: could not locate %s in the post; sentence "
                         "preservation unverified for this revision\n"
                         % ", ".join(sorted(set(map(str, unlocated)))))
        return
    if bad:
        raise PreservationRefused(bad, unlocated)


def critic_guidance(violation, text):
    """The reviser's instruction for one critic row: WHERE it may change the post (ASK-7284).

    The prompt said "fix exactly what the check describes" and nothing about where, so the
    reviser answered a one-sentence finding with a new post. The same location rules as
    `flagged_sentences`, so what the prompt allows and what `check_preserved` holds agree."""
    if not isinstance(violation, dict):
        return "fix exactly what the check describes"
    rule = str(violation.get("rule") or "")
    if classify(rule) == REWRITE:
        return "fix exactly what the check describes"
    at = _at(violation)
    keep = (" Keep every other sentence exactly as it is. Use only facts already in the post "
            "or in the material this prompt carries; invent nothing.")
    if at == "first":
        return "rewrite ONLY the first sentence." + keep
    if at == "last":
        return "rewrite ONLY the final sentence." + keep
    if at == "fold":
        return ("change ONLY the sentences in the first %d characters, the part a reader sees "
                "before the post collapses. You may move one later sentence of the post up into "
                "them." % FOLD_CHARS) + keep
    if _locate_spans(violation, split_sentences(text)):
        return "rewrite ONLY the sentence(s) the check quotes." + keep
    return ("change ONE sentence, or add one sentence, so the post does what the check asks."
            + keep)

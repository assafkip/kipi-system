"""The surgical / rewrite classifier and the preservation check (ASK-6247).

Pure tests, no linter and no model, so they also run in the public mirror layout.
Details below are copied from what the live emitters write, not invented, because the
preservation check finds the flagged sentence by reading them.
"""
import os
import sys

import pytest

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PKG))

from voiceloop import repair_scope, revise  # noqa: E402

S, R = repair_scope.SURGICAL, repair_scope.REWRITE


@pytest.mark.parametrize("rule", [
    "emdash", "double-dash", "capitalization", "slash-command", "banned-word",
    "banned-phrase", "stats-citation", "figure-unsourced", "substance-number",
    "substance-mechanism", "marketer-ending", "voice-opener-echo", "opener-not-followable",
    "voice-retired-phrase", "unfilled-placeholder", "third-party-name", "false-biography",
    "price-not-public", "source-shape", "voice-lint-error"])
def test_named_surgical_rules(rule):
    assert repair_scope.classify(rule) == S
    assert rule in repair_scope.SURGICAL_WHY


@pytest.mark.parametrize("rule", [
    "x-too-long", "length", "voice-match", "reply-too-short", "comment-too-long",
    "substance-fragment", "post-contract", "meta-narration", "day-repeat", "over-length",
    "reader-verdict", "editor-note", "facts-not-in-source", "voice-judge", "voice-echo",
    "critic-opening-launches-the-story", "voice-style-aggregate", "voicefp-short_share"])
def test_named_rewrite_rules(rule):
    assert repair_scope.classify(rule) == R


def test_an_unknown_rule_is_surgical_never_a_rewrite():
    assert repair_scope.classify("a-rule-nobody-has-written-yet") == S
    assert repair_scope.classify(None) == S and repair_scope.classify("") == S
    assert repair_scope.redraft_allowed("a-rule-nobody-has-written-yet") is False


def test_every_rule_the_reviser_has_guidance_for_was_decided_on_purpose():
    """Not left to fall through: each RULE_GUIDANCE key is in one of the two tables."""
    for rule in revise.RULE_GUIDANCE:
        decided = (rule in repair_scope.REWRITE_WHY or rule in repair_scope.SURGICAL_WHY
                   or any(rule.startswith(p) for p in repair_scope.REWRITE_PREFIXES))
        assert decided, "%s has guidance but no classification" % rule


def test_a_redraft_is_allowed_only_for_a_rewrite_event():
    for event in ("post-contract", "day-repeat", "over-length"):
        assert repair_scope.redraft_allowed(event)
    for event in ("emdash", "capitalization", "banned-word", "double-dash"):
        assert not repair_scope.redraft_allowed(event)


def test_one_rewrite_rule_makes_the_batch_a_rewrite():
    assert repair_scope.classify_all([{"rule": "emdash"}]) == S
    assert repair_scope.classify_all([{"rule": "emdash"}, {"rule": "x-too-long"}]) == R
    assert repair_scope.classify_all([]) == S


# ---- the check, with the details the real emitters write ---------------------------------

def _check(original, revised, violations):
    repair_scope.check_preserved(original, revised, violations)


def test_a_change_inside_the_flagged_sentence_passes_and_outside_it_refuses():
    v = [{"rule": "banned-word", "line": 1, "detail": "banned word: 'leverage'"}]
    post = "We leverage the queue. The job retries on failure. Nothing else moves."
    _check(post, "We use the queue. The job retries on failure. Nothing else moves.", v)
    with pytest.raises(repair_scope.PreservationRefused) as caught:
        _check(post, "We use the queue. The job tries again. Nothing else moves.", v)
    assert caught.value.changed == ["The job retries on failure."]


def test_the_negative_self_test_the_check_can_fail_on_a_one_character_change():
    v = [{"rule": "banned-word", "detail": "banned word: 'leverage'"}]
    post = "We leverage the queue. The job retries on failure."
    with pytest.raises(repair_scope.PreservationRefused):
        _check(post, "We use the queue. The job retries on failure!", v)


def test_whitespace_between_unflagged_sentences_is_not_a_change():
    v = [{"rule": "emdash", "detail": "x"}]
    _check("One — two.\n\nThree  stays.", "One, two.\n\nThree stays.", v)


def test_a_dropped_sentence_that_was_not_flagged_is_refused():
    v = [{"rule": "emdash", "detail": "x"}]
    with pytest.raises(repair_scope.PreservationRefused):
        _check("One — two. Three stays.", "One, two.", v)


def test_an_inserted_sentence_needs_an_additive_rule():
    post = "The queue stalled. Nobody noticed."
    added = "The queue stalled. The lock never released. Nobody noticed."
    with pytest.raises(repair_scope.PreservationRefused):
        _check(post, added, [{"rule": "banned-word", "detail": "banned word: 'queue'"}])
    _check(post, added, [{"rule": "substance-mechanism",
                          "detail": "no sentence says why it happened"}])


def test_a_capitalization_fix_may_touch_only_the_lowercase_starts():
    v = [{"rule": "capitalization", "line": 1,
          "detail": "sentence starts lowercase: 'it' (published content uses real caps)"}]
    _check("Fine here. it breaks. Fine again.", "Fine here. It breaks. Fine again.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check("Fine here. it breaks. Fine again.", "Fine there. It breaks. Fine again.", v)


def test_a_bare_i_flags_only_the_sentences_that_carry_it():
    v = [{"rule": "capitalization", "line": 1, "detail": "bare 'i' (use 'I')"}]
    _check("Fine here. then i left. Fine again.", "Fine here. then I left. Fine again.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check("Fine here. then i left. Fine again.", "Fine here. then I left. Fine now.", v)


def test_the_ending_rule_names_the_final_sentence_only():
    v = [{"rule": "marketer-ending", "line": 1,
          "detail": "the post ends like a marketer: ends on a question. Rewrite the LAST LINE"}]
    _check("It broke. We fixed it. Sound familiar?", "It broke. We fixed it.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check("It broke. We fixed it. Sound familiar?", "It failed. We fixed it.", v)


def test_the_opener_rules_name_the_first_sentence_only():
    v = [{"rule": "opener-not-followable", "line": 1,
          "detail": "a stranger who never read the source cannot follow the first line: x"}]
    _check("It broke. We fixed it.", "The queue broke. We fixed it.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check("It broke. We fixed it.", "The queue broke. We repaired it.", v)


def test_a_figure_rule_flags_the_sentence_carrying_the_figure():
    v = [{"rule": "figure-unsourced",
          "detail": "figure(s) not found in the source this post came from: 80%. A number..."}]
    _check("We shipped it. 80% of threads filed themselves. Done.",
           "We shipped it. 4 of 5 threads filed themselves. Done.", v)


def test_a_violation_that_points_at_nothing_fails_open_and_says_so(capsys):
    """The reviewer's round 1 major: "cannot locate" must not mean "nothing may change"."""
    v = [{"rule": "a-rule-nobody-has-written-yet", "detail": "x"}]
    _check("It may drop 3 rows.", "It drops rows.", v)
    assert "could not locate a-rule-nobody-has-written-yet" in capsys.readouterr().err


def test_source_shape_is_located_by_its_own_detector_not_its_detail():
    v = [{"rule": "source-shape", "line": 1,
          "detail": "this is source material, not a post: repo path or filename."}]
    post = "It held. The retry lived in cycle.py and two people read it. It stayed up."
    _check(post, "It held. The retry lived in the scheduler and two people read it. "
                 "It stayed up.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check(post, "It held. The retry lived in the scheduler and two people read it. "
                     "It stayed up all week.", v)


def test_a_one_character_finding_is_a_span_and_a_one_letter_word_is_not():
    spans = repair_scope._spans({"rule": "writer-notes-in-post",
                                 "detail": "a markdown quote or code wrapper ('>'): wrapped."})
    assert ">" in spans
    assert "a" not in repair_scope._spans({"rule": "x", "detail": "the word 'a' is used"})


def test_instruction_prose_after_the_finding_is_not_read_as_a_span():
    detail = ("this post names a price: ['$5,000']. No price may leave the repo "
              "(RULE-2026-10-16-F). a build is priced on the free 30-minute call.")
    spans = repair_scope._spans({"rule": "price-not-public", "detail": detail})
    assert "$5,000" in spans and "2026" not in spans and "30" not in spans


def test_a_rewrite_batch_skips_the_check():
    _check("One. Two. Three.", "Four.", [{"rule": "x-too-long", "detail": "too long"}])
    _check("One. Two. Three.", "Four.", [{"rule": "emdash"}, {"rule": "editor-note"}])


def test_the_refusal_is_a_meaning_refusal_so_every_caller_already_handles_it():
    assert issubclass(repair_scope.PreservationRefused, revise.MeaningRefused)
    assert revise.PreservationRefused is repair_scope.PreservationRefused


# ---- round 2: a span that crosses a sentence boundary, a miscased proper noun ----------------

def test_a_two_sentence_span_flags_both_sentences_so_the_fix_to_the_second_passes():
    v = [{"rule": "slop-contrast-bridge", "line": 1, "detail":
          "templated shape that costs reach: \"That's not a tooling problem. It's a\". "
          "Say what it is."}]
    post = "The audit held. That's not a tooling problem. It's a routing problem. Nobody noticed."
    _check(post, "The audit held. The routing broke. Nobody noticed.", v)
    # negative self-test: the sentence outside the span still refuses
    with pytest.raises(repair_scope.PreservationRefused):
        _check(post, "The audit failed. The routing broke. Nobody noticed.", v)


def test_a_two_sentence_span_in_single_quotes_flags_both_sentences():
    v = [{"rule": "slop-generic-advice", "line": 1, "detail":
          "templated shape: 'Stop guessing at the queue depth. Start measuring'. Join them."}]
    post = "Stop guessing at the queue depth. Start measuring it on every run. It held."
    _check(post, "Measure the queue depth on every run. It held.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check(post, "Measure the queue depth on every run. It failed.", v)


def test_a_miscased_proper_noun_flags_its_own_sentence_not_a_lowercase_start():
    v = [{"rule": "capitalization", "line": 1,
          "detail": "proper noun miscased: 'railway' should be 'Railway'"}]
    post = "the queue stalled last night. The order form runs on railway. It came back."
    _check(post, "the queue stalled last night. The order form runs on Railway. It came back.", v)
    with pytest.raises(repair_scope.PreservationRefused):
        _check(post, "The queue stalled last night. The order form runs on Railway. It came back.", v)

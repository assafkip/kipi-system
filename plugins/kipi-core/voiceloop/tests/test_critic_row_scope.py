"""A failed critic row is repaired at its sentence, never by rewriting the post (ASK-7285).

Why this file: consulting #1010/#1011 (ASK-7284) moved critic rows from REWRITE to
SURGICAL. The reproducer that proved it lives in consulting's own pipeline tests, which
the skeleton never runs. Before this pin, the skeleton copy of repair_scope could be
reverted to "every critic-<id> row is a rewrite" with every upstream test still green,
and the next sync would carry that revert into consulting and chief.

Founder, 2026-12-16: "But we're not redoing the whole post every time. That's in the
rules." And: "This should be fixed everywhere that rule exists."
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from voiceloop import repair_scope  # noqa: E402


def test_a_located_critic_row_is_surgical():
    # Engine proof FINAL5: drafts ended on this one row after two whole-post rewrites.
    assert repair_scope.classify("critic-opening-launches-the-story") == repair_scope.SURGICAL


def test_only_the_whole_post_critic_row_stays_a_rewrite():
    assert repair_scope.classify("critic-never-writes-about") == repair_scope.REWRITE


def test_the_reviser_is_told_where_to_change():
    v = {"rule": "critic-opening-launches-the-story", "detail": "the opening does not launch"}
    guidance = repair_scope.critic_guidance(v, "First sentence here. Second one there.")
    assert guidance and "sentence" in guidance.lower()

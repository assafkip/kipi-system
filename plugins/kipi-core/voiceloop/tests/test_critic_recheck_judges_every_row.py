#!/usr/bin/env python3
"""After the one combined fix, the re-check judges EVERY row again (ASK-7295).

Why this file exists: #1015 and #1021 let a PASS "carry" onto the revised text when the
fix changed only the sentences the failed rows located. Three review rounds on the
kipi-system mirror (#1269) each found a new hole. Round 3: a failed row whose quote
locates the only sentence lets a total rewrite into a pitch keep 11 of 15 PASSes and be
ACCEPTED. A critic row asks about the WHOLE post, so where the bytes changed cannot bound
whether its verdict still holds. The carry was removed; a verdict is reused only on the
bytes it was given on. RCA: q-system/output/rca/rca-critic-carry-three-review-rounds-2026-12-17.md

Kept on purpose: every row is judged in parallel and every failure goes to ONE revise.
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from voiceloop import critic  # noqa: E402

S1 = "Alpha opened the meeting with a loud claim."
S2 = "Bravo answered with a list of three nouns."
S3 = "Charlie took the notes by hand."
S4 = "Delta closed the laptop at noon."
DRAFT = " ".join([S1, S2, S3, S4])
IDS = ("a", "b", "c", "d")
ROWS = [{"id": rid, "tier": "quality", "text": "RULE-%s: the post holds rule %s." % (rid, rid)}
        for rid in IDS]


def _run(tmp_path, draft, fail_on, reviser):
    path = tmp_path / "checklist.json"
    path.write_text(json.dumps(ROWS), encoding="utf-8")
    calls = []

    def runner(prompt):
        rid = next(r["id"] for r in ROWS if r["text"] in prompt)
        calls.append(rid)
        quote = fail_on.get(rid)
        if quote and quote in prompt:
            return 'EVIDENCE: the post says "%s" here.\nVERDICT: FAIL\n' % quote
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(
        draft, "linkedin", path=str(path), log_path=str(tmp_path / "critic-log.jsonl"),
        runner=runner, reviser=reviser, regate=lambda text: (text, []),
        at="2026-12-17T00:00:00Z")
    return outcome, calls


def test_a_fix_confined_to_the_flagged_sentences_still_rejudges_every_row(tmp_path):
    """The case the carry skipped: only S1 and S2 changed, rows c and d had passed."""
    seen = []

    def reviser(text, violations):
        seen.append(sorted(v["rule"] for v in violations))
        return text.replace(S1, "Alpha opened quietly.").replace(S2, "Bravo answered plainly.")

    outcome, calls = _run(tmp_path, DRAFT, {"a": S1, "b": S2}, reviser)

    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert seen == [["critic-a", "critic-b"]], "both failures go to ONE revise"
    assert sorted(calls[:4]) == sorted(IDS)
    assert sorted(calls[4:]) == sorted(IDS), (
        "the re-check skipped rows on revised bytes: %s" % calls[4:])


def test_round_3_shape_a_whole_post_rewrite_rejudges_every_row(tmp_path):
    """One sentence, a failed row quoting it, a rewrite into a pitch: nothing is carried."""
    pitch = "Buy my course today, link below, limited seats."

    outcome, calls = _run(tmp_path, S1, {"a": S1}, lambda text, v: pitch)

    assert sorted(calls[:4]) == sorted(IDS)
    assert sorted(calls[4:]) == sorted(IDS), calls[4:]
    assert "carried" not in json.dumps(critic.read_log(str(tmp_path / "critic-log.jsonl")))
    assert outcome.status == critic.ACCEPTED, outcome.reasons

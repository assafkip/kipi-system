#!/usr/bin/env python3
"""Judge every row, fix every failure in ONE revise, re-judge only what the fix touched.

Founder, 2026-12-17, verbatim: "Isn't running one check at a time going to continue to
multiple falls because one check fixes and another finds the issue. Why not run all the
tests and then do one big fix". And, same day: "That should apply to all writing done by
voice loop. Posts and comments".

What was already true before this file (read in critic.run and cycle's post loop): every
row is judged in parallel, and every failure goes to the reviser in one call. What was
not: the re-check judged all ~15 rows again, about 20 critic calls per draft against the
400-a-day cap (measured 2026-12-17: 195 critic.judge() calls in one 86-minute run).

The carry rule (Sana call, approved by the coordinator 2026-12-17): a row that PASSED
keeps its PASS on the revised text only when repair_scope proves the revision changed
nothing but the sentences the failed rows located. Any wider change, or a failed row that
locates no sentence, re-judges every row. Failed rows are always judged again.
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

ROWS = [{"id": rid, "tier": "quality", "text": "RULE-%s: the post holds rule %s." % (rid, rid)}
        for rid in ("a", "b", "c", "d")]


def _checklist(tmp_path):
    path = tmp_path / "checklist.json"
    path.write_text(json.dumps(ROWS), encoding="utf-8")
    return str(path)


def _runner(fail_on, calls):
    """Answers per row. `fail_on` maps a row id to the sentence its FAIL evidence quotes."""
    def run(prompt):
        rid = next(r["id"] for r in ROWS if r["text"] in prompt)
        calls.append(rid)
        quote = fail_on.get(rid)
        if quote and quote in prompt:
            return 'EVIDENCE: the post says "%s" here.\nVERDICT: FAIL\n' % quote
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"
    return run


def _run(tmp_path, reviser):
    calls = []
    log = tmp_path / "critic-log.jsonl"
    outcome = critic.run(
        DRAFT, "linkedin", path=_checklist(tmp_path), log_path=str(log),
        runner=_runner({"a": S1, "b": S2}, calls), reviser=reviser,
        regate=lambda text: (text, []), at="2026-12-17T00:00:00Z")
    return outcome, calls, critic.read_log(str(log))


def test_two_failed_rows_get_ONE_revise_and_the_recheck_skips_untouched_rows(tmp_path):
    seen = []

    def reviser(text, violations):
        seen.append(sorted(v["rule"] for v in violations))
        return text.replace(S1, "Alpha opened quietly.").replace(S2, "Bravo answered plainly.")

    outcome, calls, log = _run(tmp_path, reviser)

    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert seen == [["critic-a", "critic-b"]], "one revise call must cover both failed rows"
    assert calls[:4] == ["a", "b", "c", "d"] or sorted(calls[:4]) == ["a", "b", "c", "d"]
    assert sorted(calls[4:]) == ["a", "b"], (
        "the re-check judged rows whose sentences the revision never touched: %s" % calls[4:])
    carried = [r for r in log if r.get("attempt") == 2 and r.get("stage") == critic.STAGE_CRITIQUE
               and r["constraint_id"] in {"c", "d"}]
    assert {r["constraint_id"] for r in carried} == {"c", "d"}
    assert all(r["verdict"] == critic.PASS and "carried" in r["detail"] for r in carried)


def test_a_revision_that_touches_an_unflagged_sentence_rejudges_EVERY_row(tmp_path):
    """The negative self-test: without it the skip above could be a skip of everything."""
    def reviser(text, violations):
        return (text.replace(S1, "Alpha opened quietly.").replace(S2, "Bravo answered plainly.")
                .replace(S4, "Delta left early."))

    outcome, calls, _log = _run(tmp_path, reviser)

    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert sorted(calls[4:]) == ["a", "b", "c", "d"], calls[4:]


def test_a_failed_row_that_locates_no_sentence_rejudges_EVERY_row(tmp_path):
    calls = []
    log = tmp_path / "critic-log.jsonl"

    def runner(prompt):
        rid = next(r["id"] for r in ROWS if r["text"] in prompt)
        calls.append(rid)
        if rid == "a" and S1 in prompt:
            return "EVIDENCE: the whole post leans on a claim it never earns, overall.\nVERDICT: FAIL\n"
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(
        DRAFT, "linkedin", path=_checklist(tmp_path), log_path=str(log), runner=runner,
        reviser=lambda text, v: text.replace(S1, "Alpha opened quietly."),
        regate=lambda text: (text, []), at="2026-12-17T00:00:00Z")

    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert sorted(calls[4:]) == ["a", "b", "c", "d"], calls[4:]


def _rows_with(extra, tmp_path):
    rows = ROWS + extra
    path = tmp_path / "checklist.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return str(path), rows


def test_a_row_defined_by_a_position_is_rejudged_when_that_sentence_changed(tmp_path):
    """Review major (PR #1015): `ending-discipline` reads the last sentence. A fix to the last
    sentence for another row must not let ending-discipline keep its PASS."""
    path, rows = _rows_with([{"id": "ending-discipline", "tier": "quality",
                              "text": "RULE-end: the ending holds."}], tmp_path)
    calls = []

    def runner(prompt):
        rid = next(r["id"] for r in rows if r["text"] in prompt)
        calls.append(rid)
        if rid == "a" and S4 in prompt:
            return 'EVIDENCE: the post says "%s" here.\nVERDICT: FAIL\n' % S4
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(DRAFT, "linkedin", path=path, log_path=str(tmp_path / "log.jsonl"),
                         runner=runner, reviser=lambda t, v: t.replace(S4, "Delta left early."),
                         regate=lambda t: (t, []), at="2026-12-17T00:00:00Z")
    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert sorted(calls[5:]) == ["a", "ending-discipline"], calls[5:]


def test_a_fix_that_reorders_sentences_carries_nothing(tmp_path):
    """Review major (PR #1015): repair_scope lets a sentence MOVE; a moved post re-judges all."""
    def reviser(text, violations):
        return " ".join(["Alpha opened quietly.", "Bravo answered plainly.", S4, S3])

    outcome, calls, _log = _run(tmp_path, reviser)
    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert sorted(calls[4:]) == ["a", "b", "c", "d"], calls[4:]


def test_a_recheck_whose_every_asked_row_was_refused_is_GATED_not_accepted(tmp_path):
    """Review minor (PR #1015): carried PASSes are not a judgment of the revised bytes."""
    path, rows = _rows_with([{"id": "s1", "tier": "style", "text": "RULE-s1: style holds."}],
                            tmp_path)
    log = tmp_path / "log.jsonl"

    def runner(prompt):
        rid = next(r["id"] for r in rows if r["text"] in prompt)
        if "Alpha opened quietly." in prompt:
            return critic._GATE_REFUSED
        if rid == "s1":
            return 'EVIDENCE: the post says "%s" here.\nVERDICT: FAIL\n' % S1
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(DRAFT, "linkedin", path=path, log_path=str(log), runner=runner,
                         reviser=lambda t, v: t.replace(S1, "Alpha opened quietly."),
                         regate=lambda t: (t, []), at="2026-12-17T00:00:00Z")
    assert outcome.status == critic.GATED, (outcome.status, outcome.reasons)


def test_a_carried_row_writes_no_format_violation_row(tmp_path):
    """Review minor (PR #1015): STAGE_FORMAT counts model answers that broke the contract."""
    def reviser(text, violations):
        return text.replace(S1, "Alpha opened quietly.").replace(S2, "Bravo answered plainly.")

    _outcome, _calls, log = _run(tmp_path, reviser)
    assert not [r for r in log if r.get("stage") == critic.STAGE_FORMAT], log


def test_a_fold_repair_that_MOVES_a_sentence_up_carries_nothing(tmp_path):
    """Review round 2 (PR #1015): repair_scope lets a fold row move a late sentence into the
    fold, and unflagged_changes then reports nothing changed. Without the no-moves guard every
    unpositioned row kept a PASS on a post whose order it never judged."""
    long1 = "Alpha spent the first half of the year moving every queue into one place for the team."
    long2 = "Bravo kept a spreadsheet of each case that bounced between the fraud and policy desks."
    long3 = "Charlie read the vendor contract twice and found the clause nobody had ever invoked."
    late = "Then the one case that mattered came back marked done with half its files never opened."
    draft = " ".join([long1, long2, long3, late])
    path, rows = _rows_with([{"id": "strongest-material-is-above-the-fold", "tier": "quality",
                              "text": "RULE-fold: the strongest material is above the fold."}],
                            tmp_path)
    calls = []

    def runner(prompt):
        rid = next(r["id"] for r in rows if r["text"] in prompt)
        calls.append(rid)
        if rid == "strongest-material-is-above-the-fold" and prompt.rstrip().endswith(late):
            return "EVIDENCE: the strongest material sits at the very end.\nVERDICT: FAIL\n"
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(draft, "linkedin", path=path, log_path=str(tmp_path / "log.jsonl"),
                         runner=runner,
                         reviser=lambda t, v: " ".join([late, long1, long2, long3]),
                         regate=lambda t: (t, []), at="2026-12-17T00:00:00Z")
    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert sorted(calls[5:]) == sorted(r["id"] for r in rows), calls[5:]


def test_a_failed_FOLD_row_carries_nothing_even_when_only_the_fold_changed(tmp_path):
    """kipi-system #1269 review, major: the fold row locates the whole first 200 characters,
    so a rewrite of that block let every unpositioned row keep a PASS given on the old one."""
    long1 = "Alpha spent the first half of the year moving every queue into one place for the team."
    long2 = "Bravo kept a spreadsheet of each case that bounced between the fraud and policy desks."
    long3 = "Charlie read the vendor contract twice and found the clause nobody had ever invoked."
    late = "Then the one case that mattered came back marked done with half its files never opened."
    draft = " ".join([long1, long2, long3, late])
    fixed = " ".join(["The case that mattered came back done with half its files unopened.",
                      "Nobody had read past the summary.", long3, late])
    path, rows = _rows_with([{"id": "strongest-material-is-above-the-fold", "tier": "quality",
                              "text": "RULE-fold: the strongest material is above the fold."}],
                            tmp_path)
    calls = []

    def runner(prompt):
        rid = next(r["id"] for r in rows if r["text"] in prompt)
        calls.append(rid)
        if rid == "strongest-material-is-above-the-fold" and long1 in prompt:
            return "EVIDENCE: the strongest material sits at the very end.\nVERDICT: FAIL\n"
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(draft, "linkedin", path=path, log_path=str(tmp_path / "log.jsonl"),
                         runner=runner, reviser=lambda t, v: fixed,
                         regate=lambda t: (t, []), at="2026-12-17T00:00:00Z")
    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert sorted(calls[5:]) == sorted(r["id"] for r in rows), calls[5:]


#: A REAL critic FAIL, copied verbatim from the content engine's critic log (2026-10-02T13:05:02Z,
#: row he-is-in-it). The prompt says "Quote nothing." and the model quoted anyway: measured
#: 2026-12-17 on that log, 111 of 228 FAILs on rows with no position located a sentence.
REAL_SENTENCE = ("Before one number lands in the books, somebody burns a week turning a bank's "
                 "own records back into the data the bank already had.")
REAL_EVIDENCE = ('EVIDENCE: The post is a single sentence describing the incident entirely in '
                 'third person ("somebody burns a week") with no first-person pronoun and no '
                 'reference to his own parallel handling of the same case type. VERDICT: FAIL')


def test_a_REAL_row_with_REAL_evidence_carries_the_untouched_passes(tmp_path):
    """#1269 review rounds 1 and 2: the carry must fire for a real checklist id with no
    position and the critic's real EVIDENCE wording, not only for synthetic ids and a
    quoting fake runner."""
    real = [{"id": "he-is-in-it", "tier": "quality", "text": "RULE-in: he is in it."}]
    path, rows = _rows_with(real, tmp_path)
    draft = " ".join([REAL_SENTENCE, S2, S3])
    fixed = " ".join(["Before one number lands in the books, I burn a week turning a bank's "
                      "own records back into the data the bank already had.", S2, S3])
    calls = []

    def runner(prompt):
        rid = next(r["id"] for r in rows if r["text"] in prompt)
        calls.append(rid)
        if rid == "he-is-in-it" and "somebody burns a week" in prompt:
            return REAL_EVIDENCE + "\n"
        return "EVIDENCE: the post holds it.\nVERDICT: PASS\n"

    outcome = critic.run(draft, "linkedin", path=path, log_path=str(tmp_path / "log.jsonl"),
                         runner=runner, reviser=lambda t, v: fixed,
                         regate=lambda t: (t, []), at="2026-12-17T00:00:00Z")
    assert outcome.status == critic.ACCEPTED, outcome.reasons
    assert calls[len(rows):] == ["he-is-in-it"], calls[len(rows):]

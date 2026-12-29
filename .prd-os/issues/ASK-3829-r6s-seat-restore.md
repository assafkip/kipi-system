---
id: ASK-3829-r6s-seat-restore
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
  - q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh
  - q-system/.q-system/scripts/test/fixtures/ask7787-risk-sweep/pr-1861.gh.json
  - q-system/.q-system/scripts/test/fixtures/ask7787-risk-sweep/pr-1861.primary.json
  - q-system/.q-system/scripts/test/fixtures/ask7787-risk-sweep/pr-1861.second.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_risk_sweep.py
  - bash q-system/.q-system/scripts/test/test-risk-seat-answer-stands.sh
required_reviews: []
work_order: stated
run_step: "cap-ladder.py restores the approval of pull request 1861 at a70b9c77 with one gate-only run and no model call"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T05:03:08Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

An approval taken back by a second start that gave no verdict comes back when both readers approved that same commit. cap-ladder.py risk_sweep() restores it and posts the gate with --gate-only, no model call, only when the first approval is kept in the record and a usable approval by another model stands at exactly this head. A refusal, the same model, another head or an unusable record is never restored. review-risk-lib.sh risk_demote() takes no approval back for a start without a verdict while the script's own second reader still reads that head.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: An approval taken back by a second start that gave no verdict comes back when both readers approved that same commit. cap-ladder.py risk_sweep() restores it and posts the gate with --gate-only, no model call, only when the first approval is kept in the record and a usable approval by another model stands at exactly this head. A refusal, the same model, another head or an unusable record is never restored. review-risk-lib.sh risk_demote() takes no approval back for a start without a verdict while the script's own second reader still reads that head.
Readers: cap-ladder.py main() calls risk_sweep() every run; every closer reads the same verdict record
Writers: risk_demote() and risk_sweep() write the gating verdict record; review-risk-lib.sh posts the status
Callers: com.kipi.cap-ladder; pr-review-agent.sh at a cap refusal and at a second reader's answer
Copies: the pinned job checkout of com.kipi.cap-ladder, moved by kipi-job-pinned.sh
Deliberate break: _both_approved() returns False; the restored cases have to go red.
Live check: cap-ladder.py restores the approval of pull request 1861 at a70b9c77 with one gate-only run and no model call

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

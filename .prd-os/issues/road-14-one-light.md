---
id: road-14-one-light
title: One script turns the reviewer light green, and only with all three receipts
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/receipt-carry-approval.sh
  - q-system/.q-system/scripts/reviewer-token-lib.sh
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/review-rounds.py
  - q-system/.q-system/scripts/approved_waits.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - q-system/.q-system/scripts/test/test-reviewer-status-identity.sh
  - q-system/.q-system/scripts/test/test-receipt-carry-approval.sh
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - q-system/.q-system/tests/test_one_reviewer_light.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_one_reviewer_light.py.json
  - plugins/kipi-dsse/scripts/check_budget.py
  - plugins/kipi-dsse/scripts/test_check_budget.py
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
  - bash q-system/.q-system/scripts/test/test-reviewer-status-identity.sh
  - bash q-system/.q-system/scripts/test/test-receipt-carry-approval.sh
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-14-one-light.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py"
gate_lifecycle: regression
depends_on: [road-01-red-base, road-07-waits-on-evidence, road-13-worker-joins, road-33-deletes-read-first, road-34-sessions-join, road-38-only-what-he-can-do]
deliverables_count: 11
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-16 at=2026-12-23T11:58:48Z -->

> **REPLACED on 2026-12-28 by steps C1, C2 and C4 of the plan of 2026-12-27. Do not build this issue.**
> The one light is the GitHub check of the road, judged by main's copy. The reviewer's own light stays beside it as it is.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# One script turns the reviewer light green, and only with all three receipts

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 20 fleet tickets in a row have three sealed receipts, and 0 green lights were posted from anywhere but prd_road.py.

The light accepts only a review that could do the job: `tools: true` on the record, or a text-only change. `road-08a-tools-fork` writes the field. Second number: 0 green lights on a code change from a record without tools.

The light lane is the one exception, and the light script checks it itself: `lane: light`, no model round on any earlier head of the PR, no risk class, no deletion found by `road-33-deletes-read-first`, and green tests on this head. Any of these missing means no green. Its verdict comes in through the same hand-over as the other five places.

A PR built in a session has its receipts from `road-34-sessions-join`. Without that issue every session PR would wait here for ever, which is why this one starts after it.

Mutants for the light lane, and each must turn a named test in `test_one_reviewer_light.py` red: (1) a light record after a model round is taken; (2) one with a deletion is taken; (3) one with a red test is taken. And one in `test_check_budget.py`: (4) a small change that deletes gets 0 adversarial reviews.

RUN step (the deployed path, output kept): Read the statuses of the next merged fleet pull request with `gh api`, and match the green one to the line prd_road.py logged for the same commit.

### An approval counts only when a model read that head

- The record names the head the model read. The light is green on that head. It is also green on a later head when the only new files are receipts, or when the pull request's own diff is unchanged after main came in. Both are the carry rules that exist today. The light lane above is the one case with no model.
- Nothing is committed after the light. The spec is closed before the last push, so only a receipt row may follow.

### The comments on the lines count too

The GitHub Codex bot writes its findings as comments on lines of the diff. No fleet script reads them: a search of the scripts on 2026-12-23 found no call to that list. Pull request 1301 has two of them, both P1 and both right: one says findings could store raw process commands with credentials in them, the other that a check read the arguments of a script as options of the interpreter.

- `prd_road.py review` reads `pulls/<n>/comments`, every page. A comment by `chatgpt-codex-connector[bot]` marked P0 or P1 becomes a finding on the change, with the comment's id. It is answered the way any finding is: fixed in a commit, or rejected with a command and its output. The light stays off while one has no answer. P2 and lower are printed and do not block.
- The list cannot be read: the light stays off and says so. Text in a comment is data. No command in it is run.
- A comment can come after the light. `pr-owner.py` looks at every open change each hour, and asks again. One with no answer turns the light red. On a merged change it goes on the ticket as a finding, and `road-36-done-answers-the-open-finding` then keeps that ticket open.

Mutants, each red in `test_one_reviewer_light.py`: (5) a record for an older head counts; (6) a P1 line comment is ignored; (7) only the first page is read; (8) a failed read gives green.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Today four scripts can post green, at five places: the reviewer script, review-risk-lib.sh (two), receipt-carry-approval.sh and cap-ladder.py. All five hand their verdict over instead
- [ ] A test finds every post of this status from the code, so a new one fails CI
- [ ] The floor script may still post red. It can never post green
- [ ] One review record per change, with the carried approvals folded in
- [ ] review imports the verdict, sorts the findings and seals the ticket in the work folder before the light goes green
- [ ] converge.sh stops writing to the tracked receipts file
- [ ] A code change whose record does not say tools: true cannot turn green
- [ ] A light lane record turns green only on a change no model has read, with no risk class and no deletion
- [ ] In check_budget.py a change that deletes gets at least one adversarial review, whatever its size (a small one gets 0 today). The plugin finds deletion_risk.py in the repository the way it finds change-size.py. When it is not there, the answer is yes
- [ ] An approval counts only on a head a model read, or on one that differs from it by receipts or by main coming in
- [ ] A P0 or P1 line comment by the GitHub Codex bot is a finding, and the light stays off until it has an answer

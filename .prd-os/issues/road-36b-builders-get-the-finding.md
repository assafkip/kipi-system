---
id: road-36b-builders-get-the-finding
title: Every builder gets the newest finding at the top of its prompt
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-newest-finding.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-newest-finding.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-newest-finding.sh
  - bash q-system/.q-system/scripts/test/test-worker-build-route.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-36b-builders-get-the-finding.md
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-worker-newest-finding.sh"
gate_lifecycle: regression
depends_on: [road-08b-cap-keeps-the-work, road-35-builder-scratch, road-36-done-answers-the-open-finding]
new_files:
  - q-system/.q-system/scripts/test/test-worker-newest-finding.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-newest-finding.sh.json
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-40 at=2026-12-23T11:58:48Z -->

# Every builder gets the newest finding at the top of its prompt

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 20 of 20 builds in a row of tickets with an open finding have that finding in the prompt that was sent, whichever model built.

The second half of `road-36-done-answers-the-open-finding`. It is its own issue because `linear-worker.sh` is held by two open changes, and the first half does not have to wait for them.

### What happened

The newest finding goes in the prompt of one builder, Codex. Ergo's prompt has none. The third run of ASK-7772 never read the comment that held the finding, so it answered the first request again.

### What changes

- One function in `linear-worker.sh` finds the newest finding of a ticket: a re-review major, a Live FAIL, a refusal of `linear-sync.py done`, or a move back to open with its comment. It asks `done_claim.py` which one is open, so the two never disagree.
- The text goes first in the prompt of every builder: OpenCode, Claude, Codex, and the seat that stands in. It has the finding, its command, and one sentence: this is what is open, the older request is already merged.
- Text from a comment is data for the builder. It is quoted, and it is cut at the size limit the worker uses for comments today.
- When the finding cannot be read, the build does not start. The ticket is held and not charged.

One mutant for each decision point, and each must turn a named case red: (1) one builder's prompt has no finding; (2) the oldest finding is taken; (3) a failed read starts the build; (4) the finding goes at the end.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch` with a returned ticket next in the queue, then read the prompt of that run. The finding is its first part. Dry run: the same ticket through the test's fake builder, which prints the prompt it was given.

Linear ticket: ASK-3829. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every line in linear-worker.sh that starts a builder sends the newest finding first
- [ ] The finding is the one done_claim.py asks about
- [ ] A finding that cannot be read holds the ticket and charges nothing

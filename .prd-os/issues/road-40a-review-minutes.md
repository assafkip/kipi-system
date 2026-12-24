---
id: road-40a-review-minutes
title: The minutes of a review are counted by one tool, and the replay set is fixed
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/review_minutes.py
  - q-system/.q-system/scripts/test/test_review_minutes.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_review_minutes.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_review_minutes.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40a-review-minutes.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_minutes.py"
gate_lifecycle: regression
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-53 at=2026-12-24T05:08:31Z -->

# The minutes of a review are counted by one tool, and the replay set is fixed

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: one command prints where the minutes of the reviews went, the replay set of 40 changes is written down by code, and today's reviewer has a score on it, all before the new way runs once.

Founder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: "Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us."

`road-40-fast-reviews` must be faster and find no fewer faults. That can only be said with one instrument and one set, fixed before the change. Neither needs `road-08a-tools-fork`, so they are built first.

### The tool

`review_minutes.py` reads the records that exist. It calls no model, and it writes only the file it is told to write.

1. `report --days N` reads the review files and the session records of the reviewer. For each seat (Opus with tools, Codex with tools, without tools) it prints the reads, the median, how many of 10 ended in under 12 minutes, and the reads with no verdict. For Opus with tools it prints the share of the minutes: before the model starts, model turns, tests, own probes, waiting, reading files, GitHub, after. Tool times that overlap are counted once.
2. A review that still runs is not counted. A review whose session record is gone is counted as "no session record" and not as a fast one.
3. `set --out FILE` writes the replay set from the re-review ledger: each PR with a fault that was proven on main, with its faults, and 15 PRs approved with no major, picked by the hash of the PR number. The newest ledger row of a PR counts. It names the head commit and the base commit of each. It refuses to write over a set that exists.
4. `score --set FILE --old DIR --new DIR --labels FILE` compares the two ways. The labels say which known fault each finding matches. A finding with no label stops the score. So does a change that one way has not read. It prints the known faults found by each way, each known blocker missed, the false majors on the 15 clean changes, the minutes, and PASS or FAIL by the bar in `road-40-fast-reviews`.

### The set, counted on 2026-12-23

The ledger holds 25 PRs of this repository with a fault that was proven on main, 32 faults in all. 5 more PRs hold only majors that were not found on main when they were checked. Those may be mended since or never true, so they are left out. 54 PRs were approved with no major.

A limit of the set: Opus found these faults on the merged change. So the set leans to what Opus finds. Both ways are read on it anew, which keeps the comparison fair.

One mutant for each decision point, and each must turn a named test red: (1) a running review is counted; (2) two tools at the same time count twice; (3) a missing session record counts as 0 minutes; (4) a fault that was not found on main gets into the set; (5) an old ledger row wins over a new one; (6) the set is written over; (7) a finding with no label is passed over; (8) a change that one way did not read is passed over; (9) fewer known faults found is a PASS; (10) a missed blocker is a PASS when the count is equal.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): from the pinned checkout, `review_minutes.py report --days 7`, then `set --out ~/.local/state/kipi/review-replay/road-40-set.json`, then the 40 replays of today's reviewer when the Mac is free. Dry run: `review_minutes.py report --days 7`.

Linear ticket: ASK-7844. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] `report` prints the reads and the minutes of each seat, and the share of each step for Opus with tools
- [ ] A review that runs, or that has no session record, is never counted as a fast one
- [ ] The replay set is picked by code from proven faults, and is written one time
- [ ] `score` says PASS or FAIL by the bar, and stops on a gap in place of guessing

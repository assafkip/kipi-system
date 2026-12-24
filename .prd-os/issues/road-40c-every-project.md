---
id: road-40c-every-project
title: The faster review runs in every project, and the report shows it for each one
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review_minutes.py
  - q-system/.q-system/scripts/test/test_review_minutes.py
  - q-system/.q-system/scripts/test/test-review-hand-over.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-hand-over.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-hand-over.sh
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_review_minutes.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40c-every-project.md
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-review-hand-over.sh"
gate_lifecycle: regression
depends_on: [road-40-fast-reviews]
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-55 at=2026-12-24T08:30:39Z -->

# The faster review runs in every project, and the report shows it for each one

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: every registered project has the same reviewer files on its main branch as the dispatch checkout, 0 reviews in 7 days ran an older copy without saying so, and the report shows the minutes before and after for each project.

Founder, voice, 2026-12-23 about 11:50 PM Pacific, verbatim: "Then, of course, merge it across the entire fleet because everything working it should um, be more efficient. The goal of everything I'm doing now is trying to get tickets to take less time."

### How it is today

- The fleet worker starts the reviewer that lies next to it, so its reviews of any project run the dispatch checkout's copy.
- Each registered project has its own copy of the reviewer too: 13 of 13 rows on 2026-12-23. A session that starts that copy gets the change only after the sync.
- Of 12 reviews that ran at 11:51 PM, 4 named the dispatch copy, 3 named the shared checkout, and 5 were started by a relative path, so their copy is not known. The dispatch copy and the shared checkout were equal that night. Nothing makes them so, and the projects' copies were not compared.
- No hand-over exists for the reviewer. `kipi-dispatch-pinned.sh` moves the dispatcher to its pinned checkout, and the reviewer does not use it. `kipi review` runs the copy in the shared checkout.

### What changes

1. **The hand-over.** When a review starts from a copy older than the dispatch checkout's, it starts the dispatch copy with the same arguments, in the same folder, and ends with its exit code. Older means: the commit of its own checkout is an ancestor of the dispatch checkout's commit, the reviewer files differ, and none of its own is edited. A project's copy has another history, so there the file contents are looked up in the history of the dispatch checkout.
2. **The repository stays the same.** With no `--repo`, the reviewer takes the repository it was started from. The hand-over names that repository, or a project's review would read the wrong one.
3. **No hand-over, but a name.** A copy that is newer, edited or unknown runs itself and prints its version and the reason. So does any copy when the dispatch checkout is missing. A review is never refused for this.
4. **One time only.** A copy that was handed to does not hand over again.
5. **Tests stay on their own copy.** A test that runs the reviewer must never run the dispatch copy, or it proves the wrong file. About 40 test files name the reviewer with the real home folder. The builder runs them from a clean, older worktree and shows that each ran its own copy.
6. **The record holds what ran.** Each review record names the version of the reviewer, the commit that was read, and "handed over from" when that happened. `road-40a-review-minutes` then has the commit without asking GitHub.
7. **The rollout is read back.** `review_minutes.py rollout` compares the reviewer files on the main branch of each registered project with the dispatch checkout. A project that differs, or that could not be read, is a failure with its name and exit code 1.
8. **The report shows each project.** `report` prints reads, median and wait for each project, before and after a date. It also prints the time from start to merge for tickets. The start is the line the worker or the lane mark wrote when the work began. A ticket with no such line is counted as "no start".

The sync itself is not changed here, and `kipi-update.sh` is not edited. After each of `road-40b-no-test-twice` and `road-40-fast-reviews` merges, the next sync carries the files, and until this issue is built the comparison is made by hand and put on the ticket.

One mutant for each decision point, and each must turn a named test red: (1) an older copy runs itself in silence; (2) a newer or edited copy hands over; (3) the repository is lost in the hand-over; (4) an argument or the exit code is lost; (5) a handed copy hands over again; (6) a missing dispatch checkout ends the review; (7) a project that could not be read counts as equal; (8) a ticket with no start counts as 0.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): `review_minutes.py rollout` after the sync, one review started from an older copy, and `review_minutes.py report` by project for the 7 days before and after. Dry run: `review_minutes.py rollout`.

Linear ticket: ASK-7973. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A review started from an older copy runs the dispatch copy on the same repository, with the same arguments and exit code
- [ ] A copy that does not hand over prints its version and the reason, and a test always runs its own copy
- [ ] Each review record holds the reviewer version and the commit that was read
- [ ] `rollout` names each project whose reviewer files differ or could not be read, and fails on one
- [ ] `report` prints reviews by project, and start to merge for tickets, before and after a date

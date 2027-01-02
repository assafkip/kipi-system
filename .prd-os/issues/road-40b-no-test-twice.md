---
id: road-40b-no-test-twice
title: No test runs twice in a review, and no command runs past 90 seconds
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-lean-lib.sh
  - q-system/.q-system/scripts/reviewer-process-guard.py
  - q-system/.q-system/tests/test_review_lean.py
  - q-system/.q-system/tests/test_reviewer_process_guard.py
  - q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_review_lean.py
  - python3 -m pytest -q q-system/.q-system/tests/test_reviewer_process_guard.py
  - bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40b-no-test-twice.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_review_lean.py"
gate_lifecycle: regression
depends_on: [road-40a-review-minutes]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-53 at=2026-12-24T08:30:39Z -->

> **REPLACED on 2026-12-28 by steps S1 and S3 of the plan of 2026-12-27. Do not build this issue.**
> They shorten the read. The limit of 90 seconds for one command is not taken over: PR 1735 put a limit of 180 seconds on main.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# No test runs twice in a review, and no command runs past 90 seconds

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: over the first 100 reads by Opus with tools after the merge, 0 commands ran past 90 seconds plus 5 for the stop, and on the 40 changes of the replay set this reader finds at least as many known faults as today's, with 0 known blockers missed.

This is points 2 and 3 of `road-40-fast-reviews` as one small change. It goes first because it needs neither `road-08a-tools-fork` nor new files.

### What was measured on 2026-12-23

- 445 of 13,398 reviewer commands ran past 90 seconds, in 147 of 259 review sessions of all repositories. 849 of 2,361 command minutes came after the 90th second. That is a ceiling for the gain and not a promise: commands at the same time are each counted in full, and a reader may cut a command in two.
- The CLI holds the limit. With `BASH_MAX_TIMEOUT_MS` at 5 seconds, a command that asked for 10 minutes was stopped after 5. The same command without the limit ran to its end.
- With `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` the CLI refuses its background option. A plain `&` inside the shell gets past both: with the limit at 5 seconds such a command ran its full 20 and ended after the CLI had gone. About 30 commands of that day used one.
- In 41 of 55 merged changes the read started before the tests were green. So "still running" is the usual state, and the prompt must say what to do then.

### What changes

1. **The limit.** `review-lean-lib.sh` sets 90 seconds as the default and as the most for one command, and turns background commands off. `KIPI_REVIEW_LEAN=0` leaves the line as it is today.
2. **No way around it.** `reviewer-process-guard.py` refuses a command that leaves a process behind: a lone `&` outside quotes, `nohup`, `setsid` or `disown`. It names the reason and the 90 seconds.
3. **The test state of this commit.** The reviewer asks GitHub by commit, never by change number, because a push between the two gives the state of another commit. The reader gets each check with its state and its minutes, in a file and in the first message.
4. **What the reader does with it.** Green: these tests ran, do not run them again. Still running: GitHub holds the merge until they are green, so do not wait and do not run them. Red: read why, and report it if this change caused it. No answer from GitHub: the text says "not known" and never "green".
5. **Tests in a review.** A reader runs a test only to prove a finding, by path. A command that needs more than 90 seconds is written down in the finding with its reason. It is not a wait.

The state helper of the light lane is not changed. It decides an approval, and it has its own tests.

One mutant for each decision point, and each must turn a named test red: (1) the limit is not set; (2) only the default is set, so a reader can ask for more; (3) background commands are on; (4) a lone `&` passes; (5) `&&`, `2>&1` or an `&` in quotes is refused; (6) the state of another commit is given; (7) no answer from GitHub reads as green; (8) still running reads as green.

New tests go into the first required check, which exists. Commit them red before the code.

RUN step (the deployed path, output kept): the 40 replays with this reader, then `review_minutes.py score`, then `review_minutes.py report --days 7` from the pinned checkout. The reads, the model and the dollars are told before the replays start. Dry run: one review in replay mode, with the longest command of its session record printed.

Order in `pr-review-agent.sh`, agreed on 2026-12-23: Kimi with tools, 1508, 1607, this one, then the approval check of 1590. No line is shared.

If it finds fewer faults it does not ship. Point 5 is loosened first, then the limit.

Linear ticket: ASK-7973. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] One command of a reader stops at 90 seconds, also when the reader asks for more, and no command is left running in the background
- [ ] The reader gets the test state of its own commit, and "still running" or "not known" never reads as green
- [ ] A reader runs a test only to prove a finding, and the new reader meets the bar on the replay set

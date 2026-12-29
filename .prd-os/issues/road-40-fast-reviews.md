---
id: road-40-fast-reviews
title: A review with tools ends in minutes and finds the same faults
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/review_readers.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/review-lean-lib.sh
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/review-tier.py
  - q-system/.q-system/scripts/review-redrive.py
  - q-system/.q-system/scripts/test/test_review_readers.py
  - q-system/.q-system/scripts/test/test-review-seats-together.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_review_readers.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-seats-together.sh.json
  - q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/scripts/test/test-review-redrive.sh
  - q-system/.q-system/scripts/test/test-review-redrive-absent.py
  - q-system/.q-system/scripts/review_minutes.py
  - q-system/.q-system/scripts/test/test_review_minutes.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_review_readers.py
  - bash q-system/.q-system/scripts/test/test-review-seats-together.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40-fast-reviews.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_readers.py"
gate_lifecycle: regression
depends_on: [road-08a-tools-fork, road-40a-review-minutes, road-40b-no-test-twice, road-40d-read-after-main]
deliverables_count: 7
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-53 at=2026-12-24T08:30:39Z -->

> **REPLACED on 2026-12-28 by steps S1, S3 and S5 of the plan of 2026-12-27. Do not build this issue.**
> S1 is the newer reviewer, S3 the end line of a repair read, S5 the trial on normal changes. Several readers side by side for one change are not built.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# A review with tools ends in minutes and finds the same faults

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: over 7 days, reviews by Opus with tools have a median of 6 minutes or less from start to verdict, 9 of 10 end in under 12, and in the replay below the new way finds at least as many of the known faults as the way it replaces, with 0 known blockers missed.

Founder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: "Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us. And the other second one that we have no merge queue. And work those into the plan, ensure they are in the plan so we can build that."

### Where the minutes go

Read from the session records of the reviewer, file stamp to verdict. `road-40a-review-minutes` puts the tool in the repository as `review_minutes.py`, so the number after the change comes from the same instrument.

| | Opus with tools, 2026-12-23 | Opus with tools, 12-16 to 12-22 |
|---|---|---|
| Reviews | 61 | 371 |
| Median minutes | 17.1 | 11.8 |
| Under 5 minutes | 8 | 68 |
| Model turns, share of all minutes | 51% | 64% |
| Tests, own probes and sleeping on them | 38% | 26% |
| Before the model starts | 4% | 6% |
| Reading files | 5% | 5% |
| Median turns | 54, at about 10 seconds each | 45 |

- GitHub reads are not the cause. The loop that read every capped PR is fixed (1577), and it was inside the 4%.
- Most test minutes are waiting for the machine. `test-review-chain.sh` takes about 119 seconds on GitHub and took 415, 431 and 500 seconds in the review of 1568. `test-propagation-leak-baseline.py` takes 8 to 19 seconds on GitHub and took 605 in the review of 1542. The load was over 100.
- Both of those reviews ended with no verdict. So did the read of 1554: it used its whole 2400 seconds on the PR's own slow tests while `validate` was already green on that commit.
- So no single step is enough. With no tests at all, tonight's median would still be about 10 minutes, because 54 turns take 9. Turns and tests must both fall.
- Codex with tools has a median of 2.6 minutes over 7 days. The slow case is Opus, and it is the second seat in 182 of its 261 reads.

### What changes

The two levers are the first two points: fewer turns, and no test run that GitHub already did on that commit.

1. **The first message holds what the reader goes looking for.** The diff, the whole text of each function the diff touches, the lines that call them, the spec of the ticket with its done number, and the open findings of the round before. Script code cuts these out, so no turn is spent on it. The bar is a median of 20 turns or less, from 54.
2. **No test runs again that GitHub ran on this commit.** Built first and alone, as `road-40b-no-test-twice`.
3. **Code holds that, not the prompt.** 90 seconds for one command and no background commands. Also in `road-40b-no-test-twice`.
4. **Size decides how many read.** Up to 10 changed lines: one reader, low effort. Up to 100: one reader, medium effort. More: the changed files are cut in groups, and up to 4 readers take one group each at the same time, each with the file list of the whole change. One script joins their findings, drops doubles and writes one verdict with the rule that exists today. Fewer readers start when the 1-minute load is over 15, never zero.
5. **Files no reader needs are cut from the diff.** Receipts, ledgers, lock files, recorded logs and generated specs. The prompt names each cut file and its line count. A change made only of cut files goes to the light lane rules, as today. A file that runs, or that a gate reads as its rule, is never cut.
6. **Limits.** 5 minutes for a reader, 12 for the whole review. A reader that prints nothing for 60 seconds while none of its commands runs is ended and started again once. A command that runs is held by its own limit of 90 seconds. The old limit of 2400 seconds goes.
7. **An ended start is not a verdict.** It posts no failure, removes no approval, and costs no round. The record says `ended: limit` or `ended: silent`. Two ended starts on one commit hand the next start to the other tools seat, and `review-redrive.py` starts it. Today two dead starts take a good approval away.
8. **Two seats start together.** When a change needs two seats, that is known from its file list before the first read. Both seats are named up front and start at the same time, and the gate reads both answers at the end. A seat whose model falls back never takes the model named for the other seat. One refusal is a refusal, and the builder gets both lists of findings in one round.
9. **One read for one commit.** A second start on a commit that is being read is refused with the name of the live one, before any model is called. The lock holds the commit, the seat and the process start time, so a reused process number is not taken for a live one. PR 1552 had two starts 40 seconds apart, and both were recorded as round 2.
10. **No read without tools before a read with tools.** When the file list says a seat with tools must read the change, a seat without tools is not started on it. That was 199 reads and 7.7 hours in 7 days.
11. **A finding names its whole class.** Today a reader looks for other places only when the change set out to mend that failure. From now on each new major or blocker has one line `ALSO AT:` with every other place that has the same fault, or `none` and the search that was run. Script code reads that line. A missing one is marked "class not searched" in the record and in the text the builder gets, and it never changes the verdict. `review_minutes.py report` prints the rounds for each change, and the findings of a later round that were already there in the round before. Later rounds read only the new commits, with the earlier findings as their list. After a merge of main they do so once `road-40d-read-after-main` is built. Anthropic wrote that these two rules took its reviews from 2.08 to 1.32 for each change (https://claude.dev/blog/solving-code-review-at-anthropic/). That is its own claim.

### Starting both seats together, measured

It saves less than it looks. For the 199 reads in 7 days that were followed by a read with tools, the second started a median of 2.1 minutes after the first (three in four within 3.5). On 1550 the first read took 4 minutes and the second 35. The gain is one round in place of two when both find something. It is in the spec for that, and points 1 to 6 carry the time.

### Reads without tools, 7 days to 2026-12-23

1185 reads, 102 hours. 792 reads and 34.0 hours (33%) had no tools. 199 of them, 7.7 hours (8% of all review time), approved a change that was then read again with tools, so they settled nothing. `road-08a-tools-fork` ends those reads on code. Point 10 holds the rule for every other path that starts two reads.

### The bar, set on 2026-12-23 before any replay was run

- The set: the 25 merged PRs of this repository in which the re-review ledger holds a fault that was proven on main (32 faults), and 15 it approved with no major. `road-40a-review-minutes` picks them by code, the 15 by the hash of the PR number, and writes the set down before the first replay.
- Both ways read all 40, one time each, on the same model and effort rules, through the replay mode that posts nothing. A second agent marks which known fault each finding matches, without seeing which way it came from.
- Pass: known faults found by the new way are not fewer than by the old way, on the count and on each blocker. False majors on the 15 clean PRs are not more than the old way's. Median 6 minutes or less, and 9 of 10 under 12.
- If it is faster and finds fewer, it does not ship. The points are then turned off one at a time, first 4, then 5, and the one that loses faults is dropped.
- After it ships, `road-28-rereview-no-tools` and `road-23-follow-up-watch` keep counting faults that got through.

One mutant for each decision point, and each must turn a named test red: (1) a major with no `ALSO AT:` line is not marked; (2) a missing line changes the verdict; (3) a changed gate file is cut from the diff; (4) an ended start posts a failure; (5) an ended start costs a round; (6) the second seat waits for the first; (7) both seats run the same model and count as two; (8) a second start on a live commit runs; (9) a dead process with a reused number blocks a start; (10) one of four readers dies and the verdict is approve; (11) a read without tools starts on a change that needs tools; (12) a reader whose command runs is ended as silent.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): from the pinned checkout, `review_minutes.py report --days 7`. It prints reviews, median, the share of each step, ended starts and refused second starts, by seat. Dry run: the same command on the records of the week before, and one review in replay mode.

It waits for 1508, 1607, Kimi with tools, `road-40b-no-test-twice`, `road-40d-read-after-main` and the approval check of 1590. All edit the same script. 1568, 1577 and 1587 have merged.

Linear ticket: ASK-7973. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The replay set and the old way's result are written down before the new way runs, and the new way meets the bar
- [ ] Each new major or blocker names every other place with the same fault, and a missing line is marked and counted
- [ ] The size of the change decides how many readers start, and one script joins their findings in one verdict
- [ ] Files no reader needs are cut from the diff and named, and a gate file is never cut
- [ ] A start that ends at a limit posts no failure, changes no approval and costs no round
- [ ] Two seats that are both needed start together, on two different models, and the gate reads both
- [ ] A second start on a commit that is being read is refused before a model is called

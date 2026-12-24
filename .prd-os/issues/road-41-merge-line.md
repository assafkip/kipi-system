---
id: road-41-merge-line
title: Approved changes land in a line, each tested on the main it lands on
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - .github/workflows/merge-line.yml
  - .github/workflows/validate.yml
  - q-system/.q-system/scripts/merge_line.py
  - q-system/.q-system/scripts/test/test_merge_line.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_merge_line.py.json
  - q-system/.q-system/tests/test_ci_workflows.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_line.py
  - python3 -m pytest -q q-system/.q-system/tests/test_ci_workflows.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-41-merge-line.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_line.py"
gate_lifecycle: regression
deliverables_count: 7
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-54 at=2026-12-24T04:31:30Z -->

# Approved changes land in a line, each tested on the main it lands on

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: over 7 days in the three repositories, 0 changes land on a main they were not tested with, the three known collisions are refused in a replay, and half of the changes that need a second test wait less than 25 minutes for it.

Founder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: "Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us. And the other second one that we have no merge queue. And work those into the plan, ensure they are in the plan so we can build that."

### What was counted

Every red check on main was read, in three repositories: 33 in this one since November 27, 3 in Chief since November 15, 2 in the consulting repository since November 30. That is about 1300 merges.

- **Collisions, two changes that were each green: 3.** Chief 572 with the change before it: a new size limit on the bot files met files that had grown (2 red runs). Consulting 955 with 954, merged 4 minutes apart: a new rule test met a rule text it did not know (2 red runs). Here 1543: its green was 12 merges old, and on the new main one test wrote a file into the checkout while another checked that nothing does. The same commit was run again and failed again.
- None of the three pairs shares a changed file. Each broke in a test that reads a whole tree. So a line that looks only at shared files stops 0 of 3.
- **Not collisions.** Of the 11 red runs in the last 100 here, 1 is a collision, 1 is a machine that stopped in the middle, 1 is a test that passed its 60 second limit, and 8 failed in tests that later changes made steady or that failed in a different place each time. `road-21-hermetic-tests` and ASK-7854 own those. Chief 794 was red because its own check never ran the test that reads the tree.
- One pair here (1111 and 1112) is not settled: a hook test that gives another answer on main than on a pull request.

So collisions are rare, about 1 in 400 merges. The line is therefore small: one script and one workflow, no new job on the Mac, and it does not test again what was already tested.

### What the check already does

GitHub tests a pull request merged with main as main was when the check started. The gap is only from that start to the merge. Since December 16 main had moved in that gap for 177 of 271 merges here (65%), 92 of 333 in Chief (28%) and 25 of 143 in the consulting repository (17%).

### The arithmetic

Real merge times since December 16, played through four shapes. One test is the median check of that repository in that week: 18.4 minutes here, 4.8 and 6.6 in the other two. This check has been split since, and took 10.2 minutes on the evening of December 23.

| Shape | Here: tests, wait median / 90th | Chief | Consulting |
|---|---|---|---|
| One by one, always tested again | 271 tests, 94 / 436 min | 333, 5 / 19 | 143, 7 / 8 |
| One by one, skipped when main did not move | 217, 81 / 423 | 118, 0 / 14 | 25, 0 / 7 |
| Up to 4 together | 129, 20 / 34 | 82, 0 / 9 | 25, 0 / 7 |
| Up to 8 together | 129, 20 / 34 | 81, 0 / 8 | 25, 0 / 7 |

Decided: skip when main did not move, and else up to 8 together. Four is as good on these days. Eight costs nothing more and holds on a day with more merges.

### The line

One script, `merge_line.py`, run by one workflow, `merge-line.yml`. It runs on GitHub and not on the Mac, whose load was over 100. GitHub's own merge queue is not for a personal account, so it is not used, no repository moves, and nothing is bought.

1. **Who is in it.** An open pull request with auto merge on, every other required check green on its newest commit, and no conflict. The order is the time its last check went green.
2. **Main did not move** since that check started: it is cleared at once.
3. **Main moved:** the script merges main and up to 8 waiting changes, in order, on a branch of its own, `merge-line/next`, and starts `validate` on that. Green clears all of them, in that order. A change that conflicts leaves the line.
4. **Red:** the failed parts run once more on the same tree, because most red runs are random. Red again: the group is cut in half and each half is tested. A change that is red alone leaves the line.
5. **Clearing** is the commit status `kipi/merge-line`, written by the workflow. It is a required check that only GitHub Actions can write. A change that was cleared and did not merge before main moved is set back to waiting.
6. **Leaving the line** posts a failure on the change with the test, the main commit and the changes it was tested with. `pr-owner.py` reads failed checks already and is the next actor. A new push puts the change back in.
7. **One at a time.** The workflow has one concurrency group in each repository, so two runs never clear two changes on the same main.
8. **What wakes it:** a finished check, a new status, a push to main, and a clock every 15 minutes for an event that was lost. It keeps no state outside the branch and the statuses, so a run that dies is repaired by the next.
9. **The main check is paid once.** When the tree on main is the very tree the line or the pull request tested, the push check says so and ends. That is the same bytes tested again today, and it is where the 8 random reds came from. It frees more minutes than the line uses, which matters in the two private repositories. The nightly run still tests everything.

The other two repositories call this workflow from here, by its commit. There is one copy of the script.

### Order of the live steps

1. The workflow runs and only reports, with no required check, until it has named at least 10 real changes and what it would have done.
2. `kipi/merge-line` becomes a required check here, then in the consulting repository, then in Chief. The old rules are saved first. Taking the check off again is one command, and it is in the spec's run output.
3. If nothing is cleared for 60 minutes while a change waits, the clock run fails, and a failed workflow on main already reaches a fixer (1560).

The replay is a fixture made from the three collisions: the trees before, the two changes, the test. Names from private repositories stay out, because this one is public.

One mutant for each decision point, and each must turn a named test red: (1) a moved main counts as not moved; (2) the group is cleared before its test ends; (3) one red is taken as final; (4) a red group clears its first half untested; (5) a conflict stops the whole line; (6) an old clear stays after main moves; (7) a change with a missing check gets in; (8) the main check is skipped for another tree; (9) an answer that cannot be read clears a change.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): `gh workflow run merge-line.yml`, then `python3 q-system/.q-system/scripts/merge_line.py report --days 7`. It prints for each repository the changes that landed, tested on the same main or not, groups, red groups, changes that left and their owner, and the wait. Dry run: `merge_line.py report --dry-run`, which reads and writes nothing.

It touches `validate.yml`, and so do 1542 and 1576. The one that lands second takes main in.

Linear ticket: ASK-1873, opened again. It was closed on December 8 only because it was old. Its first plan, a check that fails when the base is old, is dropped: 65% of the changes here would fail it. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A change whose main has not moved is cleared at once, and one whose main moved is tested on the new main first
- [ ] Up to 8 waiting changes are tested together, and a red group is run once more, then cut in half
- [ ] A change that is red alone, or conflicts, leaves the line with the test, the main commit and its owner script named
- [ ] The three known collisions are refused in the replay
- [ ] The push check on main ends at once when its tree is already green
- [ ] The line ran and only reported on 10 real changes before it became a required check
- [ ] The other two repositories call the one copy, and `report` prints all three

---
id: road-41-merge-line
title: Main tests a tree once, and a merge line reports before it may hold anything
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
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-54 at=2026-12-24T04:38:35Z -->

# Main tests a tree once, and a merge line reports before it may hold anything

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: over 7 days, 0 checks on main test a tree that was already green, and one report holds the numbers of both roads for every merge in the three repositories, with the three known collisions named in a replay.

Founder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: "Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us. And the other second one that we have no merge queue. And work those into the plan, ensure they are in the plan so we can build that."

### The trade, said first

**On today's numbers a line that holds changes back is a poor trade.** Two changes that were each green broke main 3 times in about 1300 merges, about 1 in 400. The best line would make the changes here wait a median of 20 minutes. So it is built to report first, where it holds nothing up, and beside it the cheap road is measured: merge at once, and undo or repair a break within minutes. The line gets the power to hold only if it wins on the numbers of the report.

### What was counted

Every red check on main was read, in three repositories: 33 in this one since November 27, 3 in Chief since November 15, 2 in the consulting repository since November 30.

- **Collisions: 3.** Chief 572 with the change before it: a new size limit on the bot files met files that had grown (2 red runs). Consulting 955 with 954, merged 4 minutes apart: a new rule test met a rule text it did not know (2 red runs). Here 1543: its green was 12 merges old, and on the new main one test wrote a file into the checkout while another checked that nothing does. The same commit was run again and failed again.
- None of the three pairs shares a changed file. Each broke in a test that reads a whole tree. So a line that looks only at shared files stops 0 of 3.
- **Random reds are the larger cause: 8 of the last 11 red runs here.** Two of the eight were run again on the same commit and both went green. The other six are judged from the failure text and from later fixes to those tests. The other three are the collision, a machine that stopped in the middle, and a test that passed its 60 second limit. `road-21-hermetic-tests` and ASK-7854 own the random ones.
- Chief 794 was red because its own check never ran the test that reads the tree. One pair here (1111 and 1112) is not settled: a hook test that gives another answer on main than on a pull request.

GitHub tests a pull request merged with main as main was when the check started. The gap is only from that start to the merge. Since December 16 main had moved in that gap for 177 of 271 merges here (65%), 92 of 333 in Chief (28%) and 25 of 143 in the consulting repository (17%).

### Piece 1: the same tree is not tested twice

It saves work at once, and it does not need the line. It is its own pull request and goes first.

- When a merge puts on main the very tree the pull request check tested, the push check on main says which run tested it and ends. The bytes are the same, so a second run can only cost minutes and add a random red.
- The proof is the tree id of the commit that was tested against the tree id on main, and a `validate` that ended green on it. A tree that differs in one byte, an answer that cannot be read, or a green that is older than 7 days: the full check runs, as today.
- `validate` still ends with an answer on every push. The nightly run still tests everything.

### Piece 2: the report

One script, `merge_line.py`, run by one workflow, `merge-line.yml`, on GitHub and not on the Mac, whose load was over 100. It wakes on each push to main. It writes no status, no comment and no branch that a rule reads, so it holds nothing up. The other two repositories call this workflow from here, by its commit, so there is one copy.

For every merge it writes one line in the run's own record:

- **The line.** Had main moved since the check? What would it have waited, with up to 8 changes together? Would it have caught a break: a main that is red on this merge, and red again when the same commit runs once more?
- **The cheap road.** Minutes from the merge to the red, minutes from the red to a green main, how many other changes were checked against the broken main, and whether the merge can be undone without a conflict. The revert is only tried on a copy inside the run. Nothing is pushed.
- A red that goes green when the same commit runs again is random. It counts for neither road, and it goes in a list for ASK-7854 with its link.

`merge_line.py report --days 7` adds it up: breaks, breaks the line would have caught, total minutes waited by the line, total minutes of red main on the cheap road, and changes hit by it.

### Piece 3: only if the line wins

- The line wins when the minutes changes lost to a broken main are more than the minutes the line would have made changes wait, over at least 14 days and at least 300 merges.
- The numbers go to the lead. A required check changes the protection of main, and the builder of this issue does not make that change.
- If the cheap road wins, the script that undoes a break is written under this ticket: it opens the revert as a pull request with the two runs that prove the break, and `pr-owner.py` lands it. If breaks stay as rare as today, the report stays and nothing more is built.

### The shape, if it is ever switched on

Real merge times since December 16, played through four shapes. One test is the median check of that repository in that week: 18.4 minutes here, 4.8 and 6.6 in the other two. This check has been split since, and took 10.2 minutes on the evening of December 23.

| Shape | Here: tests, wait median / 90th | Chief | Consulting |
|---|---|---|---|
| One by one, always tested again | 271 tests, 94 / 436 min | 333, 5 / 19 | 143, 7 / 8 |
| One by one, skipped when main did not move | 217, 81 / 423 | 118, 0 / 14 | 25, 0 / 7 |
| Up to 4 together | 129, 20 / 34 | 82, 0 / 9 | 25, 0 / 7 |
| Up to 8 together | 129, 20 / 34 | 81, 0 / 8 | 25, 0 / 7 |

It would skip a change when main did not move, and else test up to 8 together on a branch of its own. A red group runs once more, because most reds are random, and is then cut in half. A change that is red alone leaves the line and goes to `pr-owner.py`. GitHub's own merge queue is not for a personal account, so it is not used, no repository moves, and nothing is bought.

One mutant for each decision point, and each must turn a named test red: (1) another tree is taken as already tested; (2) a tree whose check was red is skipped; (3) an answer that cannot be read skips the check; (4) a random red counts as a break; (5) a moved main counts as not moved; (6) the report writes a status; (7) the revert is pushed.

The replay is a fixture made from the three collisions: the trees before, the two changes, the test. Names from private repositories stay out, because this repository is public.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): `gh run list --workflow "Skeleton Validation" --branch main` for the pushes that ended at once, then `python3 q-system/.q-system/scripts/merge_line.py report --days 7`. Dry run: `merge_line.py report --days 7 --dry-run`, which reads the past week and writes nothing.

It touches `validate.yml`, and so does 1576. The one that lands second takes main in. 1542 has merged.

Linear ticket: ASK-1873, opened again. It was closed on December 8 only because it was old. Its first plan, a check that fails when the base is old, is dropped: 65% of the changes here would fail it. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The push check on main ends at once when its very tree is already green, and it names the run that tested it
- [ ] Any other tree, and any answer that cannot be read, gets the full check
- [ ] For each merge the report says if the line would have caught a break and what it would have waited
- [ ] For each break the report says the minutes of red main, the changes it hit, and if the merge can be undone cleanly
- [ ] A red that goes green on the same commit is listed as random and counts for neither road
- [ ] The three known collisions are named in the replay
- [ ] The report covers the three repositories from one copy, and it writes nothing that a rule reads

## Dry run

2026-12-24, from this worktree. `--dry-run` read the last seven days and wrote nothing.

DRY RUN exit 0 python3 q-system/.q-system/scripts/merge_line.py report --days 7 --dry-run

```text
merge line report, last 7 days
repos: none
merges: 0
breaks: 0
breaks the line would have caught: 0
minutes waited by the line: 0
minutes of red main on the cheap road: 0
changes hit by a broken main: 0
random reds for ASK-7854: 0
replay of the three known collisions:
  collision-1: a size limit meets files that had grown -> line would have caught it: true
  collision-2: a new rule test meets a rule text it did not know -> line would have caught it: true
  collision-3: a test writes the checkout while another checks it is untouched -> line would have caught it: true
```

# RCA: A list of file names was called a time limit, and main went red

**Date:** 2026-12-24
**Trigger:** main red from 8:42 to 9:07 AM PT, and with it every open pull request
**Surface-fix commit:** bef8b9169 (PR 1698, one row)
**Structural-fix commit:** pending (this pull request, ASK-7914)

## What happened

The test from PR 1676 wants a row with a reason for every time limit in a script that moves work. PR 1600 brought `wait = unlanded(path, hs[0], ref)`, a list of file names. The test asked for a row for it. Main stayed red until PR 1698 added one that says "not a time". PR 1508 needed three rows of the same kind: a sentence and two counts.

## Surface symptom

`checkout-follow.py:wait: a wait with no row in clocks; name its reason and what ends it, or remove it`

## Surface root cause

`clocks_in()` called a name a clock when the name was on a word list and its line held any digit. The `0` of `hs[0]` was that digit. The value itself was never read.

type: code-defect

## Structural root cause

### Root cause #1

The test was widened on purpose, so that a limit without a unit in its name is still found. Its cases were all limits. No case said what must stay quiet, so the false hits did not show.

type: missing-test

### Root cause #2

The false hits were visible on the day it landed: 35 rows existed for names that hold no time. Each was given a row that says so. A row was the cheap answer each time, and the finder stayed as it was.

type: process

## Verification

- Old and new finder over all scripts on main: 264 names before, 229 after, 35 dropped, none new. All 35 were read one by one, their value and their use: texts, lists, counts, git hashes and zero start values. All 35 rows said `holds: false`.
- 27 real lines from open or just merged pull requests: all 12 limits, from eight of them, still need a row. Of the 15 others, 11 need none now, among them those of PR 1600 and PR 1508. Four still do (PRs 1649, 1548 twice, 1452), because they compute with a number or with the clock.
- Review round 1 found that the first version also dropped three real durations: `secs="$1"` in two watchdogs and `INTERVAL`. A name that says a duration now stays a clock when its value cannot be read. Python inside a shell script is read as python.
- Ran the live check over the tree with the shorter table, got `problems: []`. The whole test file, 37 tests, runs in the checks of this pull request.
- 23 deliberate breaks, one per decision in the new code, run in memory: each turned a new test red.

## Contributing factors

- PR 1600 had its checks before PR 1676 was on main. Each was green alone.

## Fixes shipped

- Surface fix: one row (PR 1698).
- Structural fix: the value decides. A number, a timedelta or an expression that uses the clock is a time. A list of texts, a text, a count, an index or a zero is not. What cannot be read stays a clock. The 35 rows are deleted.

## Action items

- [x] Read the value, not only the name. Owner: Sana. Type: code
- [x] Keep both kinds of real lines as cases: limits that need a row, and values that do not. Owner: Sana. Type: test
- [x] Delete the 35 rows that only said "not a time". Owner: Sana. Type: code

## Lessons

- A finder needs cases for what must stay quiet, not only for what it must catch.
- Rows that say "this is not one" are a count of the finder's own mistakes.

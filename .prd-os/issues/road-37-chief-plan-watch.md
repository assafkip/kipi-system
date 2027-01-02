---
id: road-37-chief-plan-watch
title: One job in Chief asks every hour whether each point of its plan works on his phone
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - scripts/plan_watch.py
  - tests/test_plan_watch.py
  - build/plan-watch.json
  - launchd/planwatch.plist
  - launchd/install.sh
  - tools/duet_point1_measure.py
  - tests/test_duet_point1_measure.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q tests/test_plan_watch.py
  - python3 -m pytest -q tests/test_duet_point1_measure.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-37-chief-plan-watch.md
required_reviews: []
bypass_check: "python3 -m pytest -q tests/test_plan_watch.py"
gate_lifecycle: regression
new_files:
  - scripts/plan_watch.py
  - tests/test_plan_watch.py
  - build/plan-watch.json
  - launchd/planwatch.plist
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-45 at=2026-12-23T11:58:48Z -->

# One job in Chief asks every hour whether each point of its plan works on his phone

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: every point of Chief's plan has a row with a probe, or the words NOT PROBED and a reason, and a replay of the messages of 2026-11-15 to 2026-12-19 is red for at least the three bots that gave him no real answer in those weeks.

It is built in the Chief repository.

Founder, 2026-12-20 8:12 PM Pacific, asked three times, verbatim: "To have a script that tests everything that your chief is supposed to be doing within its plan". And at 8:02 PM, asked twice: "it should respond in the same way that Claude Duet responds".

### What happened

Both asks ended in a document. The study of 2026-12-21 described this script and left it as an unchecked action. Its count was 128 points in the plan, 16 of them proven live. The measure for the Duet replies exists, `tools/duet_point1_measure.py`. It ran once, on 2026-12-21, and the scorecard's test reads the numbers saved that day. So it cannot see a new reply.

### What changes

- `build/plan-watch.json` has one row for each point of the plan: the point, the bot, and the probe. The points are the 128 in Chief's `canonical/grokbot/plan-vs-built-2026-12-20.md`. A test compares the two lists, so a point with no row fails CI. When that file is not on main, the lane commits the list first, with no private text in it.
- A probe reads what reached him: the log of sent messages and the job receipts. A unit test is not a probe. It prints PASS, FAIL or COULD NOT READ, with the time of the message it used.
- The Duet contract is six more rows, on the last 24 hours. The first calls the measure that exists. The limits are the ones in the scorecard of 2026-12-21, read from that file. A point that no log can show says NOT PROBED.
- One more row for each bot: did he get a real answer today to each message he sent.
- It prints no message text, because the output can go in a ticket. It never sends to his chat.
- A row that turns red goes to the fleet alert path once, with its bot and point. A row that stays red adds nothing. A row with no evidence says NOT PROVEN, and is counted apart from FAIL.

One mutant for each decision point, and each must turn a named test red: (1) a point with no row passes; (2) a probe reads a saved result; (3) an unreadable log is a pass; (4) an answer that only says it failed counts as an answer; (5) the same red row alerts twice; (6) message text is printed.

The first required check is a new test file. Commit it red before the code. The tests use recorded rows with the text replaced.

RUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.chief.planwatch`, then read its output: the count of points, PASS, FAIL, NOT PROVEN and NOT PROBED. Dry run: the script with `--dry-run` on a copy of the logs.

Linear ticket: ASK-7547. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every point of the plan has a row, and a test fails when one is missing
- [ ] A probe reads what reached his phone, never a saved result
- [ ] The six points of the Duet contract are measured on the last 24 hours, every day
- [ ] A row that turns red alerts once, with the bot and the point
- [ ] No message text is printed or sent

---
id: ASK-3829-ladder-no-pr
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py
  - q-system/.q-system/hold-label-consumers.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py
required_reviews: []
work_order: stated
new_files: []
run_step: "cap-ladder's report holds no row without a PR that says it used its tries at this head"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T11:30:50Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A capped ticket with no pull request gets its next rung also after GitHub failed once. A try limit of the ladder counts per head, and a new head opens it again. Without a pull request there is no head, so rungs 1 to 3 shared one key with 3 tries: one HTTP 502 on the way left rung 3 refused for ever, with the same sentence each run (measured on origin/main 3c4070fa9 with the real script). 1. When rungs 1 to 3 have used their tries and there is no pull request, the ladder asks GitHub first, before a model is paid: does it open a PR, or answer that the branch is not there, the rung is taken; does it fail again, the cap stays and the next run asks. 2. An unusable decision, or none, is asked again after 20 hours when there is no pull request. 3. A step 0 label and a saved CLOSE that did not land are tried again each run, they pay no model. 4. With a pull request every limit stays as it is. Searched on origin/main: used their tries, tries_left, no PR, open_from_branch, empty head; found: cap_states.py counts per head, open_from_branch reads a 404 as no branch and goes on, rungs 1 to 4 requeue without a PR; missing: a way on after a fault when no head can move. Not the cause: a branch that never reached GitHub, the 75 stuck runs of the rehearsal came from a stand-in that did not answer 404.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A capped ticket with no pull request gets its next rung also after GitHub failed once. A try limit of the ladder counts per head, and a new head opens it again. Without a pull request there is no head, so rungs 1 to 3 shared one key with 3 tries: one HTTP 502 on the way left rung 3 refused for ever, with the same sentence each run (measured on origin/main 3c4070fa9 with the real script). 1. When rungs 1 to 3 have used their tries and there is no pull request, the ladder asks GitHub first, before a model is paid: does it open a PR, or answer that the branch is not there, the rung is taken; does it fail again, the cap stays and the next run asks. 2. An unusable decision, or none, is asked again after 20 hours when there is no pull request. 3. A step 0 label and a saved CLOSE that did not land are tried again each run, they pay no model. 4. With a pull request every limit stays as it is. Searched on origin/main: used their tries, tries_left, no PR, open_from_branch, empty head; found: cap_states.py counts per head, open_from_branch reads a 404 as no branch and goes on, rungs 1 to 4 requeue without a PR; missing: a way on after a fault when no head can move. Not the cause: a branch that never reached GitHub, the 75 stuck runs of the rehearsal came from a stand-in that did not answer 404.
Readers: cap-ladder.py, its next run
Writers: cap-ladder.py stays the one writer of its state.json
Callers: launchd com.kipi.cap-ladder, every 2 hours
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The limit of rungs 1 to 3 holds without a pull request again; the case with one HTTP 502 has to stop before rung 3.
Live check: cap-ladder's report holds no row without a PR that says it used its tries at this head

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T11:33:41Z
Reason: Reading on showed no hold between runs: GitHub is asked before a model is paid, and a decision after 20 hours

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- disallowed_files: []
- run_step: cap-ladder's report holds no row without a PR that says it used its tries at this head

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- disallowed_files: []
- run_step: cap-ladder's report holds no row without a PR that says it used its tries at this head

### 2026-12-30T12:08:12Z
Reason: The 20 hours need a row in the table of clocks, hold-label-consumers.json (test_hold_label_consumers.py was red on GitHub)

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- disallowed_files: []
- run_step: cap-ladder's report holds no row without a PR that says it used its tries at this head

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'q-system/.q-system/hold-label-consumers.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- disallowed_files: []
- run_step: cap-ladder's report holds no row without a PR that says it used its tries at this head

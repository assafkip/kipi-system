---
id: ASK-3829-code-step0
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/code_ask.py
  - q-system/.q-system/scripts/ticket_step0.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test_code_ask.py
  - q-system/.q-system/scripts/test/test-worker-step0.sh
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/terminal-states.json
disallowed_files: []
required_checks:
  - python3 q-system/.q-system/scripts/test/test_code_ask.py
  - python3 q-system/.q-system/scripts/test/test_ticket_step0.py
  - bash q-system/.q-system/scripts/test/test-worker-step0.sh
  - python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py
  - bash q-system/.q-system/scripts/test/test-converge.sh
required_reviews: []
work_order: stated
run_step: "after the merge, step 0 of the live copy is asked about two real tickets from the queue, dry, and nothing is labelled"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On the live copy at 0b79b4be1 step 0 cannot ask which code already does the ticket: `ticket_step0.py --issue ASK-7447 --ask <repo>` ended with 'unrecognized arguments: --ask' on 2026-12-30, so the worker still builds a thing that exists under another name. code_ask.py is live, nothing in the worker calls it."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T00:54:19Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Before the worker builds a ticket, the script ticket_step0.py asks code_ask.py which existing code already does it, proven by the test test_code_ask.py. Code that does it gives today's label and comment, never a cancel. A part is a hint in the builder's prompt and stops nothing. No answer is said aloud as not checked and the ticket goes on. A dry pick asks no model. This is part 3 of 3. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Before the worker builds a ticket, the script ticket_step0.py asks code_ask.py which existing code already does it, proven by the test test_code_ask.py. Code that does it gives today's label and comment, never a cancel. A part is a hint in the builder's prompt and stops nothing. No answer is said aloud as not checked and the ticket goes on. A dry pick asks no model. This is part 3 of 3. Builder: Kimi through fleet-run.sh.
Readers: searched CAPABILITY-MAP, improve_ground.py, closed box, then already built, code_ask, by what it does; found capability-map-gen.py (lists scripts, not functions), improve_ground.py (compares words with lessons and a short list of named files), ticket_step0.py (the one should-exist decision), bedrock_review.py and fleet-run.sh (the door to Kimi, for builds and reviews of a change only); missing: a question by meaning, answered with file and line
Writers: ticket_step0.py label_stop stays the one writer of the label and the comment; code_ask.py stays the one writer of the saved answers
Callers: linear-worker.sh on an apply run; cap-ladder.py through ticket_step0.gate and sweep, with the saved answer
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the stop on the saved answer, a branch of check in ticket_step0.py proven by the script test_code_ask.py, is taken out: the ticket is built again and the sweep takes the label off
Live check: after the merge, step 0 of the live copy is asked about two real tickets from the queue, dry, and nothing is labelled

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T01:09:00Z
Reason: Review round 1 found that test_cap_ladder.py copies step 0 without the two scripts it now imports; the fixture gets them and its test is a required check

Before:
- allowed_files: ['q-system/.q-system/scripts/code_ask.py', 'q-system/.q-system/scripts/ticket_step0.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test_code_ask.py', 'q-system/.q-system/scripts/test/test-worker-step0.sh']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_ask.py', 'python3 q-system/.q-system/scripts/test/test_ticket_step0.py', 'bash q-system/.q-system/scripts/test/test-worker-step0.sh']
- disallowed_files: []
- run_step: after the merge, step 0 of the live copy is asked about two real tickets from the queue, dry, and nothing is labelled

After:
- allowed_files: ['q-system/.q-system/scripts/code_ask.py', 'q-system/.q-system/scripts/ticket_step0.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test_code_ask.py', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test_cap_ladder.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_ask.py', 'python3 q-system/.q-system/scripts/test/test_ticket_step0.py', 'bash q-system/.q-system/scripts/test/test-worker-step0.sh', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- disallowed_files: []
- run_step: after the merge, step 0 of the live copy is asked about two real tickets from the queue, dry, and nothing is labelled

### 2026-12-31T01:13:27Z
Reason: Review round 1, second reader: converge.sh charged and paged a correct step 0 stop; converge.sh, its test and the list of end states join the scope

Before:
- allowed_files: ['q-system/.q-system/scripts/code_ask.py', 'q-system/.q-system/scripts/ticket_step0.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test_code_ask.py', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test_cap_ladder.py']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_ask.py', 'python3 q-system/.q-system/scripts/test/test_ticket_step0.py', 'bash q-system/.q-system/scripts/test/test-worker-step0.sh', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py']
- disallowed_files: []
- run_step: after the merge, step 0 of the live copy is asked about two real tickets from the queue, dry, and nothing is labelled

After:
- allowed_files: ['q-system/.q-system/scripts/code_ask.py', 'q-system/.q-system/scripts/ticket_step0.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test_code_ask.py', 'q-system/.q-system/scripts/test/test-worker-step0.sh', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/terminal-states.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_code_ask.py', 'python3 q-system/.q-system/scripts/test/test_ticket_step0.py', 'bash q-system/.q-system/scripts/test/test-worker-step0.sh', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'bash q-system/.q-system/scripts/test/test-converge.sh']
- disallowed_files: []
- run_step: after the merge, step 0 of the live copy is asked about two real tickets from the queue, dry, and nothing is labelled

---
id: ASK-3829-early-read
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/model_route.py
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/tests/test_ticket_route.py
  - q-system/.q-system/scripts/test/test-severity-floor.sh
  - q-system/.q-system/scripts/test/test-pr-review-scratch.sh
  - q-system/.q-system/scripts/test/test-review-late-verdict.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-chain.sh K
  - bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh
  - python3 -m pytest q-system/.q-system/tests/test_ticket_route.py -q -k review_door
required_reviews: []
work_order: stated
run_step: "after the merge, the next real first review shows the early read's line in its log and has one verdict, one round"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "Later paid rounds found faults Kimi names in its first read: in five saved changes 8 of the 9 known ones, and at least four that cost a later round. Case K is red on main."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T01:57:41Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Before the first full review of code, Kimi reads the change if it did not build it, and the reader gets what Kimi found as claims to check. It posts no status, costs no round and gives no verdict; when it cannot run, the review goes on. Proven by the script test case K of test-review-chain.sh. Step K3. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Before the first full review of code, Kimi reads the change if it did not build it, and the reader gets what Kimi found as claims to check. It posts no status, costs no round and gives no verdict; when it cannot run, the review goes on. Proven by the script test case K of test-review-chain.sh. Step K3. Builder: Kimi through fleet-run.sh.
Readers: searched early, pre-read, first look, second seat, then review chain, then code_ask.py by what it does; found review_door in model_route.py (Kimi reads code only with another builder on record), the chain in pr-review-agent.sh (Kimi is a link after both Codex logins), the author's list (claims for the reader, later rounds only); missing: a read before the paid one
Writers: the review's own prompt and one line of its log; no verdict record, no round, no status
Callers: linear-worker.sh, converge.sh and a session start pr-review-agent.sh as before; no new argument for them
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the function of pr-review-agent.sh that hands Kimi's findings to the reader, proven by the script test test-review-chain.sh K, is taken out: the reader never hears of the fault
Live check: after the merge, the next real first review shows the early read's line in its log and has one verdict, one round

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-31T02:50:06Z
Reason: the repair of PR 1970: the door's own test joins the order, because a check has to run model_route.py itself

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-review-chain.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-chain.sh K']
- disallowed_files: []
- run_step: after the merge, the next real first review shows the early read's line in its log and has one verdict, one round

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/tests/test_ticket_route.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-chain.sh K', 'python3 -m pytest q-system/.q-system/tests/test_ticket_route.py -q -k review_door']
- disallowed_files: []
- run_step: after the merge, the next real first review shows the early read's line in its log and has one verdict, one round

### 2026-12-31T03:21:22Z
Reason: reopened from f801a258280e: GitHub shard 1 is red at the approved commit: the cap of the review was set a second time; the paid read gets a number of its own

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/scripts/test/test-severity-floor.sh', 'q-system/.q-system/scripts/test/test-pr-review-scratch.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-chain.sh K', 'bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh', 'python3 -m pytest q-system/.q-system/tests/test_ticket_route.py -q -k review_door']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/scripts/test/test-severity-floor.sh', 'q-system/.q-system/scripts/test/test-pr-review-scratch.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-chain.sh K', 'bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh', 'python3 -m pytest q-system/.q-system/tests/test_ticket_route.py -q -k review_door']
- disallowed_files: []

### 2026-12-31T03:21:22Z
Reason: three tests that lift the renamed limit out of the script, and the cap test as a check

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/scripts/test/test-severity-floor.sh', 'q-system/.q-system/scripts/test/test-pr-review-scratch.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-chain.sh K', 'bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh', 'python3 -m pytest q-system/.q-system/tests/test_ticket_route.py -q -k review_door']
- disallowed_files: []
- run_step: after the merge, the next real first review shows the early read's line in its log and has one verdict, one round

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/fleet-run.sh', 'q-system/.q-system/scripts/model_route.py', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/tests/test_ticket_route.py', 'q-system/.q-system/scripts/test/test-severity-floor.sh', 'q-system/.q-system/scripts/test/test-pr-review-scratch.sh', 'q-system/.q-system/scripts/test/test-review-late-verdict.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-chain.sh K', 'bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh', 'python3 -m pytest q-system/.q-system/tests/test_ticket_route.py -q -k review_door']
- disallowed_files: []
- run_step: after the merge, the next real first review shows the early read's line in its log and has one verdict, one round

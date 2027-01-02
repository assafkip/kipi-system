# RCA: critical stall queries omit a closing brace

**Date:** 2026-12-24
**Trigger:** ASK-7845 rework consumer check on PR #1609.
**Surface-fix commit:** pending worker commit
**Structural-fix commit:** pending worker commit

## What happened

The branch already excluded duplicate tickets from the stalled population and both
board queries. Its generated state filter omitted a closing brace, leaving both
queries malformed. This was found locally; no live Linear call was made.

## Surface symptom

`Q` contained 20 opening braces and 19 closing braces. `Q_TAIL` contained 12 and
11 respectively. The new delimiter regression returned `2 failed, 11 passed`.

## Surface root cause

The shared `_STATE_FILTER` closed the `type` object but not the `state` object.
The next closing brace therefore closed `state` instead of the enclosing filter.

## Structural root cause

### Root cause #1
type: missing-test

Query tests checked for the closed state names without checking their enclosing
syntax. Transport fixtures accepted query text without parsing it, so the prior
82-test run passed despite malformed queries.

## Verification

Command: `python3 -m pytest -q q-system/.q-system/tests/test_critical_stall_stalled_state.py`

Before the fix: `2 failed, 11 passed in 0.09s`.

After the fix, the five related suites were run together:
`test_critical_stall_stalled_state.py`, `test_critical_stall_open_alert_state.py`,
`test_critical_stall_alarm.py`, `test_critical_stall_alarm_comment_paging.py`, and
`test_stall_check.py`, all under `q-system/.q-system/tests`.
Result: `84 passed in 15.34s`.

A scratch-copy mutation removed exactly the repaired brace after a green baseline.
The anchor matched once and the file digest changed. Results: baseline `13 passed`,
mutant `2 failed, 11 passed`, restored `13 passed`. Bytecode writes were disabled
and the cache prefix was isolated outside the source tree.

## Contributing factors

The same fragment feeds both queries, so the missing brace broke both reads.
Keyword presence tests cannot establish correct delimiter nesting.

## Fixes shipped

- Surface fix: close the shared state object. Pending worker commit.
- Structural fix: test delimiter nesting for both generated queries, ignoring
  quoted strings. Pending worker commit. This is a focused regression, not a
  full GraphQL parser.

## Action items

- [x] Repair the shared filter. owner: sana. type: code
- [x] Observe the new regression red, then green, and kill the brace mutant.
  owner: sana. type: test

## Lessons

- Inspect the assembled query consumed by the transport, not only its state names.

## Review response for the worker

Major 1: fixed in `critical-stall-alarm.py:60-78` and `:150` by the existing
closed-state filters; this pass repairs their malformed shared query fragment.
Covered by `test_critical_stall_stalled_state.py`, including both query shapes,
closed and open populations, report output, and no alert/escalation/fleet calls
for duplicate tickets. Evidence: 84 related tests pass; missing-brace mutant
produces 2 failures; removing duplicate from the closed set produces 5 failures.

This deliberately makes closed duplicate tickets quieter: they leave the stalled
population before filing, escalation, and fleet handoff. Open stalled tickets
remain covered by the existing positive tests. The existing main path prunes
records outside that population and reports no idle tickets when it is empty.

PR #1609 remains open. No merge or live validation was performed. Runner rules
prohibit Linear calls and git staging/commits in this session; the worker must
post the single issue reply and commit/push these edits to the existing branch.

---
id: ASK-3829-wait-refusal
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-progress-watch-guard.py
  - q-system/.q-system/scripts/test_pr_progress_watch.py
disallowed_files: []
required_checks:
  - python3 -m pytest q-system/.q-system/scripts/test_pr_progress_watch.py -q
required_reviews: []
work_order: stated
run_step: "after the merge, one real session types a long sleep, is refused by the live hook, and reads the name of the script that waits instead"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
still_open: "On main a model may run sleep 600: 13 of the 27 rows of the new table fail there. In three days of real sessions 169 commands waited longer than 240 seconds, one agent did it round after round."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T01:45:16Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

No model waits over four minutes. pr-progress-watch-guard.py, the hook that already refuses a hand-made PR loop, also refuses a sleep or wait loop over 240 seconds in a model's command, and the refusal names the script that waits instead: wait-guard.sh. 120 seconds pass, quoted text passes. Proven by the test test_pr_progress_watch.py. Step S7. Builder: Kimi through fleet-run.sh.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: No model waits over four minutes. pr-progress-watch-guard.py, the hook that already refuses a hand-made PR loop, also refuses a sleep or wait loop over 240 seconds in a model's command, and the refusal names the script that waits instead: wait-guard.sh. 120 seconds pass, quoted text passes. Proven by the test test_pr_progress_watch.py. Step S7. Builder: Kimi through fleet-run.sh.
Readers: searched sleep, wait, 240, loop, bg_wait, then code_ask.py by what it does; found pr-progress-watch-guard.py (refuses PR loops only, already wired in both settings files), bg_wait_lint.py (refuses background loops without an end, outside the repo), wait-guard.sh (the door that waits); missing: a limit on every other wait
Writers: none: the hook reads one command and answers
Callers: .claude/settings.json and settings-template.json run it before every Bash call, from the pinned copy; no new hook line
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the limit of 240 seconds, a function of pr-progress-watch-guard.py proven by the script test_pr_progress_watch.py, is taken out: sleep 600 passes
Live check: after the merge, one real session types a long sleep, is refused by the live hook, and reads the name of the script that waits instead

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

---
id: ASK-3829-stale-answers
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/prepush-approved-head.py
  - plugins/kipi-dsse/scripts/issue_findings.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/same_fault.py
  - plugins/kipi-dsse/scripts/prd_road.py
  - q-system/.q-system/tests/test_prepush_approved_head.py
  - q-system/.q-system/tests/test_worker_answers_findings.py
  - plugins/kipi-dsse/scripts/test_same_fault.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_same_fault.py
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py -k takes_the_answers
  - python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py -k new_checkout
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worker_answers_findings.py -k conflict_after_the_close
required_reviews: []
work_order: stated
new_files: []
run_step: "the answers of PR 1944, commit 12135ef05, refused on 2026-12-30, are pushed through the hook"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T13:12:02Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A repair renews the answers it made old, in one step that every road to a push passes. Measured on a copy of main 3c4070fa9 with the real push check and the real seal, round 1 refused and answered, round 2 good: after a conflict, or a red required check on a closed order, the change was read, seal refused its answers, the worker renewed them and the push check refused that push, up to 10 builds and no merge. 1. The worker asks for the missing answers in every round on an open PR, also a conflict round, after the solved conflict is a commit. 2. The push check asks the same at each push, whatever the head was told, and lets a push of answers alone through when the answers read there are out of date. 3. The order that follows a closed one takes its findings and answers over; not those of an order on main. 4. An answered place that only moved, with the three lines around it, needs no new answer. Searched on origin/main: unready, set-disposition, take_answers, answers.json, again-, ROAD_REPAIR, for the file as it is now; found: road_answers in linear-worker.sh owns the question and skips conflict rounds, unanswered() in prepush-approved-head.py asks only on a refused head, same_fault.py binds an answer to the whole file, _next_order in prd_road.py starts the next order with nothing. Missing: the question on the other roads, and the take-over.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A repair renews the answers it made old, in one step that every road to a push passes. Measured on a copy of main 3c4070fa9 with the real push check and the real seal, round 1 refused and answered, round 2 good: after a conflict, or a red required check on a closed order, the change was read, seal refused its answers, the worker renewed them and the push check refused that push, up to 10 builds and no merge. 1. The worker asks for the missing answers in every round on an open PR, also a conflict round, after the solved conflict is a commit. 2. The push check asks the same at each push, whatever the head was told, and lets a push of answers alone through when the answers read there are out of date. 3. The order that follows a closed one takes its findings and answers over; not those of an order on main. 4. An answered place that only moved, with the three lines around it, needs no new answer. Searched on origin/main: unready, set-disposition, take_answers, answers.json, again-, ROAD_REPAIR, for the file as it is now; found: road_answers in linear-worker.sh owns the question and skips conflict rounds, unanswered() in prepush-approved-head.py asks only on a refused head, same_fault.py binds an answer to the whole file, _next_order in prd_road.py starts the next order with nothing. Missing: the question on the other roads, and the take-over.
Readers: prepush-approved-head.py at each push of a tree that holds a work order, prd_road.py seal through take_answers
Writers: issue_findings.py, the one writer of the ledger and of the answers file
Callers: linear-worker.sh road_answers, lefthook.yml pre-push, prd_road.py open
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: The worker leaves conflict rounds out of the question again; the change with a solved conflict has to stay open in the test.
Live check: the answers of PR 1944, commit 12135ef05, refused on 2026-12-30, are pushed through the hook

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T13:50:21Z
Reason: Round 1: the import of a review must know the rows taken over from the branch (issue_runner.py), and the commit hook bumps the plugin version

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'q-system/.q-system/tests/test_prepush_approved_head.py', 'q-system/.q-system/tests/test_worker_answers_findings.py', 'plugins/kipi-dsse/scripts/test_same_fault.py', 'plugins/kipi-dsse/scripts/test_prd_road.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_same_fault.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py', 'python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py -k takes_the_answers', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worker_answers_findings.py -k conflict_after_the_close']
- disallowed_files: []
- run_step: the answers of PR 1944, commit 12135ef05, refused on 2026-12-30, are pushed through the hook

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/prepush-approved-head.py', 'plugins/kipi-dsse/scripts/issue_findings.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/scripts/same_fault.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'q-system/.q-system/tests/test_prepush_approved_head.py', 'q-system/.q-system/tests/test_worker_answers_findings.py', 'plugins/kipi-dsse/scripts/test_same_fault.py', 'plugins/kipi-dsse/scripts/test_prd_road.py']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_same_fault.py', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_prepush_approved_head.py', 'python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py -k takes_the_answers', 'python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_prd_road.py -k new_checkout', 'python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_worker_answers_findings.py -k conflict_after_the_close']
- disallowed_files: []
- run_step: the answers of PR 1944, commit 12135ef05, refused on 2026-12-30, are pushed through the hook

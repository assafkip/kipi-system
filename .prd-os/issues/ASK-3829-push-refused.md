---
id: ASK-3829-push-refused
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/no-pr-reason-lib.sh
  - q-system/.q-system/scripts/test/test-no-pr-reason.sh
  - q-system/.q-system/tests/test_worker_last_verdict.py
  - q-system/.q-system/tests/fixtures/one_pr_gh.py
  - q-system/.q-system/tests/fixtures/road_world.py
  - q-system/.q-system/tests/test_worker_push_refused.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_refused.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_worker_push_refused.py q-system/.q-system/tests/test_worker_last_verdict.py
  - bash q-system/.q-system/scripts/test/test-no-pr-reason.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/tests/test_worker_push_refused.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_refused.py.json
run_step: "after the merge, the rehearsal cases workflow and bad_csv on a copy with the real hooks merge"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T10:32:21Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

When a pre-push hook refuses the worker's push, the builder gets the hook's words as its next job in the same run, once. A change that is too big is cut, also when its PR is open. A refusal no builder can change starts no build. When the push stays refused, the attempt is charged with the name of the check and a taker, never with 'no output'. A network fault starts no build. Builder: Kimi through fleet-run.sh, then Ergo.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: When a pre-push hook refuses the worker's push, the builder gets the hook's words as its next job in the same run, once. A change that is too big is cut, also when its PR is open. A refusal no builder can change starts no build. When the push stays refused, the attempt is charged with the name of the check and a taker, never with 'no output'. A network fault starts no build. Builder: Kimi through fleet-run.sh, then Ergo.
Readers: searched git push, push refused and pre-push, then rework pass, commit refused and could not push; found the commit's rework pass inside the Bedrock seat with refusal_rework_note and commit_refused_why in no-pr-reason-lib.sh, the push at step 5 of linear-worker.sh that writes a WARN only, the push of the closed order in road_seal_push, the push of a cut in cut_too_big, the two pushes of pr-owner.py that keep the error, the receipt pushes of converge.sh that name their hand step; cap-ladder.py pushes nothing; missing: nobody reads what a pre-push hook says while a builder can still answer
Writers: linear-worker.sh is the one writer of the attempts reason, through bump_attempt
Callers: converge.sh, started by kipi-dispatch.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the hooks are not asked before the run is over: the builder is built once and never hears the refusal
Live check: after the merge, the rehearsal cases workflow and bad_csv on a copy with the real hooks merge

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T12:01:06Z
Reason: the new test file runs over 60 seconds, so its time limit is declared

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/no-pr-reason-lib.sh', 'q-system/.q-system/scripts/test/test-no-pr-reason.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_worker_push_refused.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_push_refused.py q-system/.q-system/tests/test_worker_last_verdict.py', 'bash q-system/.q-system/scripts/test/test-no-pr-reason.sh']
- disallowed_files: []
- run_step: after the merge, the rehearsal cases workflow and bad_csv on a copy with the real hooks merge

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/no-pr-reason-lib.sh', 'q-system/.q-system/scripts/test/test-no-pr-reason.sh', 'q-system/.q-system/tests/test_worker_last_verdict.py', 'q-system/.q-system/tests/fixtures/one_pr_gh.py', 'q-system/.q-system/tests/fixtures/road_world.py', 'q-system/.q-system/tests/test_worker_push_refused.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worker_push_refused.py.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_worker_push_refused.py q-system/.q-system/tests/test_worker_last_verdict.py', 'bash q-system/.q-system/scripts/test/test-no-pr-reason.sh']
- disallowed_files: []
- run_step: after the merge, the rehearsal cases workflow and bad_csv on a copy with the real hooks merge

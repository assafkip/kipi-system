---
id: road-03-prdos-takes-tickets
title: PRD OS accepts real worker tickets and closes them before the merge
status: closed
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/prd-os/scripts/prd_split.py
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/check_budget.py
  - plugins/prd-os/templates/issue.md
  - plugins/prd-os/tests/test_prd_split_from_linear.py
  - plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - plugins/kipi-dsse/scripts/test_check_budget.py
  - plugins/kipi-dsse/scripts/test_import_review.py
  - plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json
  - plugins/kipi-dsse/scripts/road_walk.py
  - plugins/kipi-dsse/scripts/test_run_receipt.py
  - plugins/kipi-dsse/scripts/test_size_class_depth.py
  - plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py
  - plugins/kipi-dsse/scripts/test_road_walk.py
  - q-system/.q-system/scripts/receipts-ledger-check.py
  - q-system/.q-system/scripts/test/test-receipts-ledger-check.sh
  - q-system/.q-system/problem-classes.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_worker_ticket_road.py.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_run_receipt.py.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_road_walk.py.json
  - plugins/kipi-dsse/commands/issue-verify.md
  - plugins/kipi-dsse/commands/issue-closeout.md
  - plugins/kipi-dsse/commands/issue-start.md
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/prd-os/.claude-plugin/plugin.json
new_files:
  - plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json
  - plugins/kipi-dsse/scripts/road_walk.py
  - plugins/kipi-dsse/scripts/test_run_receipt.py
  - plugins/kipi-dsse/scripts/test_road_walk.py
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_worker_ticket_road.py.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_run_receipt.py.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_road_walk.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_walk.py
  - bash q-system/.q-system/scripts/test/test-receipts-ledger-check.sh
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py"
gate_lifecycle: regression
run_step: "python3 plugins/kipi-dsse/scripts/road_walk.py --repo assafkip/kipi-system --pr 1299 --ticket ASK-7394"
deliverables_count: 10
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-5 at=2026-12-23T00:34:18Z -->

# PRD OS accepts real worker tickets and closes them before the merge

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: At least 90 of the 96 recorded worker tickets are accepted (10 today), and each of the rest is refused with the name of the missing field.

RUN step (the deployed path, output kept): From the pinned checkout, run `prd_split.py --from-linear` on one merged kipi-system ticket, then load, approve, verify, import-review and close it in a scratch worktree. Keep the printed output and the receipt path.

Linear ticket: ASK-3829. Size: large.

The 96 tickets are saved as a fixture with ids, file lines and check lines only. No client name goes in it, because this repository is public.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## RUN receipt

Run through `issue_runner.py run-step --pr 1511` on 2026-12-23 at 2:24 AM PT, exit 0, in the
dispatch job's own checkout after that job moved it to the merge commit `f43a846b7`. Output
sha256 `6df60c453cebe0483ce3fa901faf67f495cc818d7f8a57e2cee53057fb6d303a`. The output, home
folder shortened:

```text
tools f43a846b715c at ~/.local/state/kipi/jobs/com.kipi.dispatch/kipi-system
code  a7ec7558ca18 from 57ce3a91323d (assafkip/kipi-system#1299, merged as 7f6a9b8c1f2d)

[split] exit 0 in 0s
{
  "prd_id": "linear:ASK-7394",
  "created": [
    ".prd-os/issues/ASK-7394.md"
  ]
}

[load] exit 0 in 0s
{
  "loaded": "ASK-7394",
  "spec_path": ".prd-os/issues/ASK-7394.md",
  "title": "Pacer pause stops only Claude-billed jobs; Bedrock builds and Kimi reviews still dispatch",
  "priority": "p1",
  "allowed_files": [
    "kipi-dispatch.sh",
    "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-dispatch-pacer-route.sh.json",
    "q-system/.q-system/scripts/repo-preflight.sh",
    "q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh"
  ],
  "required_checks": [
    "bash q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh"
  ],
  "required_reviews": [],
  "session_hooks": "not gated: the scope hook and the Stop gate do not read --state-dir; close still refuses a changed path outside allowed_files"
}

[approve] exit 0 in 0s
{"approved": "ASK-7394", "status": "in-progress"}

[break] exit 0
{"mutant": "without-the-change", "recorded": "~/.local/state/kipi/road-walk/ASK-7394-20261223T102409Z/mutants/ASK-7394/without-the-change.json", "returncodes": [1], "reverted": ["kipi-dispatch.sh", "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-dispatch-pacer-route.sh.json", "q-system/.q-system/scripts/repo-preflight.sh"], "next": "run `issue_runner.py verify`"}

[verify] exit 0 in 95s
{"verified": "ASK-7394", "at": "2026-12-23T10:25:55Z", "checks_run": 1, "checks": ["bash q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh"], "real_path": {"bash q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh": []}, "not_observed": ["kipi-dispatch.sh", "q-system/.q-system/scripts/repo-preflight.sh"], "defined_vs_ran": [{"command": "bash q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh", "ran": 6, "skipped": 0, "status": "ok"}], "mutants": {"status": "ok", "reason": "1 mutant run(s) caught: without-the-change", "rows": [{"name": "without-the-change", "file": "~/.local/state/kipi/road-walk/ASK-7394-20261223T102409Z/mutants/ASK-7394/without-the-change.json", "file_sha256": "9d373f32c5143753fc4cb1802ddfca31a93f0b203ad4146f470dd51ea49482f0", "status": "caught", "new_failures": ["FAIL a pacer pause does not stop a bedrock-routed pick", "FAIL a pacer-paused target repo is offered to the Bedrock route"]}]}, "break": "made: without-the-change", "repeats": "5 of 5"}

[import-review] exit 0 in 12s
{"imported": ["standard", "adversarial"], "skipped_completed": [], "rounds": {"standard": 1, "adversarial": 1}, "verdict": "APPROVE", "form": "carried approval", "findings_added": 0, "rounds_read": 1, "reviewed": "ASK-7394", "awaiting": []}

[triage] exit 0 in 0s
{"findings_triaged": "ASK-7394", "at": "2026-12-23T10:26:07Z"}

[close] exit 0 in 2s
{"closed": "ASK-7394", "spec": ".prd-os/issues/ASK-7394.md", "amendments_flushed": 0, "commit_sha": "a7ec7558ca18b53a6a9a9e1db874ff3cb7a05282", "receipt": "~/.local/state/kipi/road-walk/ASK-7394-20261223T102409Z/receipts.d/20261223T102609294124Z-receipt-4de19fb794a25cf8.jsonl", "run": "not declared: this issue proves the build and says nothing about a run"}

WALKED: ASK-7394 closed. Receipt: ~/.local/state/kipi/road-walk/ASK-7394-20261223T102409Z/receipts.d/20261223T102609294124Z-receipt-4de19fb794a25cf8.jsonl
```

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [x] The work order is a new input to the splitter: outcome, files, readers, writers, callers, copies, test, live check. A ticket without one is built from its diff
- [x] Four forms of approval are imported: linked comment, public floor line, carried approval, second seat
- [x] A shell test's cases are counted, and a run of zero cases is refused
- [x] Only the ticket's own test repeats: 2 runs for small, 5 for medium and large
- [x] State and receipts live in a folder passed by the caller, outside the repository
- [x] A sealed ticket can be reopened on a new commit
- [x] A work order names its deliberate break as made, never as a gap
- [x] A fourth receipt, `ran`: a spec declares `run_step` in frontmatter, the `run-step` verb runs it in the deployed checkout and stores command, exit code, output hash and checkout, and close refuses without it. A spec with no `run_step` closes as before and the close output says so
- [x] A spec marks the files it creates in `new_files`, and the scope check refuses an allowed file that is neither on disk nor marked new
- [x] The walk that proves the road makes one copy of the repo at a time, none under the 5 GB disk floor, and removes it however the walk ends

## Amendments

### 2026-12-23T01:12:12Z
Reason: Step 0 checker: nothing in code forces the RUN step (HIGH) and new files are not marked (MEDIUM). Adds the ran receipt, new_files, the walk script the RUN step calls, and the two test files that pin the old 10 repeats and contract 2

Before:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py']
- disallowed_files: []

After:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py']
- disallowed_files: []

### 2026-12-23T01:17:37Z
Reason: RUN step target is PR 1467, a merged ticket whose approval is a linked comment

Before:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py']
- disallowed_files: []

After:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py']
- disallowed_files: []

### 2026-12-23T08:14:22Z
Reason: Reconciled with the ledger gate and the walk: the public receipts ledger refused the ran and reopened_from fields, the run target ASK-7792 needs a separate runtime receipt because its title claims a rate, so the walk uses ASK-7394 (PR 1299, carried approval, shell test); the walk's copy guard is a deliverable

Before:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py']
- disallowed_files: []

After:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/scripts/test_road_walk.py', 'q-system/.q-system/scripts/receipts-ledger-check.py', 'q-system/.q-system/scripts/test/test-receipts-ledger-check.sh', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_worker_ticket_road.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_run_receipt.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_road_walk.py.json', 'plugins/kipi-dsse/commands/issue-verify.md', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_walk.py', 'bash q-system/.q-system/scripts/test/test-receipts-ledger-check.sh']
- disallowed_files: []
- run_step: python3 plugins/kipi-dsse/scripts/road_walk.py --repo assafkip/kipi-system --pr 1299 --ticket ASK-7394

### 2026-12-23T08:47:54Z
Reason: problem-classes.json joins allowed_files: the problem-class gate read the words live check in a commit title as Chief's live gate (C07), and its own exit is a not_tickets entry with the reason

Before:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/scripts/test_road_walk.py', 'q-system/.q-system/scripts/receipts-ledger-check.py', 'q-system/.q-system/scripts/test/test-receipts-ledger-check.sh', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_worker_ticket_road.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_run_receipt.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_road_walk.py.json', 'plugins/kipi-dsse/commands/issue-verify.md', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_walk.py', 'bash q-system/.q-system/scripts/test/test-receipts-ledger-check.sh']
- disallowed_files: []
- run_step: python3 plugins/kipi-dsse/scripts/road_walk.py --repo assafkip/kipi-system --pr 1299 --ticket ASK-7394

After:
- allowed_files: ['plugins/prd-os/scripts/prd_split.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'plugins/kipi-dsse/scripts/test_check_budget.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json', 'plugins/kipi-dsse/scripts/road_walk.py', 'plugins/kipi-dsse/scripts/test_run_receipt.py', 'plugins/kipi-dsse/scripts/test_size_class_depth.py', 'plugins/kipi-dsse/scripts/test_issue_runner_verifiable_green.py', 'plugins/kipi-dsse/scripts/test_road_walk.py', 'q-system/.q-system/scripts/receipts-ledger-check.py', 'q-system/.q-system/scripts/test/test-receipts-ledger-check.sh', 'q-system/.q-system/problem-classes.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_worker_ticket_road.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_run_receipt.py.json', 'q-system/.q-system/capability/expected_tests/plugins__kipi-dsse__scripts__test_road_walk.py.json', 'plugins/kipi-dsse/commands/issue-verify.md', 'plugins/kipi-dsse/commands/issue-closeout.md', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/prd-os/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_run_receipt.py', 'python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_walk.py', 'bash q-system/.q-system/scripts/test/test-receipts-ledger-check.sh']
- disallowed_files: []
- run_step: python3 plugins/kipi-dsse/scripts/road_walk.py --repo assafkip/kipi-system --pr 1299 --ticket ASK-7394

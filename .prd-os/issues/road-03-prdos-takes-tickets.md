---
id: road-03-prdos-takes-tickets
title: PRD OS accepts real worker tickets and closes them before the merge
status: in-progress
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

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The work order is a new input to the splitter: outcome, files, readers, writers, callers, copies, test, live check. A ticket without one is built from its diff
- [ ] Four forms of approval are imported: linked comment, public floor line, carried approval, second seat
- [ ] A shell test's cases are counted, and a run of zero cases is refused
- [ ] Only the ticket's own test repeats: 2 runs for small, 5 for medium and large
- [ ] State and receipts live in a folder passed by the caller, outside the repository
- [ ] A sealed ticket can be reopened on a new commit
- [ ] A work order names its deliberate break as made, never as a gap
- [ ] A fourth receipt, `ran`: a spec declares `run_step` in frontmatter, the `run-step` verb runs it in the deployed checkout and stores command, exit code, output hash and checkout, and close refuses without it. A spec with no `run_step` closes as before and the close output says so
- [ ] A spec marks the files it creates in `new_files`, and the scope check refuses an allowed file that is neither on disk nor marked new
- [ ] The walk that proves the road makes one copy of the repo at a time, none under the 5 GB disk floor, and removes it however the walk ends

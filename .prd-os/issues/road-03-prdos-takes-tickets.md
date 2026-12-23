---
id: road-03-prdos-takes-tickets
title: PRD OS accepts real worker tickets and closes them before the merge
status: open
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
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/prd-os/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py"
gate_lifecycle: regression
deliverables_count: 7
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

---
id: ASK-3829-r6-ladder-repos
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/linear-route-decide.py
  - q-system/.q-system/scripts/test/test_ladder_every_repo.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_ladder_every_repo.py.json
  - q-system/canonical/decisions.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py
required_reviews: []
work_order: stated
run_step: "the scheduled cap-ladder run on main prints a line that names a repository with no dispatch row"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T03:38:03Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The fourth round reaches every repository. cap-ladder.py targets() also returns every repository that has a review record under pr-reviews, with its dispatch row off or absent. The archived engagement stays out through pr-owner.py's archive guard. A repository with no local path, no Linear project, or a capped change no rung can move gets a named line. A skeleton copy gets no rung: pr-owner.py moves it. decisions.md no longer says the founder switched the cap job off outside Chief.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The fourth round reaches every repository. cap-ladder.py targets() also returns every repository that has a review record under pr-reviews, with its dispatch row off or absent. The archived engagement stays out through pr-owner.py's archive guard. A repository with no local path, no Linear project, or a capped change no rung can move gets a named line. A skeleton copy gets no rung: pr-owner.py moves it. decisions.md no longer says the founder switched the cap job off outside Chief.
Readers: cap-ladder.py main() and refold(), pr-owner.py through ladder_owns(), linear-route-decide.py run()
Writers: pr-review-agent.sh writes the review records; the ladder reads their names only
Callers: com.kipi.cap-ladder every 2 hours
Copies: the pinned job checkouts of com.kipi.cap-ladder and com.kipi.pr-owner, moved by kipi-job-pinned.sh
Deliberate break: targets() reads only rows with dispatch.enabled again; the case with a refused record and no dispatch row has to go red.
Live check: the scheduled cap-ladder run on main prints a line that names a repository with no dispatch row

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T05:36:54Z
Reason: Review round 2 of PR 1858, finding 10: the new test needs its declaration in capability/expected_tests, so that file belongs to the order.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/linear-route-decide.py', 'q-system/.q-system/scripts/test/test_ladder_every_repo.py', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py']
- disallowed_files: []
- run_step: the scheduled cap-ladder run on main prints a line that names a repository with no dispatch row

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/linear-route-decide.py', 'q-system/.q-system/scripts/test/test_ladder_every_repo.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_ladder_every_repo.py.json', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test/test_ladder_every_repo.py']
- disallowed_files: []
- run_step: the scheduled cap-ladder run on main prints a line that names a repository with no dispatch row

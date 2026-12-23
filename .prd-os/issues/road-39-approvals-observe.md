---
id: road-39-approvals-observe
title: Claude Approvals watches this repository and only reports
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - .claude/approvals.yml
  - q-system/.q-system/scripts/test/test_approvals_policy.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_approvals_policy.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_approvals_policy.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-39-approvals-observe.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_approvals_policy.py"
gate_lifecycle: regression
new_files:
  - .claude/approvals.yml
  - q-system/.q-system/scripts/test/test_approvals_policy.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_approvals_policy.py.json
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-47 at=2026-12-23T11:58:48Z -->

# Claude Approvals watches this repository and only reports

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: after 7 days, two counts are on ASK-7788: how many answers it gave for each merged pull request, and how many pushes after an approval it called the same intent.

Founder, 2026-12-21 11:34 AM Pacific, asked three times, verbatim: "did you actually implement the findings for the git work and anthropic docs we found". This is the one part of that work with no code: the ticket is ASK-7788, and main has no such file. The ticket has the whole order for the build. This spec only gives it a place.

- First the check in the ticket: is the GitHub app installed here, and does the plan allow it. When it does not, that answer goes on the ticket, the ticket closes with it, and nothing is built.
- The policy is in observe mode. It approves nothing, blocks nothing and never turns the reviewer light on. `road-14-one-light` stays the only way to green.
- The lane reads the skill for this policy file before it writes it. The file is under `.claude/`, so it goes in through the apply script, never by hand.
- The test fails when the file is missing and when the mode is not observe. The ticket names two more cases. Red on main today.
- ASK-7788 also has two open findings from the re-review of pull request 1325. They come first, in a change of their own. `linear-worker.sh` picks them up.
- Turning it on for real is not in this plan. It is decided from the two counts.

RUN step (the deployed path, output kept): on the next pull request after the merge, read its checks with `gh pr checks`. The observe answer is there, and the reviewer light is posted by the same script as before. Dry run: the test on the file.

Linear ticket: ASK-7788. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The app and the plan were checked first, and the answer is on the ticket
- [ ] The policy is in observe mode, and a test fails when it is not
- [ ] Seven days of counts are on the ticket

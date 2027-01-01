---
id: ASK-8015-cloud-setup
title: First cloud session on kipi-system: which hooks work there, and one change from start to pull request
status: in-progress
priority: p1
parent_prd: linear:ASK-8015
allowed_files:
  - q-system/.q-system/scripts/cloud-setup.sh
  - q-system/.q-system/tests/test_cloud_setup.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cloud_setup.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_cloud_setup.py
required_reviews: []
work_order: stated
run_step: "in a cloud session of kipi-system started from main, this change goes from start to merged with the deletion guard refusing a made-up deletion and the commit check passing with ruff visible"
serves: "One kipi-system change went from start to merged in a cloud session, with the deletion guard on and the commit check working there."
---
<!-- generated-by: prd_split.py prd=linear:ASK-8015 finding=linear-dor at=2027-01-01T01:12:51Z -->

# First cloud session on kipi-system: which hooks work there, and one change from start to pull request

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8015`

## Acceptance

One command, cloud-setup.sh, puts the tools the commit checks and the tests need in place in a Claude Code cloud session: pytest, git-filter-repo, the pinned lefthook, the pinned gitleaks, and the Python Playwright with a Chromium that starts. It prints one line per tool and exits 1 when one does not answer. Built, committed and pushed inside a cloud session.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One command, cloud-setup.sh, puts the tools the commit checks and the tests need in place in a Claude Code cloud session: pytest, git-filter-repo, the pinned lefthook, the pinned gitleaks, and the Python Playwright with a Chromium that starts. It prints one line per tool and exits 1 when one does not answer. Built, committed and pushed inside a cloud session.
Readers: searched cloud-setup, lefthook==, gitleaks on origin/main; found .github/workflows/validate.yml, which installs the same tools for GitHub's own machines and holds the lefthook version this script reads; missing: nothing puts them in a cloud session
Writers: the script installs into the cloud machine only: pip packages and one gitleaks binary in /usr/local/bin; it writes nothing in the repo
Callers: a cloud session, by hand as its first step; no hook starts it
Copies: the q-system scripts folder goes to the 13 projects through the nightly sync; nothing there starts this script
Deliberate break: take out the missing=1 after the MISSING line: the test for a tool that is missing at the end has to go red
Live check: in a cloud session of kipi-system started from main, this change goes from start to merged with the deletion guard refusing a made-up deletion and the commit check passing with ruff visible

## Deliverables

<!-- Check each box when it ships. -->
- [ ] First cloud session on kipi-system: which hooks work there, and one change from start to pull request

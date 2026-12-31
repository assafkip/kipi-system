---
id: ASK-8315-merge-proof-again-2
title: The sync takes an engine file from a merged pull request as shipped, and only that
status: in-progress
priority: p1
parent_prd: linear:ASK-8315
allowed_files:
  - kipi-update-shipped-blobs.py
  - q-system/.q-system/tests/test_kipi_update_shipped_blobs.py
  - q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - q-system/.q-system/tests/test_disk_janitor_test_addresses.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_kipi_update_shipped_blobs.py
  - bash q-system/.q-system/scripts/test/test-kipi-update-instance-ahead.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_test_addresses.py
required_reviews: []
work_order: stated
run_step: "after the merge, a live copy at the merge commit still takes the scratch project with the engine file of ASK-8119, and its merged map holds the same count of blobs as before"
serves: "a dry run takes an engine file from a merged pull request as shipped, and still refuses one from an open pull request, a work branch, or a file that only the project has."
still_open: "On main at fc284f9b3 a hand-made commit titled \"Follow-up by hand (#8)\" makes the engine file of the open pull request 8 read as shipped: test_merged_map_holds_merged_pull_requests_only fails there. The first order's commit 7156ab2cd turned test_every_test_repo_address_is_exact_or_left_out_on_purpose red on GitHub, so it did not merge."
---
<!-- generated-by: prd_split.py prd=linear:ASK-8315 finding=linear-dor at=2026-12-31T23:02:46Z -->

# The sync takes an engine file from a merged pull request as shipped, and only that

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8315`

## Acceptance

Only a merge commit that GitHub made proves that a pull request merged; a hand-made commit titled like a merge proves nothing, and the engine file of that pull request stays refused.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Only a merge commit that GitHub made proves that a pull request merged; a hand-made commit titled like a merge proves nothing, and the engine file of that pull request stays refused.
Readers: searched merged_pr_refs, merged_main, committer; found merged_pr_refs in kipi-update-shipped-blobs.py as the one reader of merge titles; missing: who made the merge commit, searched TEST_ADDRESSES, LEFT_OUT; found test_disk_janitor_test_addresses.py, which reads every address a test commits with; missing: GitHub's own address as a real one
Writers: none: the helper prints, merged_engine_map_ensure in kipi-update.sh stores its output in a temp map as before
Callers: merged_main in kipi-update-shipped-blobs.py, called by merged_engine_map_ensure in kipi-update.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: dropping the committer filter turns test_merged_map_holds_merged_pull_requests_only red
Live check: after the merge, a live copy at the merge commit still takes the scratch project with the engine file of ASK-8119, and its merged map holds the same count of blobs as before

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The sync takes an engine file from a merged pull request as shipped, and only that

---
id: road-22-jobs
title: Every job runs from a pinned copy and proves it changed something
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/job-effects.json
  - q-system/.q-system/scripts/job_effect.py
  - q-system/.q-system/tests/test_job_effect.py
  - q-system/.q-system/scripts/kipi-job-pinned.sh
  - q-system/.q-system/tests/test_job_pinned_refusal_evidence_ask_7133.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/test/test-fleet-health-daily.py
  - q-system/.q-system/scripts/checkout-follow.py
  - q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
  - automation/com.kipi.voice-refresh.plist
  - q-system/.q-system/scripts/com.kipi.browser-session-deadman.plist
  - q-system/.q-system/scripts/com.kipi.browser-session-health.plist
  - q-system/.q-system/scripts/com.kipi.capability-expiry.plist
  - q-system/.q-system/scripts/com.kipi.checkout-follow.plist
  - q-system/.q-system/scripts/com.kipi.fleet-api-report.plist
  - q-system/.q-system/scripts/com.kipi.launchd-health.plist
  - q-system/.q-system/scripts/com.kipi.lessons-daily.plist
  - q-system/.q-system/scripts/com.kipi.lessons-drift.plist
  - q-system/.q-system/scripts/com.kipi.linear-alert-triage.plist
  - q-system/.q-system/scripts/com.kipi.linear-daily-digest.plist
  - q-system/.q-system/scripts/com.kipi.linear-dor.plist
  - q-system/.q-system/scripts/com.kipi.linear-route-decide.plist
  - q-system/.q-system/scripts/com.kipi.openloops-heartbeat.plist
  - q-system/.q-system/scripts/com.kipi.owner-assaf-route.plist
  - q-system/.q-system/scripts/com.kipi.weekly-improve.plist
  - q-system/.q-system/scripts/com.kipi.worktree-reaper.plist
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_job_effect.py
  - python3 -m pytest -q q-system/.q-system/tests/test_job_pinned_refusal_evidence_ask_7133.py
  - python3 -m pytest -q q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py
  - python3 q-system/.q-system/scripts/test/test-fleet-health-daily.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-22-jobs.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_job_effect.py"
gate_lifecycle: regression
depends_on: [road-11-work-order, road-17-closers-and-switch, road-31-stale-worktrees]
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-24 at=2026-12-23T11:58:48Z -->

# Every job runs from a pinned copy and proves it changed something

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 42 of 42 jobs name their effect (4 today) and run from a pinned copy (29 today), or are listed with the reason they cannot.

RUN step (the deployed path, output kept): `launchctl kickstart` each job whose plist changed, one at a time, then run job_effect.py from the pinned checkout and keep its table.

Linear ticket: ASK-7575. Size: large.

Starts after: Waits for 1452, which edits the launchd health job. 1488 and 1492, which edit checkout-follow.py, have merged. The reaper itself is `road-31-stale-worktrees`. This issue changes only its plist.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A job that exits 0 and changed nothing is reported
- [ ] The job wrapper retries a failed job once, then the ladder has it
- [ ] The launchd health check runs every hour
- [ ] No job writes a tracked file in the shared checkout, so checkout-follow can move it. It was 22 commits behind on 2026-12-22
- [ ] Main's own tests are watched in every registered repository, and a repository that could not be read is named (24 listed, 21 were dropped in silence before)

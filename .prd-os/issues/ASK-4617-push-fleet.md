---
id: ASK-4617-push-fleet
title: Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/scripts/lessons-daily.sh
  - q-system/.q-system/scripts/size-push-door.py
  - q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
  - q-system/.q-system/scripts/test_size_push_door.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py
  - bash q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
required_reviews: []
work_order: stated
run_step: "bash q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T21:32:53Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

Every real run of kipi-update.sh sets the push size door in all repos it serves, so that nobody installs it by hand. 1. size-push-door.py install --fleet REGISTRY [ONLY] covers each repo of the registry that is not merged away and each line of this machine's list, one folder once. ONLY limits it to that one repo. 2. A repo without the door is named with its reason and makes the run a 3 (not everyone), in the exit and in the history row, never a 1. The same goes for a list or a registry that cannot be read, and for a missing hook script, which sets the hook nowhere. 3. A folder in no git repo cannot push and is no fault. 4. A dry run sets nothing and says so. 5. The daily job's partial alert says that a push size door can be what is missing.

## Work order

Outcome: Every real run of kipi-update.sh sets the push size door in all repos it serves, so that nobody installs it by hand. 1. size-push-door.py install --fleet REGISTRY [ONLY] covers each repo of the registry that is not merged away and each line of this machine's list, one folder once. ONLY limits it to that one repo. 2. A repo without the door is named with its reason and makes the run a 3 (not everyone), in the exit and in the history row, never a 1. The same goes for a list or a registry that cannot be read, and for a missing hook script, which sets the hook nowhere. 3. A folder in no git repo cannot push and is no fault. 4. A dry run sets nothing and says so. 5. The daily job's partial alert says that a push size door can be what is missing.
Readers: lessons-daily.sh reads the updater's exit 3 and its PARTIAL line; fleet-health-daily.py reads the outcome in the history row
Writers: size-push-door.py install is the one writer of the hook.kipi-size-door keys in a repo's git config
Callers: kipi-update.sh, once per real run after the launchd jobs; `kipi size-door REPO...` for one repo by hand
Copies: none found
Deliberate break: The updater forgets the door's exit code when it decides the outcome; property 5 of the sweep test has to go red.
Live check: bash q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

---
id: ASK-3829-two-locks
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/main-requires.json
  - q-system/.q-system/scripts/new-setup-check.py
  - q-system/.q-system/scripts/setup_parts.py
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/test/test-worker-road.sh
  - q-system/.q-system/tests/test_setup_parts_ask_7405.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_setup_parts_ask_7405.py
  - bash q-system/.q-system/scripts/test/test-worker-road.sh
required_reviews: []
work_order: stated
run_step: "after the merge the daily check, run by hand, says ok for brag and for chief with kipi/road@15368 in both lines"
serves: "The lock (required check kipi/road) is on in Chief: a change without a closed order is held, one with a closed order passes."
still_open: "the lock itself is a GitHub setting of each project, switched after its own pull request (ASK-3829-chief-lock, ASK-3829-brag-lock) has merged"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2027-01-01T00:39:56Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The daily check names Chief and brag when their lock is off: both rows ask for kipi/road, and Chief, which takes no sync, is read for its protection alone. A pull request of the builders carries its sealed order there too, so it could merge under the lock. No work is started: both stay parked by their .kipi-no-dispatch.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The daily check names Chief and brag when their lock is off: both rows ask for kipi/road, and Chief, which takes no sync, is read for its protection alone. A pull request of the builders carries its sealed order there too, so it could merge under the lock. No work is started: both stay parked by their .kipi-no-dispatch.
Readers: searched main-requires.json, setup_parts.report, PROTECTION; found new-setup-check.py as the one caller, which left chief out of the whole list; missing: a read of Chief's protection, searched road_mode; found linear-worker.sh (seals the order of its pull request) and converge.sh (writes no receipt of its own where an order is sealed); both take the answer as it is
Writers: main-requires.json is written by hand in a pull request; setup-parts.json in the state folder is written by setup_parts.report alone, and gets no row for Chief
Callers: new-setup-check.py, run daily by com.kipi.new-setup-check, linear-worker.sh and converge.sh source pr-verdict-lib.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; pr-verdict-lib.sh goes to the projects with the sync
Deliberate break: brag's old row turns test_chief_and_brag_are_held_to_the_lock red; chief set to off turns test-worker-road.sh red
Live check: after the merge the daily check, run by hand, says ok for brag and for chief with kipi/road@15368 in both lines

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

---
id: ASK-4617-kimi-first
title: Kimi builds first, and every build is counted
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/model-routing.json
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/env-halt-bounds/repro-second-runner-chain.sh
  - q-system/.q-system/scripts/test/test-worker-build-route.sh
  - q-system/.q-system/scripts/test/test-worker-env-halt-bounds.sh
  - q-system/.q-system/tests/test_model_routing.py
  - q-system/.q-system/tests/test_ticket_route.py
  - q-system/canonical/decisions.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py q-system/.q-system/tests/test_model_routing.py
  - bash q-system/.q-system/scripts/test/test-worker-build-route.sh
  - bash q-system/.q-system/scripts/test/test-worker-env-halt-bounds.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py -k \"kimi or ergo\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T21:06:58Z -->

# Kimi builds first, and every build is counted

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

Kimi builds a ticket first, Ergo steps in when Kimi gives no usable build, the Claude seat comes last. Founder 2026-12-26: let kimi build like you suggested, and: I dont care about the kimi cost, all I want is quality and how fast it goes. 1. jobs.worker in model-routing.json: build is Kimi K3.1, fallback is Ergo, then claude:seat. 2. A call that asks for one link by name still falls to the other one, and never to a link this pass already asked. 3. A Kimi build that answered leaves Ergo to the second runner. 4. Each finished build is one line in fleet-run.log with model, seconds, exit code, edited or not, and the ticket.

## Work order

Outcome: Kimi builds a ticket first, Ergo steps in when Kimi gives no usable build, the Claude seat comes last. Founder 2026-12-26: let kimi build like you suggested, and: I dont care about the kimi cost, all I want is quality and how fast it goes. 1. jobs.worker in model-routing.json: build is Kimi K3.1, fallback is Ergo, then claude:seat. 2. A call that asks for one link by name still falls to the other one, and never to a link this pass already asked. 3. A Kimi build that answered leaves Ergo to the second runner. 4. Each finished build is one line in fleet-run.log with model, seconds, exit code, edited or not, and the ticket.
Readers: model_route.py is the one reader of the row, linear-worker.sh picks the build model and asks for claude:seat in the fallback, fleet-run.sh walks the bedrock links, record_bedrock_run reads which link built
Writers: fleet-run.sh writes the build line in fleet-run.log
Callers: linear-worker.sh main build, rework pass and second_seat_run call fleet-run.sh build
Copies: RULE-2026-12-19-ROUTE in decisions.md names the build model
Deliberate break: The worker row names Ergo as build again; test_ticket_route.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py -k "kimi or ergo"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Kimi builds first, and every build is counted

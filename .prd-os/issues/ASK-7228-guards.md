---
id: ASK-7228-guards
title: One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away
status: in-progress
priority: p1
parent_prd: linear:ASK-7228
allowed_files:
  - lefthook.yml
  - plugins/kipi-core/.claude-plugin/plugin.json
  - plugins/kipi-core/hooks/reddit-route-guard.py
  - plugins/kipi-core/hooks/test_reddit_route_guard.py
  - plugins/kipi-core/kipi-mcp/src/kipi_mcp/server.py
  - q-system/.q-system/scripts/fleet-health-daily.py
  - q-system/.q-system/scripts/reddit-transport-audit.py
  - q-system/.q-system/scripts/test_ask_7149_open_rulings.py
  - q-system/.q-system/tests/test_reddit_transport_audit.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_reddit_transport_audit.py plugins/kipi-core/hooks/test_reddit_route_guard.py q-system/.q-system/scripts/test_ask_7149_open_rulings.py q-system/.q-system/tests/test_web_read_tools.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 plugins/kipi-core/hooks/test_reddit_route_guard.py && python3 q-system/.q-system/scripts/reddit-transport-audit.py ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7228 finding=linear-dor at=2026-12-27T21:23:13Z -->

# One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7228`

## Acceptance

The guards that enforced the old Reddit rule enforce the new one. 1. The audit finds a direct call to the Arctic Shift host, dead since 2026-12-21, outside the shared module, in code, shell, JS/TS, MCP config and instruction files. 2. The audit finds a second caller of the new provider in code outside the module. 3. The hook refuses WebFetch and Firecrawl on the Arctic host and still lets the module's own provider call through. 4. PullPush, reddit.com endpoints, RSS, the old Apify actor and Reddit MCP servers stay refused. 5. The daily fleet job, the pre-commit step and the browser tool say the new rule. The instruction files under q-system/.q-system are another part.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The guards that enforced the old Reddit rule enforce the new one. 1. The audit finds a direct call to the Arctic Shift host, dead since 2026-12-21, outside the shared module, in code, shell, JS/TS, MCP config and instruction files. 2. The audit finds a second caller of the new provider in code outside the module. 3. The hook refuses WebFetch and Firecrawl on the Arctic host and still lets the module's own provider call through. 4. PullPush, reddit.com endpoints, RSS, the old Apify actor and Reddit MCP servers stay refused. 5. The daily fleet job, the pre-commit step and the browser tool say the new rule. The instruction files under q-system/.q-system are another part.
Readers: q-system/.q-system/scripts/fleet-health-daily.py loads the audit, lefthook.yml runs the audit before every commit, every agent session runs the hook from the installed kipi-core plugin
Writers: fleet-health-daily.py, one Linear issue per repo with a finding
Callers: none found
Copies: every instance's plugins/kipi-core and q-system, written by kipi update
Deliberate break: The Arctic host is taken out of the hook's BLOCKED_HOSTS; the hook's red rows have to fail.
Live check: python3 plugins/kipi-core/hooks/test_reddit_route_guard.py && python3 q-system/.q-system/scripts/reddit-transport-audit.py .

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away

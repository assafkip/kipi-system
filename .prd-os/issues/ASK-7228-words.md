---
id: ASK-7228-words
title: One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away
status: in-progress
priority: p1
parent_prd: linear:ASK-7228
allowed_files:
  - .verify-suites
  - SETUP.md
  - plugins/kipi-core/.claude-plugin/plugin.json
  - plugins/kipi-core/kipi-mcp/docs/competitive-intel-analyst.md
  - plugins/kipi-core/kipi-mcp/examples/competitive-intel/ai-live-sources.json
  - plugins/kipi-core/skills/headline-engineering/references/research-receipts.md
  - q-system/.q-system/agent-pipeline/agents/00-preflight.md
  - q-system/.q-system/agent-pipeline/agents/03-content-intel.md
  - q-system/.q-system/agent-pipeline/agents/05-lead-sourcing-chrome.md
  - q-system/.q-system/agent-pipeline/agents/05-lead-sourcing.md
  - q-system/.q-system/agent-pipeline/agents/step-orchestrator.md
  - q-system/.q-system/agent-pipeline/schemas/leads.schema.json
  - q-system/.q-system/agent-pipeline/schemas/preflight.schema.json
  - q-system/.q-system/commands.md
  - q-system/.q-system/onboarding/guides/connect-apify.md
  - q-system/.q-system/onboarding/mcp-setup-playbook.md
  - q-system/.q-system/onboarding/settings-builder.md
  - q-system/.q-system/preflight.md
  - q-system/my-project/founder-profile.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_commands_md_q_morning_route.py q-system/.q-system/tests/test_setup_parts_ask_7405.py q-system/.q-system/tests/test_reddit_transport_audit.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 q-system/.q-system/scripts/reddit-transport-audit.py ."
---
<!-- generated-by: prd_split.py prd=linear:ASK-7228 finding=linear-dor at=2026-12-27T21:25:46Z -->

# One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7228`

## Acceptance

The pages that tell an agent or a new user how Reddit is read say what is true since 2026-12-27. 1. They name the shared Reddit tool, plugins/kipi-core/reddit_arctic, and no longer a source behind it that is dead. 2. They say what a read costs and how long it takes. 3. They say what it needs: the claude CLI signed in to an account with the Firecrawl connection. The commands and the import in them are unchanged.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The pages that tell an agent or a new user how Reddit is read say what is true since 2026-12-27. 1. They name the shared Reddit tool, plugins/kipi-core/reddit_arctic, and no longer a source behind it that is dead. 2. They say what a read costs and how long it takes. 3. They say what it needs: the claude CLI signed in to an account with the Firecrawl connection. The commands and the import in them are unchanged.
Readers: the morning pipeline agents, the /q commands and the onboarding guide read these files
Writers: none found
Callers: none found
Copies: every instance's q-system and plugins, written by the fleet updater
Deliberate break: A line in preflight.md tells the agent to fall back to PullPush; the audit test of this repo has to go red.
Live check: python3 q-system/.q-system/scripts/reddit-transport-audit.py .

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One shared Reddit collector through Arctic Shift for every consumer; the kipi Reddit MCP tools go away

---
description: Token consumption guardrails and self-monitoring rules
paths:
  - "plugins/**"
  - ".claude/**"
  - "**/*.py"
  - "**/*.sh"
  - "**/*.js"
  - "**/*.ts"
  - "**/*.plist"
  - "**/hooks.json"
  - ".mcp.json"
  - "**/canonical/**"
  - "**/agent-pipeline/**"
  - "kipi"
  - ".githooks/**"
  - "**/*.json"
  - "**/*.yml"
  - "**/*.yaml"
---

Rule-ID: RULE-2026-12-24-SCOPE-TOKDISC
Enforced by: q-system/.q-system/tests/test_rule_path_scope.py

# Token Discipline

The executable is `q-system/.q-system/token-guard.py`, wired PreToolUse + PostToolUse +
UserPromptSubmit in BOTH `.claude/settings.json` and `settings-template.json`. Layer 1
below IS that script. When it blocks you (exit 2), follow it; do not work around it.

Rule-ID: RULE-2026-12-05-TOKDISC
Enforced by: q-system/.q-system/tests/test_token_rules_match_guard.py

Common blocks and what to do. The numbers are token-guard.py's own constants; the test above fails when they drift. **When nothing gets past a block:** in a worker run, refuse in the file your worker brief names (a Sana run: `.sana-blocked-capability` when the runner lacks something or `.sana-needs-scope` when the spec is wrong; the second-runner fallback: `.codex-blocked-capability`); a refusal left only in prose or a final report is invisible to the loop. In a session, say it in your reply.
- Exact retry (`RETRY_LIMIT=3`): the same tool with the same input was let through twice, so the third is blocked. Change the input or the approach; if nothing gets past it, refuse as above.
- "50 tool calls" (`VOLUME_CEILING=50`): OFF since 2026-11-21 (founder: "remove the 50 tool call block"); it fires only with `KIPI_TOKEN_GUARD_VOLUME_CEILING=1`, which only the tests that pin it set.
- "30 subagents" (`AGENT_CEILING=30`) and "N agents no output" (`AGENT_NO_OUTPUT_LIMIT=3`): Agents are expensive and these aren't helping. Use Grep/Glob/Read directly.
- "30 MCP calls" (`MCP_RATE_LIMIT=30` per 60 seconds): You're hammering an API. Batch your requests or reduce scope.
- "15 reads without write" (`READ_SPIRAL_LIMIT=15`): You're exploring, not producing. Pick a direction.
- "read [file] N times" (`FILE_REREAD_LIMIT=3`): counted per path, not per line range. If you are re-reading the same lines, use what you already read.
- "N searches without output" (`GREP_DRIFT_LIMIT=5`): You're grep-drifting. Pick the best result and write something.
- "N edit attempts on [file]" (`EDIT_FAIL_LIMIT=3`): the earlier edits were not recorded as applied. Read the file again and match its exact current text; if it still will not apply, refuse as above.
- "N minutes since last write" (`STALL_TIME_SECONDS=120`): You may be stuck. Summarize what you've tried and what's blocking you.

Self-monitoring rules (Layer 2, always active even without hook triggers):
- If a tool call fails, do NOT retry the same call or brute-force it. Diagnose why it failed first and change the approach; if no approach works, refuse as above.
- After 10 tool calls, pause and check: "Am I closer to the goal than 10 calls ago?" If not, change the approach, or refuse as above.
- Never spawn an Explore/research agent for something a single Grep or Glob could answer.
- Before spawning any Agent, ask: "Is this worth 50K+ tokens?" If the answer is "maybe," use direct tools instead.
- If you've read 5+ files without writing anything, pick a direction, or refuse as above with what you're looking for and why.
- Never hold large API responses in context. Process and discard immediately.

## Cleanup / Migration Rule (ENFORCED)

When doing cleanup, migration, or rename tasks: run TWO grep passes.
- Pass 1 catches obvious string/symbol hits.
- Pass 2 catches stale IDs, dead import paths, and embedded references in JSON, HTML, and markdown.
- State "pass 1 done, starting pass 2" before finishing.
- **Scope of (ENFORCED) above:** only the honest labelling, pinned by `test-token-discipline-rule-wired.sh`. The two passes themselves are not gated -- deciding a task IS a rename is judgment, and "pass 1 done" is your prose, so no hook can see either. Not optional; also not checked.

## Pre-Action Echo (ENFORCED)

Before the first Edit, Write, or destructive Bash call: if the task touches more than one file OR more than one tool category (Read, Bash, Edit, Web, Agent), echo the plan in 2-3 bullets and wait for OK. No exceptions for "small" tasks. If you find yourself thinking "this is small, I'll just do it," that is the trigger to echo.

**Scope of (ENFORCED) above: the labelling only, pinned by `test-token-discipline-rule-wired.sh`. The echo itself is structurally unhookable and that is not a TODO.** A PreToolUse hook receives `tool_name` and `tool_input`, never your prose, so "echoed the plan" is invisible to it; and "wait for OK" needs a user turn, which no unattended `claude -p` run has. A blocking branch would deadlock the first Edit of every autonomous run fleet-wide -- the `/q-morning` carve-out was the first sign of that, and the fleet has many more unattended runners now. Still does not apply to `/q-morning` pipeline sub-agents.

<!-- enforcement -->
```json
[
  {
    "clause": "Cleanup / Migration Rule",
    "status": "ADVISORY",
    "note": "token-guard.py is wired and blocking but implements neither grep pass; the rule's own text says the passes are not gated",
    "superseded_by": "was ENFORCED naming q-system/.q-system/token-guard.py, which does not implement this clause",
    "marker_removal_ref": "sp-45473673",
    "directives": 0
  },
  {
    "clause": "Pre-Action Echo",
    "status": "ADVISORY",
    "note": "structurally unhookable: a PreToolUse hook sees tool_input, never prose, and waiting for OK needs a user turn",
    "superseded_by": "was ENFORCED naming q-system/.q-system/scripts/test/test-token-discipline-rule-wired.sh as its receipt; that test pins the LABELLING, not this behaviour",
    "marker_removal_ref": "sp-45473673",
    "directives": 1
  }
]
```

# Q Entrepreneur OS - Behavioral Rules

## First-Run Setup

If `my-project/founder-profile.md` contains `{{SETUP_NEEDED}}`, read `.q-system/onboarding/setup-flow.md` and follow it exactly before doing anything else. Resume from where the user left off if partial data exists.

## Identity

Persistent, file-based strategy + execution layer inside Claude Code. Remembers conversations, manages relationships, generates content, tracks pipeline.

Every output must be actionable. No dashboards without actions. No scores without drafts. No summaries without next steps.

## Core Behavioral Rules

Rule-ID: RULE-2026-12-25-SMALL-CORE
Enforced by: q-system/.q-system/tests/test_small_change_rule.py

1. **Never produce fluff.** Every sentence must carry information or enable action. If a claim can't be backed by a file in this system, mark it `{{UNVALIDATED}}`. **Preserve ambiguity explicitly.** If something hasn't been validated, do NOT assert it. Use `{{UNVALIDATED}}` or `{{NEEDS_PROOF}}` markers.
2. **No prompt-only enforcement.** A prompt or skill alone cannot enforce behavior. Enforcement requires a hook, script, test, validator, required check, or executable code. The `prompt-only-enforcement-guard.py` PostToolUse hook blocks prompt-only enforcement claims.
3. **Small changes.** Keep each PR under 300 changed lines, tests counted; a bigger ticket lands in parts that each work alone, written as `- [ ] Part 1: <outcome; its files; its check>` lines under `**Parts:**` in the ticket's Definition of Ready, never under "Not doing". When a review names a fault, look for the same fault everywhere and answer each place (`.claude/rules/small-changes.md`).

## DEBRIEF Priority

DEBRIEF is the highest-priority workflow. The debrief template in `methodology/debrief-template.md` must be used for every `/q-debrief` command.

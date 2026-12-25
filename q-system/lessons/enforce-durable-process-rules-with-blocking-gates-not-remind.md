---
id: enforce-durable-process-rules-with-blocking-gates-not-remind
kind: pattern
title: Enforce durable process rules with blocking gates, not reminders
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a new process rule must hold over time, encode it as an automated check that blocks work when the rule is violated, rather than as a note or reminder that future work sessions are expected to recall and honor. Notes depend on someone remembering to read and apply them; a gate applies itself every time.

How to apply:
1. State the rule as a condition a script can evaluate to pass or fail (for example: required tests exist and pass, a forbidden code pattern is absent, a config value is set).
2. Implement the check once, centrally, so the same logic runs everywhere the rule applies instead of being copied per project.
3. Wire it in at a point that blocks progress: a pre-run hook, pre-commit or pre-merge check, or CI step that refuses to proceed when the check fails. A warning that can be ignored is not enough.
4. Also run it on a schedule (such as a daily pass/fail sweep across all repositories) so drift is caught even where nobody is actively working.
5. Make failures actionable: report which repository failed, which condition, and how to fix it.
6. When you are tempted to record a rule as a memory note or guideline, ask whether it can be checked mechanically. If it can, build the gate instead.

Limits: this only works for conditions a script can detect, such as code structure, file presence, or test status. Rules that require human judgment (design quality, appropriateness of a tradeoff) cannot be gated this way. Keep those as review guidance, and split any rule that has both kinds of parts so the mechanical part is enforced automatically.

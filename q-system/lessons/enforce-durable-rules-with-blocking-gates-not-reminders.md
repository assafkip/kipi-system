---
id: enforce-durable-rules-with-blocking-gates-not-reminders
kind: pattern
title: Enforce durable rules with blocking gates, not reminders
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a new process rule must hold over time, encode it as an automated check that blocks progress, not as a note, reminder, or piece of documentation that someone has to remember to read and apply.

How to apply:
1. State the rule as a condition a script can evaluate with a clear pass or fail result. Examples: the test suite passes, no forbidden patterns appear in the code, required files exist, the code follows a structural convention.
2. Write the check once as a small, reusable script with a nonzero exit on failure and a short message that explains what failed and how to fix it.
3. Wire it in as a blocking gate at the point where work starts or ships. This can be a pre-run or pre-commit hook, a CI required status, or a scheduled pass/fail job. A failing check must halt the action, not just log a warning.
4. Apply it globally across every repository or workspace the rule covers, not only the one where the problem was noticed. Keep one shared definition so every place stays consistent.
5. Run it on a schedule as well, such as a daily sweep, so drift in rarely touched repositories gets caught too. Report results as a simple pass/fail table per repository.
6. When someone proposes recording the rule as a note for later recall, treat that as a signal to ask how the rule could be checked mechanically.

Limits: this only works for conditions a machine can detect, such as code shape, file presence, configuration values, or test state. Rules that depend on judgment, such as design quality, naming taste, or whether a tradeoff is right, cannot be gated this way. For those, use review checklists or human sign-off, and keep the automated gates for the parts that can be checked objectively.

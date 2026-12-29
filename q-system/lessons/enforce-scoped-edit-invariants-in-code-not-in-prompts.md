---
id: enforce-scoped-edit-invariants-in-code-not-in-prompts
kind: pattern
title: Enforce scoped-edit invariants in code, not in prompts
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a model is asked to change only part of an artifact (one word, one sentence, one field), a constraint like 'only the requested span changes' that lives solely in prompt instructions is a hope, not a guarantee. Models regenerate and drift: they rewrite neighboring text, rephrase untouched sections, or 'improve' things nobody asked about. Retry loops that regenerate the whole artifact make this worse, because each round can introduce fresh drift and burn through any round cap without converging.

How to apply:
1. Treat the scoped-edit promise as an invariant with an executable check. After every model edit, diff the output against the input and verify that changes fall only inside the requested span (or an explicitly allowed tolerance window). Reject or repair anything outside it.
2. Prefer constructing the result rather than trusting regeneration: ask the model for just the replacement for the target span, then splice it into the original deterministically. The untouched regions are then byte-identical by construction.
3. Enforce the check at a single choke point that every edit path goes through. Do not add it ad hoc for one trigger or one channel. If revisions can be triggered by several causes (validation failure, user feedback, automated review) or flow through several output channels, a guard on just one combination leaves all the others unprotected. Inventory every path that can mutate the artifact and route them all through the same guard.
4. Make retries targeted. When a revision round fails validation, feed back only the failing span and the specific violation, not a request to regenerate everything. Whole-artifact retries tend to oscillate and exhaust round limits.
5. Log out-of-scope diffs as a distinct failure class so drift shows up in metrics instead of hiding inside 'retry limit reached'.
6. During root-cause analysis, when a fix lands for one trigger or lane, explicitly ask: what other paths share this invariant and still rely on model faithfulness? Close them in the same change, or record them as known gaps.

Rule of thumb: any property you need to always hold should be checked by code. Prompt text can lower the failure rate, but only an executable check gives you the guarantee.

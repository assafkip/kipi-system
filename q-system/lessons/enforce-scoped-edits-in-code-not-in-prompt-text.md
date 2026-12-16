---
id: enforce-scoped-edits-in-code-not-in-prompt-text
kind: pattern
title: Enforce scoped edits in code, not in prompt text
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a model is asked to make a narrow edit (change one word, fix one sentence, adjust one field), the instruction 'only change the requested span' is a hope, not a guarantee. Models frequently regenerate surrounding content, paraphrase untouched sections, or drift in tone, even when the prompt is explicit. If the constraint lives only in prompt text, nothing stops a violation from shipping, and repeated retry loops can burn through their round limits without converging.

How to apply:
1. Treat scope-preservation as an executable invariant. After any targeted edit, diff the output against the input and verify that every change falls inside the requested span (or an explicitly allowed tolerance window). Reject or repair anything outside it.
2. Prefer constructing the edit deterministically over regenerating the whole artifact: ask the model only for the replacement span, then splice it into the original yourself. The untouched text is then preserved by construction rather than by trust.
3. Apply the check on every path that performs edits, not just the one where the bug was first seen. Inventory all triggers (user-requested tweaks, automated gate failures, retries, reviewer feedback) and all output channels or lanes, and route them through one shared edit-and-verify function. A fix scoped to one trigger on one channel leaves every other path on 'regenerate and hope'.
4. When a retry loop has a round cap, make out-of-scope drift a distinct, visible failure reason so you can tell 'the model kept rewriting things it shouldn't' apart from 'the requested change itself failed validation'.
5. Add regression tests that request a minimal edit (e.g. a single word) and assert the rest of the artifact is byte-identical.

Rule of thumb: any constraint the system actually depends on should have a code-level blocker. Prompt wording can reduce violations; only a check can prevent them.

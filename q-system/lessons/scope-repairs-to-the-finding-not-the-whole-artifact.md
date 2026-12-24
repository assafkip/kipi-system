---
id: scope-repairs-to-the-finding-not-the-whole-artifact
kind: methodology
title: Scope repairs to the finding, not the whole artifact
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: an iterative generate–critique–revise loop fails to converge, or ends with nothing at all. Findings fixed in one round reappear in the next, and new failures turn up in parts that were previously fine.

Root cause to look for: the repair step is not scoped to the finding. If a narrow finding (one sentence, one field, one clause) gets classed as needing a full rewrite, the system turns off its preservation checks, and the reviser is free to return an entirely new artifact. That new artifact is then judged against every criterion again. Each round becomes a fresh draw instead of a refinement, so passes and failures just trade places until the budget runs out or the reviser gives up.

How to diagnose:
1. Find how findings are classified into repair scopes (local edit vs. full rewrite). Check for broad rules, such as prefix or category matches, that put a whole family of findings into the rewrite class.
2. Check what the rewrite class disables, such as diff limits or checks that untouched regions stay unchanged.
3. Read the revise instruction. If it says what to fix but not where, the model will often rewrite freely.
4. Reproduce offline in an isolated environment with its own call logging. Record round by round which criteria fail, what the reviser changed, and what it returned.
5. Validate your instrumentation with a known-answer case. Show that the logger captures a real reviser output in one round before concluding that an empty or null value in another round really came from the reviser and not from your capture.
6. Rule out other causes explicitly: input supply or filtering, rate or quota caps on model calls, and missing evidence passed to the reviser. A failure is only attributed once each alternative is eliminated with data.

Fix pattern:
- Make the default repair scope local. Reserve full rewrites for findings that say the artifact as a whole does not do its job, and classify those deliberately rather than by broad pattern.
- Keep preservation checks on for local repairs, so unchanged regions must stay unchanged.
- Tell the reviser both what to fix and where: the specific span the finding refers to, plus an instruction to leave everything else verbatim.
- Re-check only what the edit could affect, or at least confirm that previously passing criteria did not regress because of out-of-scope edits.
- Treat an empty reviser output as its own failure mode, with a retry or fallback to the last good draft, so the loop does not end with nothing.
- Check classification rules against any written editing policy, such as "change a word, change a sentence; rewrite only when the whole thing fails", so the code enforces the stated policy rather than contradicting it.

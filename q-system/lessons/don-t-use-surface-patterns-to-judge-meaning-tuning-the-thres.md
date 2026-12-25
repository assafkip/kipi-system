---
id: don-t-use-surface-patterns-to-judge-meaning-tuning-the-thres
kind: methodology
title: Don't Use Surface Patterns to Judge Meaning; Tuning the Threshold Only Moves the Failure
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a check must decide a semantic property of free text. Examples: does this sentence assert a claim or deny it? Is a negation scoped over the claim, or over something else? These questions depend on grammatical structure and on discourse context, such as a question followed by its answer or a later reversal like "but it does". A regex or keyword matcher over the token sequence cannot see any of that. It effectively has one dial, how far a match or a negation is allowed to reach.

Failure mode: when the check misfires, teams adjust the dial instead of the instrument. A narrow setting (a few exact phrases) rejects legitimate wording. A wide setting (a negation anywhere in the clause covers everything) accepts wording it should reject. Each review round flips the error direction, and nobody questions the tool. The same pattern appears in command classifiers that swing between default-allow and default-deny. If two rounds of tuning have failed in opposite directions, treat that as evidence the tool is the wrong one for the job, not that the threshold is off.

Methodology:
1. Classify the property before choosing a tool. If deciding it requires syntax, scope, or context beyond the matched span, a pattern is the wrong instrument. Use a parser, a structured representation, a constrained authoring format, or a human or model judge with explicit criteria.
2. Measure both directions on real data. Report how often the check fires on the actual production corpus. Also report how many known-bad examples it lets through. A check that fires on zero of many relevant real sentences is suspect.
3. Include a known-answer case. Run the same check, with the same measuring script, on a row it is known to catch. This separates "the corpus has no violations" from "the check cannot fire". Re-run that row in CI so the distinction stays true over time.
4. Audit the escape hatches with the same skepticism. An override or allowlist often inherits the original flaw: its reach may be decided by the same open pattern it was meant to correct. Two more problems are common. The entries may live in data that the checked party can write itself. There may be no independent judge deciding whether an override is legitimate. Overrides should be narrow, explicitly scoped, authored or approved outside the actor being checked, and covered by the audit inventory.
5. When you write the RCA, name the structural cause ("the wrong instrument", "an escape with no judge") rather than the last parameter value. Otherwise the next round will just move the line again.

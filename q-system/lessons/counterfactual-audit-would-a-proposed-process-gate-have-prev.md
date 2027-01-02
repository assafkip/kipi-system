---
id: counterfactual-audit-would-a-proposed-process-gate-have-prev
kind: methodology
title: Counterfactual audit: would a proposed process gate have prevented our actual problems?
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Use this method before adopting or mandating a process gate, such as a spec review, a requirements template, or a ticket workflow. It tests the gate against the problems you actually have instead of the problems it was designed for.

1. **Build a problem census first.** List the distinct classes of problems the team has hit. Use classes, not individual incidents, and give each one a stable ID. Have an independent reviewer look for classes the first pass missed, and add them under their own ID range so you can see where each one came from.

2. **Ask one counterfactual question per class.** If every piece of work had gone through the proposed gate exactly as it is implemented today (not as it is envisioned), would this problem have existed? Score each class on a fixed scale:
   - would not have existed
   - smaller
   - no effect
   - worse
   - cannot tell

3. **Use two adversarial raters.** One analyst argues each case in good faith. One skeptic challenges every claimed benefit. Both rate every class independently.

4. **Resolve disagreements conservatively.** Where the raters differ, record the answer that claims less benefit for the gate. Mark each disputed class as disputed. Also note whether a 'worse' rating rests on a recorded case or only on reasoning.

5. **Report three counts, not one:**
   - the conservative count, which is the headline
   - the skeptic-everywhere count
   - the analyst-everywhere count, the most generous
   If even the generous count shows little or no prevention, the conclusion holds whichever rater you trust.

6. **Explain why the gate missed, not just that it missed.** A common finding is that a gate checking whether a change does what its ticket says cannot catch two kinds of failure:
   - tickets that asked for too small a fix, so the scope was wrong at the source
   - delays and failures that happen after the build, such as deployment, rollout, waiting, and handoffs
   Map each 'no effect' class to the stage of the lifecycle where it actually starts. This shows where a different control would be needed.

7. **Write down the method inside the result.** State who rated, how many disagreements there were, and the rule used to resolve them. If the document is deliberately not a single root-cause analysis, label it that way so automated format checks don't misclassify it.

**Why it works:** proposed processes are usually judged on how plausible they sound. Scoring them against a real census, with an adversarial second rater, a conservative tie-break, and a sensitivity range, exposes the gap between what a gate checks and where problems actually start. That gap is the input for designing the next control.

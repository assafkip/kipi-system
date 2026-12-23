---
id: scope-exemptions-to-the-one-rule-they-target-and-measure-fix
kind: methodology
title: Scope exemptions to the one rule they target, and measure fixes separately
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a validation or filtering layer has several independent rules, avoid escaping content wholesale just to get around one rule. A blanket waiver such as 'treat this text as quoted, so skip checks' turns off every rule for that text, including ones you still need (truncation, sensitive-word detection, naming conventions, and so on). Each later review round then restores one of the lost rules by hand at the call site. That is a sign the exemption is at the wrong level of detail.

How to apply:
1. Before adding an exemption, list every rule the gate enforces. For each one, decide whether the exempted content should still be subject to it. If the answer is 'only rule X should be skipped', the exemption mechanism must be able to say exactly that.
2. Put per-rule exemptions in the gate itself, for example as a provenance or trust tag that names which rules are waived. Do not patch the rendering or the caller to simulate it. Call-site patches pile up, drift apart, and each one hides a rule the gate thinks it is still enforcing.
3. Trace every code path in the gate, not just the common one. Different input shapes, such as structured or numbered entries versus free-form lines, can go through different branches with different failure behavior. One branch might trim or reroute a single offending item while another rejects the whole payload. Confirm your exemption and any un-marking still reach the branch that degrades gracefully.
4. When a change bundles a small, safe fix with a structural one, split them. Measure, review, and ship them separately. Bundling hides which part caused review churn and lets the risky part ride on the safe part's credibility.
5. Watch for review loops where each round adds back one more constraint. Treat that as a design signal: the abstraction is missing a concept, such as 'exempt from this rule only'. Stop patching and fix the abstraction.

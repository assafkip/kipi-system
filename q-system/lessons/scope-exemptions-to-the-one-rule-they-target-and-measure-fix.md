---
id: scope-exemptions-to-the-one-rule-they-target-and-measure-fix
kind: pattern
title: Scope exemptions to the one rule they target, and measure fixes separately
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: a content filter or validation gate applies several independent rules to text (tone checks, length or section trimming, forbidden-word checks, reference or naming checks). A need arises to exempt certain text from ONE rule, and the quickest route is an existing blanket escape hatch (for example, marking the text as a verbatim quote) that turns off ALL rules for that span.

Why it goes wrong:
- A blanket waiver silently disables every other rule on that text. Each later review round finds another rule that should still have applied and re-adds it by hand at the call site. The result is a growing pile of patches that rebuild what the waiver removed.
- The gate itself still has no concept of 'exempt from rule X only', so every caller who needs a narrow exemption has to rediscover and redo the same patches.
- Different input paths through the gate can handle failure differently. One path may trim or reroute a single offending item while another rejects the whole message. Removing a waiver from text that takes the strict path can turn a local problem into a total refusal.

How to do it instead:
1. Before using any escape hatch, list every rule it bypasses. If you only meant to bypass one, the hatch is the wrong tool.
2. Put the exemption where the rules live, in the gate, as a per-rule exemption (e.g. 'this span is trusted for rule X'). Do not build it as a render-side or caller-side workaround.
3. Check each path the gate takes (structured vs. unstructured items, numbered vs. free lines). Confirm that a single bad item is isolated or rerouted on every path, not only some, so nothing escalates to a whole-message rejection.
4. Add tests showing that exempted text still triggers every rule it was NOT exempted from.
5. When a change bundles a small, safe fix with a structural one, split them. Validate and ship them separately. Measuring them together hides that one is sound and the other needs a different design, and that is how review rounds pile up.

Signal to watch for: successive review rounds each restore one more rule on the same text. That means the exemption is too broad and sits in the wrong layer. Stop patching and move it into the gate.
